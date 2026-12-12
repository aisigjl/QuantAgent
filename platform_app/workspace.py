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
from .finance.market import exchange
from .finance.multi_asset import AssetSymbol as Symbol
from .store import now
import requests
from .store import Store


class Context(BaseModel):
    type: Literal["stock_fact_pack"]
    symbol: Symbol


class Message(BaseModel):
    content: str = Field(min_length=1,max_length=12000)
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
    chats = threading.RLock()
    active = set()
    flash_file = files.get_data_dir()/"flash_news.json"
    skill_file = files.get_data_dir()/"mounted_skills.json"

    def refresh_news():
        rows=[]
        for item in news._load_live_news():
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
        return enrich(json.loads(flash_file.read_text()) if flash_file.exists() else refresh_news())

    @api.get("/market/overview")
    def overview(session: Literal["pre_market","intraday","post_market"]|None=None):
        cache=market.get_cached_market_analysis(cache_only=True)
        data=cache.get("market_data",{})
        hot=data.get("hot_stocks",[])
        changes=[r["change_pct"] for r in hot if r.get("change_pct") is not None]
        hour=datetime.now(ZoneInfo("Asia/Shanghai")).hour
        period=session or ("pre_market" if hour<9 else "intraday" if hour<15 else "post_market")
        title={"pre_market":"盘前关注","intraday":"盘中跟踪","post_market":"收盘回顾"}[period]
        ai=cache.get("ai_analysis",{})
        return dict(indices=data.get("indices",[]),hot_stocks=hot,session=period,
            breadth=dict(up=sum(x>0 for x in changes),down=sum(x<0 for x in changes),flat=changes.count(0),scope="热门股样本"),
            brief=title+" · "+(ai.get("market_summary") or "请刷新行情以获取最新市场观测。"),
            analysis=ai,cached_at=cache.get("cached_at"),status="missing" if cache.get("cache_missing") else "stale" if cache.get("is_stale") else "fresh")

    @api.post("/market/refresh")
    def refresh():
        market.get_cached_market_analysis(force_refresh=True,analyze=False)
        refresh_news()
        return overview(None)

    @api.post("/market/analyze")
    def analyze():
        market.get_cached_market_analysis(analyze_cached=True)
        return overview(None)

    @api.post("/market/flash-news/analyze")
    def event(body:FlashAnalysis):
        item=next((v for v in headlines() if v["id"]==body.id),None)
        if not item:raise HTTPException(404,"快讯已更新，请重新选择")
        evidence={"N1":item}
        try:
            with store.db() as db:
                graph=company_graph.propagate(db,company_graph.Event(text=item["title"]+" "+item["summary"]),persist=False)
        except ValueError:
            graph={"names":{},"paths":[]}
        evidence["F1"]=graph["paths"]
        if "RAG 知识库" in body.skills:
            evidence["B1"]=news.search_finance_books(item["title"],top_k=2).get("results",[])
        answer=stock_room.generate(store,"事件研究员",evidence,"解释快讯影响，注明证据编号")
        return dict(report=answer["text"] if answer else "模型暂不可用，请核对配置。",refs=answer["refs"] if answer else [],related=graph["names"])

    @api.get("/settings/llm")
    def settings():return public_config()

    @api.put("/settings/llm")
    def save(body:ModelConfig):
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
        def run():
            def emit(**fields):return "data: "+json.dumps(fields,ensure_ascii=False)+"\n\n"
            try:
                from time import monotonic
                yield emit(phase="准备可追溯的行情与证据")
                pack=fact_pack.get_pack(store,symbol)
                report=None
                for event in stock_room.proposal_events(store,pack,str(body.get("focus",""))[:1000]):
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
                if use_books:
                    yield emit("tool_call",text="检索本地金融书籍")
                    excerpts=news.search_finance_books(body.content,top_k=2).get("results",[])
                    for i,r in enumerate(excerpts,1):
                        context[f"B{i}"]=r
                        yield emit("tool_result",text=f"[B{i}] "+str(r.get("book",""))+" · "+str(r.get("excerpt",""))[:160])
                else:
                    yield emit("tool_result",text="本次对话已关闭本地书籍检索")
                cfg=files.load_settings()
                agent=StreamingTradingAgent(llm_config=cfg)
                if not use_books:
                    agent.registry.disable("search_finance_books")
                agent.stream_answer=True
                streamed=""
                agent.attached_context="仅将以下资料作为证据，回答使用自然语言与证据编号："+json.dumps(context,ensure_ascii=False)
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
                        answer=e["content"]
                        with chats:files.save_chat_session(sid,row["messages"]+[dict(role="user",content=body.content),dict(role="assistant",content=answer)])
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
    def assets():
        refresh_held_quotes()
        with store.db() as db:
            db.execute("BEGIN")
            class SnapshotStore(Store):
                @contextmanager
                def db(self):yield db
            reader=object.__new__(SnapshotStore)
            state=personal.snapshot(reader,begin=False)
            health=personal.health(reader,state)
            prices={v["symbol"]:v["latest_price"] for v in health["cards"]}
            holdings=[]
            for row in state["positions"]:
                price=prices.get(row["symbol"])
                value=float(round(Decimal(str(price))*row["shares"],2)) if price is not None else None
                holdings.append(dict(row,latest_price=price,market_value=value))
            total=round(sum(h["market_value"] for h in holdings),2) if all(h["market_value"] is not None for h in holdings) else None
            summary={k:health[k] for k in ("cash","unrealized_pnl","max_position_pct")}
            summary.update(market_value=total,total_equity=round(total+health["cash"],2) if total is not None else None)
            return dict(summary=summary,holdings=holdings,health_check=health,watchlist=state["items"],groups=state["groups"],profile=state["profile"],rebalance_plans=[rebalance.read(db,r[0]) for r in db.execute("SELECT id FROM rebalance_plans ORDER BY created_at DESC")])
    return api
