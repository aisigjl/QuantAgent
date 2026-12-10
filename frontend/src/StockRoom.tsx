import { lazy, Suspense } from "react";
const StockChart = lazy(() => import("./StockChart"));
import { useEffect, useRef, useState } from "react";
import { api, type Item } from "./api";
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
const questions = [
  "按我的账户算分批建仓计划",
  "对比同行业龙头",
  "如果回调 5% 值不值得接",
];
export function StockRoom({ symbol }: { symbol: string }) {
  const base = "/finance/stocks/" + symbol,
    [p, P] = useState<Item>(),
    [revision, V] = useState(0),
    [report, R] = useState<Item>(),
    [chat, C] = useState<Item[]>([]),
    [input, I] = useState(""),
    [busy, B] = useState(false),
    [msg, M] = useState(""),
    [ref, F] = useState(""),
    [accounts, A] = useState<Item[]>([]),
    [account, U] = useState("real_synced"),
    [entry, E] = useState(0),
    [stop, S] = useState(0),
    [mode, T] = useState("single"),
    [calc, K] = useState<Item>(),
    [ledgers, L] = useState<Item[]>([]),
    [lid, Lid] = useState(""),
    [shares, H] = useState(100),
    [holding, G] = useState(false),
    [cost, Cost] = useState(0);
  const key = useRef(crypto.randomUUID());
  useEffect(() => {
    let ok = true;
    P(undefined);
    R(undefined);
    M("");
    C([]);
    api(base + "/fact-pack?refresh=" + !!revision)
      .then((v) => {
        if (!ok) return;
        P(v);
        E(v.quote.price || 0);
        Cost(v.quote.price || 0);
        S(+(Number(v.quote.price || 0) * 0.92).toFixed(2));
        api(base + "/report", {})
          .then((r) => ok && R(r))
          .catch((e) => ok && M(e.message));
      })
      .catch((e) => ok && M(e.message));
    return () => {
      ok = false;
    };
  }, [base, revision]);
  useEffect(() => {
    api("/finance/accounts")
      .then(A)
      .catch((e) => M(e.message));
    api("/finance/paper/portfolios")
      .then((v) =>
        L(v.filter((r: Item) => r.portfolio_mode === "manual_ledger")),
      )
      .catch((e) => M(e.message));
  }, []);
  useEffect(() => {
    let ok = true;
    K(undefined);
    key.current = crypto.randomUUID();
    if (entry > 0 && stop > 0 && stop < entry)
      api(base + "/size", { entry, stop, account_id: account, mode })
        .then((r) => ok && K(r))
        .catch((e) => ok && M(e.message));
    return () => {
      ok = false;
    };
  }, [base, entry, stop, account, mode]);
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
  async function ask(q: string) {
    if (!q.trim()) return;
    await act(async () => {
      const question = { role: "user", content: q };
      const r = await api(base + "/chat", {
        account_id: account,
        messages: [
          ...chat.map((m) => ({ role: m.role, content: m.content })),
          question,
        ].slice(-20),
      });
      C([
        ...chat,
        question,
        {
          role: "assistant",
          content: r.answer.text,
          refs: r.answer.refs,
          tools: r.tools,
        },
      ]);
      I("");
    });
  }
  function refs(ids: string[]) {
    return ids.map((k) => (
      <button className="ref" key={k} onClick={() => F(k)}>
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
    q = p.quote,
    show =
      [...p.facts, ...p.news].find((x: Item) => x.id === ref) ??
      chat
        .flatMap((m) =>
          Object.entries(m.tools || {}).map(([id, value]) => ({ id, value })),
        )
        .find((x) => x.id === ref);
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
                {fmt(q.price)}　{fmt(q.change_pct)}%
              </strong>
            </h2>
          </div>
          <button onClick={() => V(revision + 1)}>刷新数据</button>
        </div>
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
          <button
            disabled={busy}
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
            加自选
          </button>
          <button onClick={() => G(!holding)}>记持仓</button>
        </div>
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
              每股成本
              <input
                type="number"
                value={cost}
                onChange={(e) => Cost(+e.target.value)}
              />
            </label>
            <button
              disabled={busy}
              onClick={() =>
                act(async () => {
                  await api("/finance/portfolio/positions", {
                    symbol,
                    name: p.name,
                    shares,
                    avg_cost: cost,
                  });
                  G(false);
                  M("持仓已保存");
                })
              }
            >
              保存持仓
            </button>
          </div>
        )}
      </section>
      {msg && <p role="status">{msg}</p>}
      <Suspense fallback={<p>正在加载 K 线…</p>}>
        <StockChart
          pack={p}
          entry={entry}
          stop={stop}
          tranches={mode === "343" ? calc?.tranches : undefined}
        />
      </Suspense>
      <div className="room-grid">
        <div>
          <section className="panel">
            <h2>多因子共振</h2>
            {Object.entries(labels).map(([k, n]) => {
              const v = p.dimensions[k];
              return (
                <div className="factor-meter" key={k}>
                  <b>{n}</b>
                  <progress value={v ?? 0} max={100} />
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
              <summary>置信度 {p.confidence}/100 · 查看计算依据</summary>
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
            <h2>多空研判</h2>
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
              <p role="status">研究员正在核对证据…</p>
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
          <section className="panel" id="copilot">
            <h2>自由追问</h2>
            {chat.map((m, i) => (
              <article key={i}>
                <b>{m.role === "user" ? "你的问题" : "研究搭档"}</b>
                <p>
                  {m.content} {refs(m.refs || [])}
                </p>
                {m.tools?.F7 && (
                  <small>
                    账户试算 · {m.tools.F7.shares} 股，计划止损损失{" "}
                    {fmt(m.tools.F7.loss)} 元
                  </small>
                )}
              </article>
            ))}
            <div className="toolbar">
              {questions.map((s) => (
                <button disabled={busy} key={s} onClick={() => ask(s)}>
                  {s}
                </button>
              ))}
            </div>
            <label>
              继续追问
              <input
                value={input}
                onChange={(e) => I(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !busy) ask(input);
                }}
              />
            </label>
            <button disabled={busy || !input.trim()} onClick={() => ask(input)}>
              {busy ? "处理中…" : "发送问题"}
            </button>
          </section>
        </div>
        <div>
          <section className="panel">
            <h2>止损与分批建仓</h2>
            <label>
              研究账户
              <select value={account} onChange={(e) => U(e.target.value)}>
                {accounts.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.account.name}
                  </option>
                ))}
              </select>
            </label>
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
              <label title="用你愿意认赔离场的价格，结合单笔可亏预算反推股数。">
                止损价 ⓘ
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
                    {r.label}　{r.price} 元 × {r.shares} 股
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
                          request_id: key.current,
                        });
                        location.href =
                          "/studio/watchlist?plans=1&plan_id=" + r.id;
                      })
                    }
                  >
                    写入今日调仓清单
                  </button>
                  <select
                    aria-label="实盘账本"
                    value={lid}
                    onChange={(e) => Lid(e.target.value)}
                  >
                    <option value="">选择实盘账本</option>
                    {ledgers.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.name}
                      </option>
                    ))}
                  </select>
                  <button
                    disabled={busy || !lid || !calc.shares}
                    onClick={() =>
                      act(async () => {
                        await api(base + "/save-plan", {
                          account_id: account,
                          entry,
                          stop,
                          mode,
                          destination: "ledger",
                          ledger_id: lid,
                          request_id: key.current,
                        });
                        M("已记录首档成交与保护位");
                      })
                    }
                  >
                    确认首档已成交并记账
                  </button>
                </div>
              </>
            )}
          </section>
          <section className="panel">
            <h2>个股资讯与公告</h2>
            {p.news.slice(0, 15).map((n: Item) => (
              <p key={n.id}>
                <a href={n.url} rel="noreferrer" target="_blank">
                  [{n.id}] {n.title}
                </a>
                <small>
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
      {ref && (
        <dialog open className="evidence-pop">
          <button onClick={() => F("")}>关闭证据</button>
          <h3>
            [{ref}] {show?.label || show?.title}
          </h3>
          {show?.url ? (
            <a href={show.url} target="_blank" rel="noreferrer">
              查看原文
            </a>
          ) : (
            <pre>{JSON.stringify(show?.value, null, 2)}</pre>
          )}
        </dialog>
      )}
      <small>仅供投研参考，非投资建议。</small>
    </div>
  );
}
