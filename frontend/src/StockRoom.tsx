import {StockSearch} from "./App";
import {Knowledge,SkillSelect,Evidence,MemoryNotice} from "./ResearchContext";
import { SentimentBadge } from "./SentimentBadge";
import { HistoryEvidence, TechnicalPanel } from "./StockInsights";
import { StockHeader } from "./StockHeader";
import { StockLoading, ChartLoading } from "./StockLoading";
import { BookCheck, BookOpen, ListPlus, MessagesSquare, RefreshCw, Save, ScanSearch, Star } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { lazy, Suspense } from "react";
const StockChart = lazy(() => import("./StockChart"));
import { useEffect, useId, useRef, useState } from "react";
import { api, type Item } from "./api";
import { AgentPipelineTrace, AgentPipelineDetails } from "./AgentPipelineTrace";
import { HoverTip } from "./HoverTip";
import { MetricHelp } from "./MetricHelp";
const labels: Record<string, string> = {
  macro_chain_score: "上游与宏观",
  fundamental_pit_score: "财报与估值",
  price_volume_score: "量价趋势",
  event_catalyst_score: "事件催化",
};
const fmt = (n: any) =>
  n == null
    ? "—"
    : Number(n).toLocaleString("zh-CN", { maximumFractionDigits: 2 });
export function StockRoom({ symbol, name }: { symbol: string; name?: string }) {
  const go = useNavigate();
  const [graph,Graph]=useState<Item>();
  const [docs,Docs]=useState<Item[]>([]);
  const [skills,setSkills]=useState<string[]>([]);
  const [view,setView]=useState("综合研判"),[recent,Recent]=useState<Item[]>([]),[excluded,Exclude]=useState<string[]>([]);
  useEffect(()=>{let live=true;if(view==="资讯与传导")api("/finance/knowledge-graph/subgraph?depth=2&entity="+encodeURIComponent(symbol)).then(g=>live&&Graph(g)).catch(e=>M(e.message));return()=>{live=false}},[symbol,view]);
  const stopId = useId();
  const base = "/finance/stocks/" + symbol,
    [p, P] = useState<Item>(),
    [revision, V] = useState(0),
    [report, R] = useState<Item>(),
    [pipeline, SetPipeline] = useState<Item>({}),
    [pipelineInterrupted, SetPipelineInterrupted] = useState(false),
    [phase, Phase] = useState(""),
    [input, I] = useState(""),
    [busy, B] = useState(false),
    [msg, M] = useState(""),
    [ref, F] = useState(""),
    account = "real_synced",
    [entry, E] = useState(0),
    [stop, S] = useState(0),
    [mode, T] = useState("343"),
    [calc, K] = useState<Item>(),
    [shares, H] = useState(100),
    [holding, G] = useState(false),
    [foreignRecord, ForeignRecord] = useState<Item>(),
    [cost, Cost] = useState(0);
  const keys = useRef({plan:crypto.randomUUID(),ledger:crypto.randomUUID()});
  useEffect(() => {
    let ok = true;
    P(undefined);
    R(undefined);
    SetPipeline({});
    SetPipelineInterrupted(false);
    Phase("");
    M("");

    api(base + "/fact-pack?refresh=" + !!revision)
      .then((v) => {
        if (!ok) return;
        P(v);
        const history=JSON.parse(localStorage.getItem("quantagent.recent")||"[]") as Item[];
        const next=[{symbol,name:v.name},...history.filter(r=>r.symbol!==symbol)].slice(0,10);
        Recent(next);localStorage.setItem("quantagent.recent",JSON.stringify(next));
        localStorage.setItem("quantagent.lastStock", symbol);
        localStorage.setItem("quantagent.lastStockLabel", JSON.stringify({ symbol, name: v.name }));
        E(v.quote.price || 0);
        Cost(v.quote.price || 0);
        S(+(Number(v.quote.price || 0) * 0.92).toFixed(2));
      })
      .catch((e) => ok && M(e.message));
    return () => {
      ok = false;
    };
  }, [base, revision]);
  useEffect(() => {
    let ok = true;
    K(undefined);
    keys.current = {plan:crypto.randomUUID(),ledger:crypto.randomUUID()};
    if (entry > 0 && stop > 0 && stop < entry && p?.execution_supported !== false)
      api(base + "/size", { entry, stop, account_id: account, mode })
        .then((r) => ok && K(r))
        .catch((e) => ok && M(e.message));
    return () => {
      ok = false;
    };
  }, [base, entry, stop, account, mode, p?.execution_supported]);
  useEffect(() => {
    if (p?.research_only) api("/finance/multi-asset/positions").then(v => ForeignRecord(v.items.find((r:Item)=>r.symbol===symbol))).catch(e=>M(e.message));
  }, [p?.research_only, symbol]);
  async function act(fn: () => Promise<any>) {
    B(true);
    M("");
    try {
      await fn();
    } catch (e) {
      M((e as Error).message);
    } finally {
      B(false);
    }
  }
  function refs(ids: string[]) {
    return ids.map((k) => (
      <button
        className="ref"
        key={k}
        onClick={() => {
          F(k);
          if(k.startsWith("N"))setView("资讯与传导");
          const source=report?.sources?.find((r:Item)=>r.ref===k);
          if(source){const el=document.getElementById("research-"+k) as HTMLDetailsElement|null;if(el)el.open=true}
          requestAnimationFrame(()=>document.getElementById("evidence-"+k)?.scrollIntoView({block:"center"}));
          document
            .getElementById("evidence-" + k)
            ?.scrollIntoView({ block: "center" });
        }}
      >
        [{k}]
      </button>
    ));
  }
  if (!p) return <StockLoading symbol={symbol} name={name} error={msg} />;
  const stopPresets = [
    { label: "紧止损 −5%", price: +(entry * 0.95).toFixed(2) },
    { label: "标准 −8%", price: +(entry * 0.92).toFixed(2) },
    { label: "技术位", price: calc?.technical_stop },
  ];
  return (
    <div className="room" data-view={view}><div className="room-nav"><div className="room-switcher">
      <StockSearch inline />
      <div className="room-history" aria-label="最近查看">
        <span>最近查看</span>
        {recent.map(r => <button type="button" key={r.symbol} aria-pressed={r.symbol === symbol}
          onClick={() => go("/stock/" + r.symbol, {state: {stockName: r.name}})}>{r.name || r.symbol}</button>)}
      </div>
    </div>
      {["综合研判","技术与执行","多因子拆解","资讯与传导"].map(v=><button key={v} aria-pressed={v===view} onClick={()=>setView(v)}>{v}</button>)}</div>
      <section className="panel stock-overview">
        <StockHeader pack={p} symbol={symbol}>
          <HoverTip as="button"
            disabled={busy || p.research_only}
            tip={p.research_only ? '原币持仓可在下方记录；跨币种自选联动暂不可用' : undefined}
            onClick={() =>
              act(async () => {
                const w = await api("/finance/watchlist");
                await api("/finance/watchlist", {
                  symbol,
                  name: p.name,
                  group_id: w.groups[0].id,
                });
                M("已加入自选");
              })
            }
          >
            <Star aria-hidden="true" />
            加自选
          </HoverTip>
          <button onClick={() => G(!holding)}>
            <BookOpen aria-hidden="true" />记持仓</button>
          <button onClick={() => V(revision + 1)}>
            <RefreshCw aria-hidden="true" />刷新数据
          </button>
          <button className="primary"
            onClick={() => go("/chat", { state: { stock: { symbol, name: p.name } } })}
          >
            <MessagesSquare aria-hidden="true" />带入上下文问AI
          </button>
        </StockHeader>
        {p.limitation && <p>{p.limitation}</p>}
        {!p.research_only && p.execution_supported === false && <p>该 ETF 的交易撮合尚未接入；支持行情研究和手工持仓记录，不生成调仓指令。</p>}
        {p.research_only && foreignRecord && <p>原币记录：{foreignRecord.shares} 股 · 每股成本 {foreignRecord.avg_cost} {p.currency_label}（可重新记录覆盖）</p>}
        {holding && (
          <div className="toolbar">
            <label>
              股数
              <input
                type="number"
                value={shares}
                onChange={(e) => H(+e.target.value)}
              />
            </label>
            <label>
              每股成本（{p.currency_label || "元"}）
              <input
                type="number"
                value={cost}
                onChange={(e) => Cost(+e.target.value)}
              />
            </label>
            <button className="primary"
              disabled={busy}
              onClick={() =>
                act(async () => {
                  await api(p.research_only ? "/finance/multi-asset/positions" : "/finance/portfolio/positions", {
                    symbol,
                    ...(p.research_only ? {} : {name:p.name}),
                    shares,
                    avg_cost: cost,
                  });
                  if (p.research_only) ForeignRecord({shares,avg_cost:cost});
                  G(false);
                  M(p.research_only ? "原币持仓已保存，未计入人民币资产合计" : "持仓已保存");
                })
              }
            >
              <Save aria-hidden="true" />
              保存持仓
            </button>
          </div>
        )}
      </section>
      {msg && <p role="status">{msg}</p>}
      <div className="room-grid">
        <div>
          {view==="技术与执行"&&<Suspense fallback={<ChartLoading />}>
            <StockChart
              pack={p}
              entry={entry}
              stop={stop}
              tranches={mode === "343" ? calc?.tranches : undefined}
            />
          </Suspense>}
          <section className="panel" hidden={view!=="多因子拆解"}>
            <h2>多因子共振</h2>
            {Object.entries(labels).map(([k, n]) => {
              const v = p.dimensions[k];
              return (
                <div className="factor-meter" key={k}>
                  <b>{n}</b>
                  {v == null ? (
                    <span className="factor-unavailable" aria-hidden="true" />
                  ) : (
                    <progress aria-label={n} value={v} max={100} />
                  )}
                  <span>
                    {v == null
                      ? "样本不足"
                      : v +
                        " · " +
                        (v >= 80
                          ? "强多"
                          : v >= 60
                            ? "偏多"
                            : v >= 40
                              ? "中性"
                              : "偏弱")}
                  </span>
                </div>
              );
            })}
            <fieldset><legend>参与综合评分的因子</legend>{Object.entries(labels).map(([key,label])=>{
              const input=p.factor_inputs?.[key];
              return <div key={key}><label><input type="checkbox" checked={!excluded.includes(key)} onChange={e=>Exclude(e.target.checked?excluded.filter(v=>v!==key):[...excluded,key])}/>{label}</label>
                <details><summary>公式与计算过程</summary>{input?.formula||"历史快照未保存原始公式"} · 原始值 {input?.raw==null?"—":Number(input.raw).toFixed(3)} · 截面样本 {input?.samples??"—"} · 百分位 {p.dimensions[key]??"—"}</details></div>})}
              <strong>已选因子等权平均分 {(()=>{const values=Object.entries(p.dimensions).filter(([k,v])=>!excluded.includes(k)&&typeof v==="number").map(([,v])=>Number(v));return values.length?(values.reduce((a,b)=>a+b,0)/values.length).toFixed(1):"—"})()}</strong></fieldset><HistoryEvidence pack={p} />
          </section>
          <section className="panel decision-panel" hidden={view!=="综合研判"}><h2>综合研判</h2>{report&&<p><b>一句话决断</b>　{report.sections[0].text} · {report.pipeline.nodes.risk.reasons[0]}</p>}
            <MemoryNotice symbol={symbol}/><details><summary>＋ 挂载大师视角与研报</summary><SkillSelect value={skills} onChange={setSkills}/><Knowledge onUpload={d=>Docs(v=>[...v.filter(r=>r.id!==d.id),d].slice(-8))}/></details>{docs.map(d=><button key={d.id} onClick={()=>Docs(docs.filter(x=>x.id!==d.id))}>{d.filename} ×</button>)}<Evidence data={report}/><AgentPipelineTrace nodes={pipeline} mode={report?.mode} interrupted={pipelineInterrupted} phase={phase} />
            <div className="eventbar">
              <input
                aria-label="补充突发事件或关注点"
                placeholder="补充突发事件或关注点（可选）"
                value={input}
                onChange={(e) => I(e.target.value)}
              />
              <button
                className="primary"
                disabled={busy}
                onClick={() =>
                  act(async () => {
                    R(undefined);
                    SetPipeline({});
                    SetPipelineInterrupted(false);
                    Phase("正在准备证据…");
                    let completed = false;
                    try {
                    const response = await fetch(
                      "/api/v1/stock/" + symbol + "/decision",
                      {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ focus: input, skills, documents:docs.map(d=>d.id) }),
                      },
                    );
                    if (!response.ok || !response.body)
                      throw Error("研判请求失败");
                    const reader = response.body
                      .pipeThrough(new TextDecoderStream())
                      .getReader();
                    let buf = "";
                    for (;;) {
                      const { value, done } = await reader.read();
                      if (done) break;
                      buf += value;
                      let i;
                      while ((i = buf.indexOf("\n\n")) >= 0) {
                        const ev = JSON.parse(buf.slice(6, i));
                        buf = buf.slice(i + 2);
                        if (ev.phase) Phase(ev.phase);
                        if (ev.node) SetPipeline((previous) => ({ ...previous, [ev.node.id]: { ...previous[ev.node.id], ...ev.node } }));
                        if (ev.report) {
                          R(ev.report);
                          SetPipeline(ev.report.pipeline?.nodes || {});
                          completed = true;
                        }
                        if (ev.error) throw Error(ev.error);
                      }
                    }
                    if (!completed) throw Error("研判流已中断，请重新运行");
                    } catch (error) {
                      SetPipelineInterrupted(true);
                      Phase("研判中断，未生成最终裁决");
                      throw error;
                    }
                  })
                }
              >
                <ScanSearch aria-hidden="true" />
                启动多智能体研判
              </button>
            </div>
            <AgentPipelineDetails nodes={pipeline} />
            {report && (
              report.sections.map((s: Item) => (
                <article key={s.role}>
                  <h3>{s.role}</h3>
                  <p>
                    {s.text} {refs(s.refs)}
                  </p>
                </article>
              ))
            )}
            {report?.notice && <p>{report.notice}</p>}
            {report?.breakouts?.length > 0 && (
              <>
                <h3>右侧突破确认位</h3>
                {report?.breakouts.map((r: Item) => (
                  <p key={r.field}>
                    {r.label} · {r.value} {refs([r.ref])}
                  </p>
                ))}
              </>
            )}
            {report?.redlines?.length > 0 && <h3>逻辑证伪红线</h3>}
            {report?.redlines.map((r: Item) => (
              <p key={r.field}>
                {r.label} · {r.value} {refs([r.ref])}
              </p>
            ))}
          </section>
          {view==="技术与执行"&&<TechnicalPanel key={symbol} symbol={symbol} pack={p} />}
        </div>
        <div>
          <section className="panel position-sizing" hidden={p.execution_supported === false || view!=="技术与执行"}>
            <div className="sizing-heading">
              <h2>止损与分批建仓</h2>
              <span className="pill">实盘账本</span>
            </div>
            <div className="sizing-prices">
              <label>
                <span>参考买入价</span>
                <input
                  type="number"
                  step=".01"
                  value={entry}
                  onChange={(e) => E(+e.target.value)}
                />
              </label>
              <div>
                <span>
                  <label htmlFor={stopId}>止损价</label>
                  <MetricHelp name="止损价" icon="info" description="用你愿意认赔离场的价格，结合单笔可亏预算反推股数。" />
                </span>
                <input
                  id={stopId}
                  type="number"
                  step=".01"
                  value={stop}
                  onChange={(e) => S(+e.target.value)}
                />
              </div>
            </div>
            <div className="stop-presets" role="group" aria-label="止损价预设">
              {stopPresets.map(({ label, price }) => (
                <button key={label} type="button" disabled={!(price > 0)}
                  aria-pressed={price > 0 && stop === price} onClick={() => S(price)}>
                  <span>{label}</span>
                  <strong>{price > 0 ? price.toFixed(2) : "—"}</strong>
                </button>
              ))}
            </div>
            <div className="sizing-modes" role="group" aria-label="建仓方式">
              {[
                ["single", "单笔试探"],
                ["343", "3-4-3 分批建仓"],
              ].map(([k, n]) => (
                <button key={k} aria-pressed={mode === k} onClick={() => T(k)}>
                  {n}
                </button>
              ))}
            </div>
            {stop >= entry && <p role="alert">止损价须低于买入价</p>}
            {!calc&&stop>0&&stop<entry&&<small role="status">正在核对价格与账户预算…</small>}
            {calc && (
              <>
                <h3>
                  {calc.shares} 股 · {calc.status}
                </h3>
                <p>
                  预计占用 {fmt(calc.capital)} 元　按止损价成交的损失{" "}
                  {fmt(calc.loss)} 元
                </p>
                {calc.tranches.map((r: Item) => (
                  <div className="evidence-line" key={r.label}>
                    {r.label}　
                    {r.shares
                      ? r.price + " 元 × " + r.shares + " 股"
                      : "单档预算不足 1 手，已跳过"}
                  </div>
                ))}
                <small>跳空或跌停可能导致实际损失超过预算。</small>
                {msg&&<p role="status">{msg}</p>}
                <div className="toolbar">
                  <button
                    disabled={busy || !calc.shares}
                    onClick={() =>
                      act(async () => {
                        await api(base + "/save-plan", {
                          account_id: account,
                          entry,
                          stop,
                          mode,
                          destination: "plan",
                          ledger_id: "real_synced",
                          request_id: keys.current.plan,
                        });
                        M("已加入今日调仓清单");
                      })
                    }
                  >
                    <ListPlus aria-hidden="true" />
                    写入今日调仓清单
                  </button>
                  <button
                    disabled={busy || !calc.shares}
                    onClick={() =>
                      act(async () => {
                        await api(base + "/save-plan", {
                          account_id: account,
                          entry,
                          stop,
                          mode,
                          destination: "ledger",
                          ledger_id: "real_synced",
                          request_id: keys.current.ledger,
                        });
                        M("已记录首档成交与保护位");
                      })
                    }
                  >
                    <BookCheck aria-hidden="true" />
                    确认首档已成交并记账
                  </button>
                </div>
              </>
            )}
          </section>
          <section className="panel" hidden={view!=="资讯与传导"}>
            <h2>产业链传导 · 一至两跳</h2>
            {graph?.edges.map((edge:Item)=><p key={edge.edge_id}>{graph.nodes.find((n:Item)=>n.id===edge.source_entity)?.name} → {graph.nodes.find((n:Item)=>n.id===edge.target_entity)?.name} · {edge.evidence_note}</p>)}
            {graph&&!graph.edges.length&&<p>当前关系库尚未收录可核验的传导路径。</p>}<h2>个股资讯与公告</h2>
            {p.news.slice(0, 15).map((n: Item) => (
              <p
                key={n.id}
                id={"evidence-" + n.id}
                className={ref === n.id ? "selected" : ""}
              >
                <a href={n.url} rel="noreferrer" target="_blank">
                  [{n.id}] {n.title}
                </a> <SentimentBadge item={n} />
                <small className="news-date">
                  {n.published_at?.slice(0, 10)} · {n.source}
                </small>
              </p>
            ))}
            {!p.news.length &&
              (p.news_status === "unreachable"
                ? "当前网络暂未拉取到最新资讯，点击重试"
                : "公开源近 30 日未返回匹配条目")}
          </section>
        </div>
      </div>
      {ref?.startsWith("F") && (
        <aside>
          证据 [{ref}] · {p.facts.find((f: Item) => f.id === ref)?.label}
        </aside>
      )}
      <small>仅供投研参考，非投资建议。</small>
    </div>
  );
}
