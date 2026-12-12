import { SentimentBadge, SentimentMeter } from "./SentimentBadge";
import { BookCheck, BookOpen, ListPlus, MessagesSquare, RefreshCw, Save, ScanSearch, Star } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { lazy, Suspense } from "react";
const StockChart = lazy(() => import("./StockChart"));
import { useEffect, useRef, useState } from "react";
import { api, type Item } from "./api";
import { AgentPipelineTrace } from "./AgentPipelineTrace";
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
export function StockRoom({ symbol }: { symbol: string }) {
  const go = useNavigate();
  const base = "/finance/stocks/" + symbol,
    [p, P] = useState<Item>(),
    [revision, V] = useState(0),
    [report, R] = useState<Item>(),
    [pipeline, SetPipeline] = useState<Item>({}),
    [pipelineInterrupted, SetPipelineInterrupted] = useState(false),
    [matrix, Matrix] = useState<Item>(),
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
  const key = useRef(crypto.randomUUID());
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
        localStorage.setItem("quantagent.lastStock", symbol);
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
    key.current = crypto.randomUUID();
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
          document
            .getElementById("evidence-" + k)
            ?.scrollIntoView({ block: "center" });
        }}
      >
        [{k}]
      </button>
    ));
  }
  if (!p)
    return (
      <section className="panel" role="status">
        {msg || "正在核对公司行情、公告及历史样本…"}
      </section>
    );
  const t = p.technical,
    a = p.analogues,
    q = p.quote;
  return (
    <div className="room">
      <section className="panel">
        <div className="section-title">
          <div>
            <small>
              {p.industry || "公司资料"} · {symbol}
            </small>
            <h2>
              {p.name}{" "}
              <strong className={q.change_pct > 0 ? "gain" : "loss"}>
                {fmt(q.price)} {p.currency_label || "元"}　{fmt(q.change_pct)}%
              </strong>
            </h2>
          </div>
          <div className="actions stock-actions">
            <button onClick={() => V(revision + 1)}>
              <RefreshCw aria-hidden="true" />刷新数据
            </button>
            <button className="primary"
              onClick={() =>
                go("/chat", { state: { stock: { symbol, name: p.name } } })
              }
            >
              <MessagesSquare aria-hidden="true" />
              带上下文去对话
            </button>
          </div>
        </div>
        <p>{p.market} · {p.rules_label}{q.data_status === 'stale' ? ' · 行情源不可用，展示历史缓存' : ''}</p>
        {p.limitation && <p>{p.limitation}</p>}
        {!p.research_only && p.execution_supported === false && <p>该 ETF 的交易撮合尚未接入；支持行情研究和手工持仓记录，不生成调仓指令。</p>}
        <SentimentMeter value={p.sentiment} />
        {p.social_heat && <p>公开关注热度：排名 {p.social_heat.rank} · {p.social_heat.as_of} · {p.social_heat_status==='stale'?'历史缓存':'来源返回'} · {p.social_heat.basis}</p>}
        <p>
          {q.source} · {q.as_of}　近 20 日区间 {fmt(t.low_20d)}–
          {fmt(t.high_20d)}
        </p>
        <div className="toolbar">
          {p.anchors.map((v: Item) => (
            <span className="pill" key={v.symbol}>
              {v.name}　5 日 {fmt(v.return_5d)}% · 20 日 {fmt(v.return_20d)}%
            </span>
          ))}
        </div>
        <div className="toolbar">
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
        </div>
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
          <Suspense fallback={<p>正在加载 K 线…</p>}>
            <StockChart
              pack={p}
              entry={entry}
              stop={stop}
              tranches={mode === "343" ? calc?.tranches : undefined}
            />
          </Suspense>
          <section className="panel">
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
            <h3>历史相似情境</h3>
            <p>
              {a.relaxed ? "已适度放宽相似区间，命中" : "观察到"}{" "}
              {a.sample_count} 次{a.sample_count < 3 ? "（样本偏少）" : ""}，后
              10 日胜率 {fmt(a.win_rate_10d)}
              %，平均收益 {fmt(a.avg_return_10d)}%，最大回调{" "}
              {fmt(a.max_drawdown_10d)}%。
            </p>
            <details>
              <summary>证据评分 {p.confidence}/100 · 查看计算依据</summary>
              <p>{p.formula}</p>
              {p.breakdown.map((r: Item) => (
                <p key={r.key}>
                  {r.label} · {r.reason}
                </p>
              ))}
              <code>sum(value × weight)</code>
            </details>
          </section>
          <section className="panel">
            <h2>多智能体研判</h2>
            <AgentPipelineTrace nodes={pipeline} mode={report?.mode} interrupted={pipelineInterrupted} />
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
                        body: JSON.stringify({ focus: input }),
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
            <p role="status">{phase}</p>
            {report ? (
              report.sections.map((s: Item) => (
                <article key={s.role}>
                  <h3>{s.role}</h3>
                  <p>
                    {s.text} {refs(s.refs)}
                  </p>
                </article>
              ))
            ) : (
              <p>点击启动后生成研判。</p>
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
            <h3>逻辑证伪红线</h3>
            {report?.redlines.map((r: Item) => (
              <p key={r.field}>
                {r.label} · {r.value} {refs([r.ref])}
              </p>
            ))}
          </section>
          <details
            onToggle={(e) => {
              if (e.currentTarget.open && !matrix)
                api("/stock/" + symbol + "/technical-matrix")
                  .then(Matrix)
                  .catch((e) => M(e.message));
            }}
          >
            <summary>扩展技术指标与价格行为</summary>
            {matrix && (
              <>
                <p>{matrix.indicators.summary}</p>
                {Object.entries(matrix.indicators.indicators || {}).map(
                  ([k, v]) => (
                    <p key={k}>
                    <b>{k.toUpperCase()}</b><MetricHelp name={k.toUpperCase()} />　
                      {Object.entries(v as Item)
                        .filter(([, x]) => typeof x === "number")
                        .map(([n, x]) => n + " " + fmt(x))
                        .join(" · ")}
                    </p>
                  ),
                )}
                <p>{matrix.price_action.summary}</p>
              </>
            )}
          </details>
        </div>
        <div>
          <section className="panel" hidden={p.execution_supported === false}>
            <h2>止损与分批建仓</h2>
            <p>实盘账本</p>
            <div className="toolbar">
              <label>
                参考买入价
                <input
                  type="number"
                  step=".01"
                  value={entry}
                  onChange={(e) => E(+e.target.value)}
                />
              </label>
              <label>
                止损价 <HoverTip as="span" tabIndex={0} aria-label="止损价说明" tip="用你愿意认赔离场的价格，结合单笔可亏预算反推股数。">ⓘ</HoverTip>
                <input
                  type="number"
                  step=".01"
                  value={stop}
                  onChange={(e) => S(+e.target.value)}
                />
              </label>
            </div>
            <div className="toolbar">
              {[0.95, 0.92].map((v, i) => (
                <button key={v} onClick={() => S(+(entry * v).toFixed(2))}>
                  {i ? "标准 −8%" : "紧止损 −5%"} · {(entry * v).toFixed(2)}
                </button>
              ))}
              {calc?.technical_stop && (
                <button onClick={() => S(calc.technical_stop)}>
                  技术位 {calc.technical_stop}
                </button>
              )}
            </div>
            <div className="toolbar">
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
                <div className="toolbar">
                  <button
                    disabled={busy || !calc.shares}
                    onClick={() =>
                      act(async () => {
                        const r = await api(base + "/save-plan", {
                          account_id: account,
                          entry,
                          stop,
                          mode,
                          destination: "plan",
                          ledger_id: "real_synced",
                          request_id: key.current,
                        });
                        M("已加入今日调仓清单 · " + r.id);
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
                          request_id: key.current,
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
          <section className="panel">
            <h2>个股资讯与公告</h2>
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
