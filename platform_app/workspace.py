"""Native workspace endpoints shared by all six React views."""
import json
import threading
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from web.utils import persistence as files
from web.services import news, market_service as market
from .finance import company_graph, fact_pack, stock_room, research_accounts, personal, rebalance
from .finance import user_rag, frameworks, review_memory
from .finance.market import exchange
from .finance.multi_asset import AssetSymbol as Symbol
from .agent.context_bus import AgentContextAssembler
from .finance import event_article, review_rag
from .store import now
import requests
from .store import Store


class Context(BaseModel):
    type: Literal["stock_fact_pack"]
    symbol: Symbol


class Message(BaseModel):
    content: str = Field(min_length=1,max_length=12000)
    skills: list[str] = Field(default_factory=list,max_length=2)
    factors: list[str] = Field(default_factory=list,max_length=12)
    documents: list[str] = Field(default_factory=list,max_length=8)
    attached_context: Context | None = None


class ModelConfig(BaseModel):
    llm_base_url: str
    llm_model: str = Field(min_length=1)
    llm_api_key: str = ""
    max_react_steps: int = Field(10,ge=1,le=30)
    temperature: float = Field(.3,ge=0,le=2)


class FlashAnalysis(BaseModel):
    id: str
    skills: list[str] = []


def public_config():
    cfg = files.load_settings()
    return {**{k:v for k,v in cfg.items() if k in ModelConfig.model_fields and k!="llm_api_key"},
            "configured":bool(cfg.get("llm_api_key"))}


def effective(body):
    from .security import validate_url
    cfg = body.model_dump()
    cfg["llm_base_url"] = validate_url(cfg["llm_base_url"])
    if not cfg["llm_api_key"] and cfg["llm_base_url"] == files.load_settings()["llm_base_url"].rstrip("/"):
        cfg["llm_api_key"] = files.load_settings()["llm_api_key"]
    return cfg


def router(store):
    api = APIRouter(prefix="/api/v1")
    from .finance import review_trades
    api.include_router(review_trades.router(store))
    event_article.init(store)
    api.include_router(user_rag.router(store), prefix="")
    api.include_router(review_rag.router(store))
    api.include_router(review_memory.router(store), prefix="")
    @api.get("/skills/frameworks")
    def available_frameworks(): return list(frameworks.catalog())
    chats = threading.RLock()
    active = set()
    flash_file = files.get_data_dir()/"flash_news.json"
    skill_file = files.get_data_dir()/"mounted_skills.json"

    def refresh_news():
        rows=[]
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=8) as pool:
            items=list(pool.map(news.article_detail,news._load_live_news()))
        for item in items:
            if len(item["title"])<8:continue
            key=sha256(item["url"].encode()).hexdigest()
            theme=news._event_theme(item)
            quadrant={"macro":(0,0),"industry":(50,0),"flow":(0,50),"strategy":(50,50)}[theme]
            rows.append(dict(item,id=key,theme=theme,x=quadrant[0]+8+int(key[:2],16)%34,y=quadrant[1]+8+int(key[2:4],16)%34))
        if rows:
            files._atomic_write(flash_file,rows)
        return rows or (json.loads(flash_file.read_text()) if flash_file.exists() else [])

    @api.get("/market/flash-news")
    def headlines():
        from .finance.sentiment import enrich
        rows=json.loads(flash_file.read_text()) if flash_file.exists() else refresh_news()
        valid=[]
        for r in rows:
            title=r["title"].strip()
            if len(title)<8:
                title=r.get("summary","").strip()
            if len(title)<8:continue
            theme=r["theme"]
            if any(t in title for t in ("原油","黄金","美股","美联储","海外","期货","美元","铜价","欧股")):theme="overseas"
            elif theme=="strategy":theme="flow"
            valid.append(dict(r,title=title,theme=theme))
        return enrich(valid)

    @api.get("/market/overview")
    def overview(session: Literal["pre_market","intraday","post_market"]|None=None):
        cache=market.get_cached_market_analysis(cache_only=True)
        data=cache.get("market_data",{})
        hot=data.get("hot_stocks",[])
        with store.db() as db:
            stamp=db.execute("SELECT max(substr(price_updated_at,1,10)) FROM security_master WHERE change_pct IS NOT NULL").fetchone()[0]
            changes=[r[0] for r in db.execute("SELECT change_pct FROM security_master WHERE substr(price_updated_at,1,10)=? AND change_pct IS NOT NULL",(stamp,))]
            anchors=[f"{r[0]} {r[1]:+.2f}%" for r in db.execute("SELECT name,change_pct FROM macro_market_snapshots WHERE change_pct IS NOT NULL ORDER BY as_of_time DESC LIMIT 5")]
        from .finance.quality import latest_calendar
        today=datetime.now(ZoneInfo("Asia/Shanghai")).date()
        cal=latest_calendar(store) or {}
        day=today.isoformat()
        status="休市" if today.weekday()>4 else "交易日" if day in cal.get("sessions",[]) else "休市" if cal.get("start","")<=day<=cal.get("end","") else "交易日历待核验"
        calendar_label=f"{today:%Y年%m月%d日} 星期{'一二三四五六日'[today.weekday()]} · {status}"
        briefs={"pre_market":"盘前观察海外与大宗锚点："+("、".join(anchors) or "待同步"),
                "intraday":f"盘中跟踪市场广度，已估值 {len(changes)} 只，上涨 {sum(x>0 for x in changes)} 只。",
                "post_market":"收盘复核指数分化与领涨标的："+("、".join(r["name"] for r in hot[:3]) or "待刷新")}

        hour=datetime.now(ZoneInfo("Asia/Shanghai")).hour
        period=session or ("pre_market" if hour<9 else "intraday" if hour<15 else "post_market")
        title={"pre_market":"盘前关注","intraday":"盘中跟踪","post_market":"收盘回顾"}[period]
        ai=cache.get("ai_analysis",{})
        return dict(indices=data.get("indices",[]),hot_stocks=hot,session=period,calendar_label=calendar_label,
            breadth=dict(up=sum(x>0 for x in changes),down=sum(x<0 for x in changes),flat=changes.count(0),scope="证券库有效报价 "+(stamp or "")),
            brief=briefs[period]+" · "+(ai.get("market_summary") or "请刷新行情以获取最新市场观测。"),
            analysis=ai,cached_at=cache.get("cached_at"),status="missing" if cache.get("cache_missing") else "stale" if cache.get("is_stale") else "fresh")

    @api.post("/market/refresh")
    def refresh():
        market.get_cached_market_analysis(force_refresh=True,analyze=False)
        refresh_news()
        return overview(None)

    @api.post("/market/analyze")
    def analyze():
        with store.db() as db:
            anchors=[dict(r) for r in db.execute("SELECT name,region,change_pct,as_of_time FROM macro_market_snapshots ORDER BY as_of_time DESC LIMIT 16")]
        market.get_cached_market_analysis(analyze_cached=True, observations={"news_headlines":headlines(),"macro_anchors":anchors})
        return overview(None)

    @api.post("/market/flash-news/analyze")
    def event(body:FlashAnalysis):
        item=next((v for v in headlines() if v["id"]==body.id),None)
        if not item:raise HTTPException(404,"快讯已更新，请重新选择")
        evidence={"N1":item,"F2":overview(None)["brief"]}
        try:
            with store.db() as db:
                graph=company_graph.propagate(db,company_graph.Event(text=item["title"]+" "+item["summary"]),persist=False)
        except ValueError:
            graph={"names":{},"paths":[]}
        evidence["F1"]=graph["paths"]
        bus=AgentContextAssembler(store)
        article=bus.run(event_article.fetch_article_fulltext,store,item)
        stocks=bus.run(event_article.entities,store,article)
        scores=bus.run(event_article.calc_event_sentiment,article,stocks)
        sources=[dict(ref="E1",source=item["title"],url=item["url"],excerpt=article["text"])]
        sources.extend(dict(ref=f"E{i}",source="原文表格",url=item["url"],excerpt=t["markdown"]) for i,t in enumerate(article["tables"],2))
        evidence.update({r["ref"]:r for r in sources})
        enabled=mounted()["enabled"]
        assembly=bus.assemble(item["title"],[n for n in enabled if n in frameworks.catalog()][:2],books="RAG 知识库" in enabled,evidence=evidence,related_symbols=[s["symbol"] for s in stocks])
        evidence.update({r["ref"]:r for r in assembly["sources"]})
        evidence.update(规则=assembly["protocols"],核查=assembly["checks"],情感=scores)
        answer=stock_room.generate(store,"事件研究员",evidence,"依据原文及其表格解释核心结论，注明证据编号")
        if article["fetch_status"]=="full_article":
            with store.db() as db:
                for stock in stocks:
                    db.execute("INSERT OR IGNORE INTO event_factor_observations VALUES(?,?,?,?,?,?)",(body.id,stock["symbol"],now(),scores["polarity"],scores["intensity"],scores["event_alpha"]))
        return dict(report=review_rag.with_reminder(answer["text"] if answer else "模型暂不可用，请查阅原文与指标。",assembly["sources"]),refs=answer["refs"] if answer else [],related=graph["names"],stocks=stocks,article=article,sentiment=scores,**{**assembly,"sources":sources+assembly["sources"]})

    @api.get("/settings/llm")
    def settings():return public_config()

    profile_file=files.get_data_dir()/"model_profiles.json"
    model_lock=threading.RLock()
    def profiles():
        items=json.loads(profile_file.read_text()) if profile_file.exists() else {}
        current=files.load_settings()
        key=sha256((current["llm_base_url"]+"|"+current["llm_model"]).encode()).hexdigest()
        items[key]=current
        return key,items

    @api.get("/settings/models")
    def list_models():
        active,items=profiles()
        return [dict(id=k,name=v["llm_model"],active=k==active) for k,v in items.items()]

    @api.post("/settings/models/{key}")
    def activate_model(key:str):
        with model_lock:
            _,items=profiles()
            if key not in items:raise HTTPException(404,"找不到已配置模型")
            files._atomic_write(profile_file,items)
            files.save_settings(items[key])
        return list_models()

    @api.put("/settings/llm")
    def save(body:ModelConfig):
        with model_lock:
            _,items=profiles()
            files._atomic_write(profile_file,items)
            if not files.save_settings(effective(body)):raise HTTPException(500,"保存配置失败")
        return public_config()

    @api.post("/settings/llm/test")
    def test(body:ModelConfig):
        from openai import OpenAI
        cfg=effective(body)
        try:
            OpenAI(base_url=cfg["llm_base_url"],api_key=cfg["llm_api_key"] or "local",timeout=15,max_retries=0).chat.completions.create(model=cfg["llm_model"],messages=[dict(role="user",content="ping")],max_tokens=8)
        except Exception as e:raise HTTPException(422,f"模型连接失败（{getattr(e,'status_code',None) or type(e).__name__}）") from None
        return {"ok":True}

    @api.get("/skills/mounted")
    def mounted():
        options=[v["name"] for v in news.BASE_SKILLS]
        uploaded=sorted(p.parent.name for p in news.UPLOADED_SKILLS_DIR.glob("*/SKILL.md"))
        enabled=json.loads(skill_file.read_text()) if skill_file.exists() else options
        return dict(options=options+uploaded,enabled=enabled)

    @api.put("/skills/mounted")
    def mount(enabled:list[str]):
        if set(enabled)-set(mounted()["options"]):raise ValueError("未知技能")
        files._atomic_write(skill_file,enabled)
        return mounted()

    @api.post("/skills/upload")
    def upload(file:UploadFile):
        if file.filename!="SKILL.md":raise ValueError("请上传 SKILL.md")
        data=file.file.read(256001)
        if not 20<=len(data)<=256000:raise ValueError("技能文件需为 20 字节至 250 KB")
        name=news._slugify(news._extract_skill_md_name(data.decode()))
        folder=news.UPLOADED_SKILLS_DIR/name
        folder.mkdir(exist_ok=True,parents=True)
        (folder/"SKILL.md").write_bytes(data)
        return mount(list(dict.fromkeys([*mounted()["enabled"],name])))

    @api.post("/stock/{symbol}/decision")
    def decision(symbol:Symbol, body:dict):
        frames=frameworks.selected(body.get("skills",[]))
        def run():
            def emit(**fields):return "data: "+json.dumps(fields,ensure_ascii=False)+"\n\n"
            try:
                from time import monotonic
                yield emit(phase="准备可追溯的行情与证据")
                pack=fact_pack.get_pack(store,symbol)
                focus=str(body.get("focus",""))[:1000]
                assembly=AgentContextAssembler(store).assemble(pack["name"]+" "+focus,body.get("skills",[]),symbol,documents=body.get("documents",[]),evidence=stock_room.evidence(pack))
                sources=assembly["sources"]
                memories=review_memory.recall(store,symbol,focus)
                review_rag.reserve_refs(memories,sources)
                extra={r["ref"]:r for r in sources+memories}
                checks=assembly["checks"]
                extra["技能协议"]=assembly["protocols"]
                report=None
                for event in stock_room.proposal_events(store,pack,focus,extra,checks):
                    if "report" in event:
                        report=event["report"]
                    else:
                        yield emit(phase="情报与技术分析师 · 并行独立提议",**event)
                nodes=report["pipeline"]["nodes"]
                started=monotonic()
                yield emit(phase="确定性证据评分 · 独立计算",node=dict(id="strategy",status="running"))
                # The score is the existing reproducible evidence formula, never an LLM probability.
                summary=dict(score=pack.get("confidence"), confidence=pack.get("confidence"),
                             formula=pack.get("formula"), breakdown=pack.get("breakdown",[]),
                             sample_count=pack.get("analogues",{}).get("sample_count"))
                nodes["strategy"]=dict(id="strategy",label="确定性证据评分",status="completed",
                                       input_basis="fact_pack", consumes_analyst_output=False,
                                       elapsed_seconds=round(monotonic()-started,3),evidence_count=len([r for r in pack["facts"] if r["id"] in ("F4","F5","F6")]),**summary)
                yield emit(node=nodes["strategy"])
                started=monotonic()
                yield emit(phase="风控总监 · 代码级硬否决",node=dict(id="risk",status="running"))
                reasons=[]
                try:
                    acct=research_accounts.describe(store,"real_synced")
                    sizing=stock_room.size(pack,acct,stock_room.Sizing(mode="343")) if pack["quote"].get("price") else None
                    if not sizing:
                        reasons.append("缺少可核验现价，拒绝新增仓位")
                    elif sizing["status"]=="REJECTED":
                        reasons.append("现金、仓位上限或止损风险预算不足以支持最小交易单位")
                    elif sizing["status"]=="CLAMPED":
                        reasons.append("按现金、仓位上限与止损风险预算裁剪")
                    else:
                        reasons.append("在假设止损可成交条件下，账户允许新增仓位；不代表买入建议")
                except ValueError as error:
                    sizing=None
                    reasons.append(str(error))
                verdict={"APPROVED":"PASSED","CLAMPED":"CLAMPED","REJECTED":"REJECTED"}[(sizing or {}).get("status","REJECTED")]
                nodes["risk"]=dict(id="risk",label="账户仓位容量校验",status="completed",
                                   input_basis="fact_pack_and_account", verdict_scope="capacity_only_not_recommendation",
                                   elapsed_seconds=round(monotonic()-started,3),evidence_count=len([r for r in pack["facts"] if r["id"] in ("F1","F2")]),
                                   verdict=verdict,reasons=reasons,redlines=report["redlines"],sizing=sizing)
                yield emit(node=nodes["risk"])
                report["sections"].append(dict(role="风控总监",text=f"{verdict} · 当前允许上限 {(sizing or {}).get('shares',0)} 股 · {'；'.join(reasons)}",refs=["F1","F2"]))
                report["sections"]=[s for s in report["sections"] if s["role"]!="风控与空头证伪官"]
                report["sections"][0]["text"]=review_rag.with_reminder(report["sections"][0]["text"],sources)
                assembly["tools"].append(dict(name="risk_veto_check",seconds=nodes["risk"]["elapsed_seconds"]))
                report.update(tools=assembly["tools"],sources=sources,memories=memories,checks=checks)
                archive="\n\n".join(s["role"]+"："+s["text"]+" "+" ".join("["+r+"]" for r in s["refs"]) for s in report["sections"])
                archive+="".join("\n\n"+r["rule"]+"："+r["status"]+" · "+r["text"] for r in checks)
                with chats:
                    files.create_chat_session("研判归档 · "+pack["name"]+" "+symbol,[dict(role="assistant",content=archive,research=dict(tools=assembly["tools"],checks=checks,sources=sources,memories=memories))])
                yield emit(phase="研判完成",report=report)
            except Exception:
                yield emit(error="研判未完成，请检查数据或模型连接")
        return StreamingResponse(run(),media_type="text/event-stream")

    @api.get("/stock/{symbol}/technical-matrix")
    def technical(symbol:Symbol):
        from skills.indicators import calculate_technical_indicators
        from skills.analyzer import analyze_price_action
        bars=fact_pack.get_pack(store,symbol)["candles"]
        return dict(indicators=calculate_technical_indicators(symbol,bars),price_action=analyze_price_action(symbol,bars))

    @api.get("/chat/sessions")
    def sessions():
        with chats:return files.list_chat_sessions()

    @api.post("/chat/sessions")
    def create():
        with chats:return files.create_chat_session()

    def session(sid):
        row=next((r for r in files.list_chat_sessions() if r["id"]==sid),None)
        if not row:raise HTTPException(404,"会话不存在")
        return row

    @api.delete("/chat/sessions/{sid}")
    def delete(sid:str):
        with chats:
            session(sid)
            if sid in active:raise HTTPException(409,"会话正在生成回复")
            return files.delete_chat_session(sid)

    @api.post("/chat/sessions/{sid}/messages")
    def send(sid:str,body:Message):
        with chats:
            row=session(sid)
            if sid in active:raise HTTPException(409,"会话正在生成回复")
            active.add(sid)
        def stream():
            def emit(kind,**data):
                return "data: "+json.dumps({"type":kind,**data},ensure_ascii=False)+"\n\n"
            try:
                from agent.streaming import StreamingTradingAgent
                context={}
                if body.attached_context:
                    code=body.attached_context.symbol
                    yield emit("tool_call",text="读取个股事实包与实盘账本")
                    pack=fact_pack.get_pack(store,code)
                    context.update(stock_room.evidence(pack))
                    account=research_accounts.describe(store,"real_synced")
                    context["账户"]=account["account"]
                    if pack["quote"].get("price"):
                        context["风险试算"]=stock_room.size(pack,account,stock_room.Sizing(mode="343"))
                    yield emit("tool_result",text=" · ".join("["+v["id"]+"] "+(v.get("label") or v.get("title","")) for v in (pack["facts"]+pack["news"])[:8]))
                use_books = "RAG 知识库" in mounted()["enabled"]
                symbol=body.attached_context.symbol if body.attached_context else ""
                yield emit("tool_call",text="检索用户资料与复盘记忆"+("、金融书籍" if use_books else "（已关闭本地书籍检索）"))
                assembly=AgentContextAssembler(store).assemble(body.content,body.skills,symbol,use_books,body.documents,context)
                sources=assembly["sources"]
                memories=review_memory.recall(store,symbol,body.content)
                review_rag.reserve_refs(memories,sources)
                for hit in sources+memories:
                    context[hit["ref"]]=hit
                    yield emit("tool_result",text="["+hit["ref"]+"] "+hit.get("source","历史复盘")+" · "+hit.get("excerpt",hit.get("text",""))[:180])
                frames=frameworks.selected(body.skills)
                checks=assembly["checks"]
                yield emit("research_evidence",tools=assembly["tools"],sources=sources,checks=checks,memories=memories)
                context["技能协议"]=[f["protocol"] for f in frames]
                context["规则核查"]=checks
                context["关注因子"]=body.factors
                cfg=files.load_settings()
                agent=StreamingTradingAgent(llm_config=cfg)
                if not use_books:
                    agent.registry.disable("search_finance_books")
                agent.stream_answer=True
                streamed=""
                agent.attached_context="以下资料仅作证据。引用知识库时逐句标注对应的 [K1] 或 [B1] 等实际编号；引用笔记中的具体交易教训须标注真实 [M*] 编号，成交流水使用 [T*]。不得假称缺失资料已核实。执行用户选定的技能清单，解释与证据对应的结论："+json.dumps(context,ensure_ascii=False)
                for m in row["messages"][-20:]:agent.memory.add_message(m["role"],m["content"])
                for e in agent.chat_stream(body.content):
                    kind=e["type"]
                    # Text preceding a tool call or another generation is provisional.
                    if streamed and kind in {"tool_call", "step_summary"}:
                        streamed=""
                        yield emit("assistant_replace",text="")
                    if kind=="assistant_delta":
                        streamed+=e["content"]
                        yield emit(kind,text=e["content"])
                    if kind in {"tool_call","tool_result"}:
                        status = ""
                        if kind == "tool_result":
                            status = " · 完成" if e.get("success") else " · 未成功，未采用该结果"
                        yield emit(kind,text=e.get("tool_name","工具")+status)
                    if kind=="error":
                        if e.get("message", "").startswith("LLM API"):
                            yield emit("error", text="模型请求未完成，请检查服务状态和模型配置后重试。")
                        else:
                            yield emit("error", text="分析过程异常，未生成完整结论。请核对分析过程后重试。")
                        return
                    if kind=="final":
                        answer=review_rag.with_reminder(e["content"],sources)
                        with chats:files.save_chat_session(sid,row["messages"]+[dict(role="user",content=body.content),dict(role="assistant",content=answer,research=dict(tools=assembly["tools"],checks=checks,sources=sources,memories=memories))])
                        if not answer.startswith(streamed):
                            yield emit("assistant_replace",text=answer)
                        elif len(answer)>len(streamed):
                            yield emit("assistant_delta",text=answer[len(streamed):])
                yield emit("done")
            except Exception:
                yield emit("error",text="研究对话未完成，请核对资料加载和会话保存状态后重试。")
            finally:
                with chats:active.discard(sid)
        return StreamingResponse(stream(),media_type="text/event-stream",
                                 headers={"Cache-Control":"no-cache, no-transform","X-Accel-Buffering":"no"})

    def refresh_held_quotes():
        with store.db() as db:
            symbols = [row[0] for row in db.execute("""
                SELECT DISTINCT p.symbol FROM user_positions p
                LEFT JOIN security_master m ON m.symbol=p.symbol
                WHERE m.price_updated_at IS NULL OR m.latest_price IS NULL
                   OR datetime(m.updated_at) < datetime('now', '-5 minutes')
            """)]
        if not symbols:
            return
        try:
            quotes = fact_pack.quotes(symbols)
        except (requests.RequestException, ValueError):
            return
        with store.db() as db:
            for symbol, quote in quotes.items():
                db.execute("""
                    INSERT INTO security_master
                        (symbol,exchange,name,latest_price,change_pct,price_updated_at,updated_at)
                    VALUES (?,?,?,?,?,?,?)
                    ON CONFLICT(symbol) DO UPDATE SET latest_price=excluded.latest_price,
                        change_pct=excluded.change_pct, price_updated_at=excluded.price_updated_at,
                        updated_at=excluded.updated_at
                    WHERE coalesce(security_master.price_updated_at,'') <= excluded.price_updated_at
                """, (symbol,exchange(symbol),quote["name"],quote["price"],
                      quote["change_pct"],quote["as_of"],now()))

    @api.get("/assets/snapshot")
    def assets(health_mode: Literal["latest", "refresh"] | None = None):
        refresh_held_quotes()
        with store.db() as db:
            db.execute("BEGIN IMMEDIATE" if health_mode else "BEGIN")
            class SnapshotStore(Store):
                @contextmanager
                def db(self):yield db
            reader=object.__new__(SnapshotStore)
            state=personal.snapshot(reader,begin=False)
            health=personal.health(reader,state)
            if health_mode:
                db.execute("CREATE TABLE IF NOT EXISTS latest_health(id INTEGER PRIMARY KEY, signature TEXT, checked_at TEXT)")
                signature = sha256(json.dumps({k:v for k,v in health.items() if k != "checked_at"}, sort_keys=True).encode()).hexdigest()
                cached = db.execute("SELECT signature,checked_at FROM latest_health WHERE id=1").fetchone()
                if health_mode == "latest" and cached and cached[0] == signature:
                    health["checked_at"] = cached[1]
                else:
                    db.execute("INSERT OR REPLACE INTO latest_health VALUES(1,?,?)", (signature,health["checked_at"]))
            prices={v["symbol"]:v["latest_price"] for v in health["cards"]}
            holdings=[]
            for row in state["positions"]:
                price=prices.get(row["symbol"])
                value=float(round(Decimal(str(price))*row["shares"],2)) if price is not None else None
                holdings.append(dict(row,latest_price=price,market_value=value,
                    unrealized_pnl=round(value-row["shares"]*row["avg_cost"],2) if value is not None else None,
                    **review_trades.snapshot_values(db,row["symbol"],row["account_name"])))
            total=round(sum(h["market_value"] for h in holdings),2) if all(h["market_value"] is not None for h in holdings) else None
            summary={k:health[k] for k in ("cash","unrealized_pnl","max_position_pct")}
            summary.update(market_value=total,total_equity=round(total+health["cash"],2) if total is not None else None)
            return dict(summary=summary,holdings=holdings,health_check=health,watchlist=state["items"],groups=state["groups"],profile=state["profile"],rebalance_plans=[rebalance.read(db,r[0]) for r in db.execute("SELECT id FROM rebalance_plans ORDER BY created_at DESC")])
    return api
