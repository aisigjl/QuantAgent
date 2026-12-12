import asyncio
import json
import re
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse, FileResponse
from pydantic import BaseModel, Field
from .security import set_secret, validate_url
from .store import Store
from .tools import seed
from .runtime import snapshot


class RunInput(BaseModel):
    title: str = Field(default='新任务', max_length=200)
    tool_id: str = 'builtin.echo'
    input: dict = Field(default_factory=dict)
    request_key: str | None = Field(default=None, max_length=100)


class SecretInput(BaseModel):
    value: str = Field(min_length=1, max_length=8192)


def create_app(db_path=None, classic=False):
    store = Store(db_path)
    seed(store)
    @asynccontextmanager
    async def lifespan(app):
        from .recovery import worker_lock, mark_interrupted
        with worker_lock(store, owner='api'):
            mark_interrupted(store, executor='api')
            task=asyncio.create_task(scheduler.watch(store))
            worker = None
            if classic:
                import threading
                from .runtime import process
                stop = threading.Event()
                def work():
                    with worker_lock(store):
                        mark_interrupted(store)
                        while not stop.is_set():
                            run = store.claim()
                            if run:
                                process(store,run)
                            else:
                                stop.wait(.25)
                worker = threading.Thread(target=work,daemon=True)
                worker.start()
            try:
                yield
            finally:
                if worker:
                    stop.set()
                    await asyncio.to_thread(worker.join, 5)
                task.cancel()
                await asyncio.gather(task,return_exceptions=True)

    app = FastAPI(title='QuantAgent', version='0.1.0', lifespan=lifespan)
    app.state.store = store

    @app.exception_handler(KeyError)
    async def missing(request, exc):
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=404, content={'detail': str(exc)})

    from pydantic import ValidationError
    from fastapi.exceptions import RequestValidationError

    @app.exception_handler(ValidationError)
    @app.exception_handler(RequestValidationError)
    async def domain_invalid(request, exc):
        from fastapi.responses import JSONResponse
        if request.url.path == "/api/v1/finance/quant/datasets":
            from .finance.quant_data import bundle_error
            errors = []
            for issue in exc.errors():
                path = ".".join(str(k) for k in issue["loc"] if k != "body")
                field = "announcement_pdf" if path == "document_base64" or "PDF" in issue["msg"] else path or "bundle"
                errors.append({"field": field, "reason": issue["msg"].removeprefix("Value error, ")})
            return bundle_error(errors)
        return JSONResponse(status_code=422, content={'detail': [{k:v for k,v in error.items() if k in ('loc','msg','type')} for error in exc.errors()]})

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=422, content={'detail': str(exc)})

    @app.middleware('http')
    async def local_only(request: Request, call_next):
        # Localhost binding alone does not prevent browser cross-site writes.
        from fastapi.responses import JSONResponse
        host = request.headers.get('host', '').split(':')[0]
        origin = request.headers.get('origin')
        import os
        port = os.getenv('TRADEAI_PORT', '8000')
        allowed = {f'http://localhost:{port}', f'http://127.0.0.1:{port}', 'http://localhost:5173', 'http://127.0.0.1:5173', 'http://localhost:8000', 'http://127.0.0.1:8000'}
        if host not in {'localhost', '127.0.0.1', 'testserver'} or (origin and origin not in allowed):
            return JSONResponse(status_code=403, content={'detail': '只允许本机工作台访问'})
        return await call_next(request)

    @app.get('/api/v1/health')
    def health():
        return {'status': 'ok', 'version': '0.1.0'}

    @app.get('/api/v1/tools')
    def tools():
        return store.list('tools')

    @app.get('/api/v1/connections')
    def connections():
        tails={r['id']:r['suffix'] for r in store.list('credential_status')}
        return [{**c,'credential_suffix':tails.get(c.get('credential_ref'))} for c in store.list('connections')]

    @app.get('/api/v1/connections/default')
    def default_connection():
        from .model import default_model
        c=default_model(store)
        return {"active_model_connection_id":c["id"] if c else None}

    @app.post('/api/v1/connections/{ident}/default')
    def choose_connection(ident:str):
        c=store.get("connections",ident)
        if c["kind"]!="model" or not c.get("model"):
            raise ValueError("请先选择模型名称")
        return store.save("settings",{"active_model_connection_id":ident},"model")

    @app.post('/api/v1/connections')
    def connection(body: dict):
        value = {k: body[k] for k in ('name', 'kind', 'base_url', 'credential_ref', 'model', 'timeout', 'auth_type', 'auth_name', 'pricing', 'vision') if k in body}
        if body.get('id') and not value.get('credential_ref') and not body.get('clear_credential'):
            try:
                prior=store.get('connections',body['id'])
                if prior.get('base_url')==value.get('base_url'):
                    value['credential_ref']=prior.get('credential_ref','')
            except KeyError:
                pass
        if value.get('auth_type')=='none' or body.get('clear_credential'):
            value['credential_ref']=''
        value['base_url'] = validate_url(value.get('base_url', ''))
        if value.get('kind') not in ('model', 'http', 'mcp'):
            raise ValueError('不支持的连接类型')
        if value.get('auth_type', 'bearer') not in ('bearer', 'header', 'query', 'none'):
            raise ValueError('不支持的认证方式')
        if value.get('auth_type') == 'query' and value['kind'] != 'http':
            raise ValueError('查询参数认证仅支持 HTTP 连接；模型/MCP 请使用请求头认证')
        if value.get('auth_type') in ('header', 'query'):
            import re
            if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,79}', value.get('auth_name', '')):
                raise ValueError('认证参数名称非法')
        if value.get('pricing') is not None:
            from .pricing import Pricing
            value['pricing'] = Pricing.model_validate(value['pricing']).model_dump()
        value['timeout'] = min(120, max(1, float(value.get('timeout', 30))))
        return store.save('connections', value, body.get('id'))

    @app.post('/api/v1/connections/{connection_id}/test')
    def connection_test(connection_id: str):
        from .tools import test_model
        connection = store.get('connections', connection_id)
        if connection['kind'] != 'model':
            raise ValueError('该连接尚不支持测试')
        result = test_model(connection)
        if result.get('success') and connection.get('model') in result.get('models', []):
            from .store import now
            store.save('connections', {**connection, 'verified_at':now()}, connection_id)
        return result

    @app.put('/api/v1/credentials/{ref}')
    def credential(ref: str, body: SecretInput):
        try:
            set_secret(ref, body.value)
            store.save("credential_status",{"suffix":body.value[-4:] if len(body.value)>4 else ""},ref)
        except ValueError:
            raise
        except Exception:
            raise HTTPException(503, '系统凭据库不可用；请解锁系统钥匙串')
        return {'configured': True, 'ref': ref}

    @app.post('/api/v1/runs', status_code=201)
    def start(body: RunInput):
        return store.new_run({**body.model_dump(exclude={'request_key'}), 'snapshot': snapshot(store, body.tool_id)}, body.request_key)

    @app.get('/api/v1/runs')
    def runs():
        return store.runs()

    @app.get('/api/v1/runs/{run_id}')
    def run(run_id: str):
        return store.run(run_id)

    @app.post('/api/v1/runs/{run_id}/cancel')
    def cancel(run_id: str):
        run = store.run(run_id)
        if run['status'] in ('queued', 'running', 'waiting_approval', 'paused_budget'):
            run['status'] = 'cancelled'
            store.update_run(run)
            store.event(run_id, 'cancelled')
        return run

    @app.get('/api/v1/runs/{run_id}/events')
    async def events(run_id: str, request: Request, after: int = 0):
        store.run(run_id)
        cursor = max(after, int(request.headers.get('last-event-id', '0')))
        async def stream():
            nonlocal cursor
            while not await request.is_disconnected():
                for event in store.events(run_id, cursor):
                    cursor = event['seq']
                    yield f"id: {cursor}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
                if store.run(run_id)['status'] in ('succeeded', 'failed', 'cancelled', 'interrupted'):
                    break
                yield ': heartbeat\n\n'
                await asyncio.sleep(.7)
        return StreamingResponse(stream(), media_type='text/event-stream')

    @app.get('/api/v1/artifacts')
    def artifacts(run_id: str | None = None):
        values = store.artifacts(run_id)
        for item in values:
            if item.get('slot','final') != 'final' or len(json.dumps(item['data'],ensure_ascii=False).encode()) > 64000:
                item['data'] = {'preview':json.dumps(item['data'],ensure_ascii=False)[:2000],
                                'download_url':'/api/v1/artifacts/'+item['id']}
        return values

    @app.get('/api/v1/artifacts/{artifact_id}')
    def artifact_detail(artifact_id: str):
        return store.read_artifact(artifact_id)

    @app.get('/api/v1/runs/{run_id}/trace')
    def trace(run_id: str):
        store.run(run_id)
        with store.db() as db:
            rows = db.execute('SELECT id,node_id,status,body FROM calls WHERE run_id=?', (run_id,)).fetchall()
        return {'events': store.events(run_id), 'calls': [{'id': r[0], 'node_id': r[1], 'status': r[2], 'result': json.loads(r[3])} for r in rows]}

    from .capability_api import router
    app.include_router(router(store))
    from .agents import router as agent_router
    app.include_router(agent_router(store))
    from .workflows import router as workflow_router
    app.include_router(workflow_router(store))
    from .finance.product import router as product_router
    app.include_router(product_router(store))
    from .finance.service import router as finance_router
    app.include_router(finance_router(store))
    from .recovery import router as recovery_router
    app.include_router(recovery_router(store))
    from .migration import router as migration_router
    app.include_router(migration_router(store))
    from .classic_bridge import router as binding_router
    app.include_router(binding_router(store))
    from .finance.research import router as research_router
    from .finance.forward import router as forward_router
    from .finance.associations import router as associations_router
    from .finance.evaluation import router as evaluation_router
    from .finance.quant import router as quant_router
    app.include_router(quant_router(store))
    app.include_router(research_router(store))
    app.include_router(forward_router(store))
    app.include_router(associations_router(store))
    app.include_router(evaluation_router(store))
    from .cases import router as case_router
    app.include_router(case_router(store))
    from .finance.quality import router as quality_router
    app.include_router(quality_router(store))
    from .http_drafts import router as http_draft_router
    app.include_router(http_draft_router(store))

    from .finance import skills_center
    app.include_router(skills_center.router(store))
    from .finance import workshop, factor_dsl
    from .finance import factor_lab,company_graph,contracts
    for module in (company_graph,factor_lab,contracts):
        routes=module.router(store)
        app.include_router(routes,prefix="/api")
        app.include_router(routes,prefix="/api/v1/finance")
    factor_routes=workshop.router(store)
    app.include_router(factor_routes)
    for route in factor_routes.routes:
        if route.path.endswith(("/catalog","/checkup")):app.add_api_route(route.path.replace("/api/v1/finance","/api"),route.endpoint,methods=list(route.methods))
    from .finance import personal, simulations
    app.include_router(personal.router(store))
    from .finance import market, live_events
    app.include_router(market.router(store))
    from .finance import industry_universe
    industry_routes = industry_universe.router(store)
    app.include_router(industry_routes, prefix="/api/universe")
    app.include_router(industry_routes, prefix="/api/v1/universe")
    from .finance import multi_asset
    app.include_router(multi_asset.router(store))
    app.include_router(live_events.router(store))
    from .finance import stock_room,dashboard
    for module in (stock_room,dashboard):
        routes=module.router(store)
        for prefix in ("/api","/api/v1/finance"):app.include_router(routes,prefix=prefix)
    from .finance import stock_decision
    app.include_router(stock_decision.router(store))
    from .finance import scheduler,journals,workspace_backup,robustness,fundamentals
    fundamentals.init(store)
    for module in (scheduler,journals,workspace_backup,robustness):
        app.include_router(module.router(store))
    paper_routes=simulations.router(store)
    app.include_router(paper_routes)
    from .finance import rebalance
    plans=rebalance.router(store)
    app.include_router(plans,prefix="/api")
    app.include_router(plans,prefix="/api/v1/finance")
    for route in paper_routes.routes:
        prefix="/api/v1/finance/paper/portfolios"
        if route.path.startswith(prefix):
            app.add_api_route("/api/paper-portfolios"+route.path[len(prefix):],route.endpoint,methods=list(route.methods))


    @app.exception_handler(factor_dsl.FormulaError)
    async def invalid_formula(request, exc):
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=422, content={"code":"LOOKAHEAD_BIAS_BLOCKED","message":str(exc),"offending_token":exc.token})

    from .finance.sandbox import router as sandbox_router
    app.include_router(sandbox_router(store))

    @app.get("/api/v1/market/headlines")
    def market_headlines():
        from web.services.news import _load_live_news
        return [item for item in _load_live_news() if item["source"] in ("财联社", "新浪财经")]

    from .finance.holding_health import router as health_router
    app.include_router(health_router(store))
    from .workspace import router as workspace_router
    app.include_router(workspace_router(store))
    from .finance.alerts import router as alerts_router
    app.include_router(alerts_router(store))
    frontend = Path(__file__).resolve().parents[1] / "frontend/dist"
    from fastapi.staticfiles import StaticFiles
    app.mount("/assets", StaticFiles(directory=frontend/"assets",check_dir=False),name="assets")
    @app.get("/manifest.json")
    def manifest():
        return FileResponse(frontend / "manifest.json", media_type="application/manifest+json")

    @app.get("/sw.js")
    def service_worker():
        return FileResponse(frontend / "sw.js", media_type="application/javascript",
                            headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})

    app.mount("/icons", StaticFiles(directory=frontend / "icons", check_dir=False), name="icons")
    @app.get("/{path:path}")
    def workspace(path: str):
        if path and path.split("/")[0] not in {"market","stock","chat","lab","portfolio","settings"}:
            raise HTTPException(404)
        return FileResponse(frontend/"index.html")
    return app


def create_integrated_app():
    import os
    return create_app(classic=True)


app = create_app()
