import { lazy, Suspense, useState } from "react";
import { api, type Item } from "./api";
import { QuantLab } from "./QuantLab";
const ReturnComparison = lazy(() => import("./ReturnComparison"));
const ideas = [
  ["顺势追强", "mom_nd", "top_k_equal_weight"],
  ["低估高股息", "dividend_yield_pit", "score_weighted_long_only"],
  ["跌深反弹", "rev_short_nd", "top_k_equal_weight"],
  ["稳健控回撤", "vol_nd", "drawdown_guard_defensive"],
];
export default function SimpleStrategy() {
  const [pro, P] = useState(false),
    [idea, I] = useState(0),
    [cash, C] = useState(100000),
    [days, D] = useState(250),
    [real, R] = useState(true),
    [out, O] = useState<Item>(),
    [busy, B] = useState(false),
    [err, E] = useState("");
  return (
    <>
      <div className="toolbar">
        <button aria-pressed={pro} onClick={() => P(!pro)}>
          {pro ? "返回新手人话模式" : "切换专业量化模式"}
        </button>
      </div>
      {pro ? (
        <>
          <QuantLab strategy />
          {out && (
            <details>
              <summary>专业绩效指标</summary>
              {Object.entries({
                sortino: "Sortino 比率",
                cvar95: "CVaR（95%）",
                win_rate: "日胜率",
                payoff: "盈亏比",
              }).map(([k, n]) => (
                <p key={k}>
                  {n} ·{" "}
                  {out.performance[k] == null
                    ? "—"
                    : k === "cvar95" || k === "win_rate"
                      ? (out.performance[k] * 100).toFixed(2) + "%"
                      : out.performance[k].toFixed(2)}
                </p>
              ))}
            </details>
          )}
        </>
      ) : (
        <section className="panel">
          <h2>你想用什么选股思路？</h2>
          <div className="toolbar">
            {ideas.map(([n], i) => (
              <button key={n} aria-pressed={idea === i} onClick={() => I(i)}>
                {n}
              </button>
            ))}
          </div>
          <div className="toolbar">
            <label>
              模拟投入本金（元）
              <input
                type="number"
                value={cash}
                onChange={(e) => C(+e.target.value)}
              />
            </label>
            <label>
              观察区间
              <select value={days} onChange={(e) => D(+e.target.value)}>
                <option value={250}>近一年</option>
                <option value={500}>近两年</option>
                <option value={750}>近三年</option>
              </select>
            </label>
            <label>
              <input
                type="checkbox"
                checked={real}
                onChange={(e) => R(e.target.checked)}
              />
              计入 A 股税费与涨跌停
            </label>
          </div>
          <button
            disabled={busy}
            onClick={async () => {
              B(true);
              E("");
              O(undefined);
              try {
                O(
                  await api("/finance/strategies/beginner", {
                    idea: ideas[idea][1],
                    capital: cash,
                    sessions: days,
                    real,
                  }),
                );
              } catch (e) {
                E((e as Error).message);
              } finally {
                B(false);
              }
            }}
          >
            {busy ? "正在回测…" : "看看历史表现"}
          </button>
          {err && <p role="alert">{err}</p>}
          {out && (
            <article>
              <Suspense fallback={null}>
                <ReturnComparison result={out} />
              </Suspense>
              <h3>
                策略累计{out.profit >= 0 ? "盈利" : "亏损"}{" "}
                {Math.abs(out.profit).toLocaleString()} 元
              </h3>
              <p>
                同期沪深 300{" "}
                {out.benchmark_profit == null
                  ? "缺少同期报价"
                  : out.benchmark_profit.toLocaleString() + " 元"}
                ，策略最大回撤 {out.drawdown.toFixed(2)}%。
              </p>
              <p>
                {out.downside == null
                  ? "区间内没有可对照的大跌日。"
                  : "指数跌超 2% 的交易日，策略平均相对收益为 " +
                    out.downside.toFixed(2) +
                    " 个百分点。"}
              </p>
              <small>
                实际样本 {out.window.join(" 至 ")} · {out.sessions} 个交易日
              </small>
            </article>
          )}
        </section>
      )}
    </>
  );
}
