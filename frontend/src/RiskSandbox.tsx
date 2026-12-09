import { useEffect, useState } from "react";
import { api } from "./api";
import type { Item } from "./api";
import { Hint, explanations } from "./StudyVisuals";

const labels: Record<string, string> = {
  eligible: "通过",
  limited: "限量放行",
  blocked: "阻断",
  hold: "维持",
};
const money = (n: number) =>
  n.toLocaleString("zh-CN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
const key = (a: Item) => a.id + "@" + a.version;
export function RiskSandbox() {
  const source = new URLSearchParams(location.search).get("source_run_id");
  const [accounts, setAccounts] = useState<Item[]>([]),
    [account, setAccount] = useState(""),
    [bundle, setBundle] = useState<Item>(),
    [catalog, setCatalog] = useState<Item[]>([]);
  const [ticker, setTicker] = useState(""),
    [side, setSide] = useState("buy"),
    [qty, setQty] = useState(10000),
    [stop, setStop] = useState(8);
  const [result, setResult] = useState<Item>(),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  useEffect(() => {
    let active = true;
    Promise.all([
      api("/finance/accounts"),
      api(
        source
          ? "/finance/quant/runs/" + encodeURIComponent(source)
          : "/finance/quant/sample",
      ),
    ])
      .then(([list, r]) => {
        if (!active) return;
        const study = r.study,
          data = study?.bundle || r,
          selected =
            study?.account || list.find((a:Item)=>a.id===new URLSearchParams(location.search).get("account_id")) ||
            list.find((a: Item) => a.id === "preset-balanced") ||
            list[0];
        setAccounts(
          selected && !list.some((a: Item) => key(a) === key(selected))
            ? [selected, ...list]
            : list,
        );
        setBundle(data);
        setCatalog(study?.strategy_catalog || r.catalog?.strategy_specs || []);
        if (selected) setAccount(key(selected));
        const proposal = study?.settings.proposal;
        const requested=new URLSearchParams(location.search).get("ticker");
        if(requested&&!data.universe.includes(requested)){setError("冻结行情未覆盖所选标的，无法试算");setBundle(undefined)}
        setTicker(proposal?.ticker || requested || data.event.origin);
        setSide(proposal?.action || "buy");
        setQty(proposal?.quantity ?? 10000);
        setStop(proposal?.stop_price ?? 8);
      })
      .catch((e) => active && setError(e.message));
    return () => {
      active = false;
    };
  }, [source]);
  const selected = accounts.find((a) => key(a) === account),
    profile = selected?.account;
  const positions: Item[] = profile?.positions || [];
  const prices = positions.map(
    (p) =>
      bundle?.closing_prices?.[p.ticker] ??
      bundle?.markets?.[p.ticker]?.bars?.at(-1)?.close,
  );
  const equity =
    profile && prices.every(Number.isFinite)
      ? profile.cash +
        positions.reduce((v, p, i) => v + p.quantity * prices[i], 0)
      : null;
  async function trial() {
    if (!selected) return;
    setBusy(true);
    setError("");
    setResult(undefined);
    try {
      setResult(
        await api("/finance/risk/evaluate", {
          account_id: selected.id,
          account_version: selected.version,
          source_run_id: source,
          proposal: {
            ticker,
            action: side,
            quantity: qty,
            stop_price: side === "buy" ? stop : null,
          },
        }),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const d = result?.decision,
    c = d?.calculation;
  return (
    <>
      <div className="sandbox-grid">
        <section className="panel">
          <h2>单笔下单风控试算器</h2>
          <form
            onChange={() => {
              setResult(undefined);
              setError("");
            }}
            onSubmit={(e) => {
              e.preventDefault();
              void trial();
            }}
          >
            <fieldset disabled={busy}>
              <label>
                研究账户
                <select
                  value={account}
                  onChange={(e) => setAccount(e.target.value)}
                >
                  {accounts.map((a) => (
                    <option key={key(a)} value={key(a)}>
                      {a.account.name} · v{a.version}
                    </option>
                  ))}
                </select>
              </label>
              {profile && (
                <p>
                  可用现金 {money(profile.cash)} 元 · 总资产{" "}
                  {equity === null ? "待估值" : money(equity) + " 元"}
                  <br />
                  持仓{" "}
                  {positions
                    .map((p) => p.ticker + " " + p.quantity + " 股")
                    .join("、") || "空仓"}
                </p>
              )}
              <label>
                标的
                <select
                  value={ticker}
                  onChange={(e) => setTicker(e.target.value)}
                >
                  {bundle?.universe.map((t: string) => (
                    <option key={t} value={t}>
                      {bundle.names?.[t] || bundle.markets?.[t]?.name} {t}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                方向
                <select value={side} onChange={(e) => setSide(e.target.value)}>
                  <option value="buy">买入</option>
                  <option value="sell">卖出</option>
                  <option value="hold">维持</option>
                </select>
              </label>
              {side === "buy" && (
                <label>
                  条件止损价
                  <input
                    type="number"
                    required
                    min=".01"
                    step=".01"
                    value={stop}
                    onChange={(e) => setStop(+e.target.value)}
                  />
                </label>
              )}
              <label>
                申请股数
                <input
                  type="number"
                  required
                  min="0"
                  value={qty}
                  onChange={(e) => setQty(+e.target.value)}
                />
              </label>
              <button className="primary" disabled={!bundle || !selected}>
                立即试算
              </button>
            </fieldset>
          </form>
        </section>
        <section className="panel" aria-live="polite">
          <h2>风控结果</h2>
          {error && <p role="alert">{error}</p>}
          {!result ? (
            <p>
              {busy
                ? "正在核对账户…"
                : "选择账户和下单条件后，可查看许可股数及风险预算。"}
            </p>
          ) : (
            <>
              <strong className={"decision " + d.status}>
                {labels[d.status]}
              </strong>
              <h3>许可 {d.quantity} 股</h3>
              <p>
                {result.date} 收盘 · 申请 {d.requested} 股
              </p>
              {d.reasons.map((r: string) => (
                <p key={r}>{r}</p>
              ))}
              {c.planned_loss != null && (
                <p>
                  许可数量的含费用止损风险 {money(c.planned_loss)} 元 / 预算{" "}
                  {money(c.risk_budget)} 元
                </p>
              )}
              <p>
                可用现金 {money(profile.cash)} 元 · T+1 可卖{" "}
                {positions.find((p) => p.ticker === ticker)?.sellable || 0} 股{" "}
                <Hint text={explanations.sell} />
              </p>
            </>
          )}
        </section>
      </div>
      <section className="panel">
        <h2>预设策略目录</h2>
        {catalog.map((r) => (
          <details key={r.id}>
            <summary>{r.name}</summary>
            <p>
              {r.scope}。{r.rule}
            </p>
          </details>
        ))}
      </section>
    </>
  );
}
