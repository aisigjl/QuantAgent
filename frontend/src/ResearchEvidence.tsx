import { useState } from "react";
import { type Item } from "./api";
export const templates: Record<string, string> = {
  top_k_equal_weight: "Top-K 等权",
  score_weighted_long_only: "得分加权多头",
  inv_vol_weighting: "波动率倒数加权",
  drawdown_guard_defensive: "回撤防御",
};
export const pct = (v: number | null) =>
  v == null ? "—" : (100 * v).toFixed(2) + "%";
export function ExecutionSettings({
  value,
  onChange,
}: {
  value: Item;
  onChange: (v: Item) => void;
}) {
  return (
    <div className="toolbar">
      <label>
        策略模板
        <select
          value={value.strategy_template ?? ""}
          onChange={(e) =>
            onChange({ ...value, strategy_template: e.target.value || null })
          }
        >
          <option value="">既有策略</option>
          {Object.entries(templates).map(([k, n]) => (
            <option key={k} value={k}>
              {n}
            </option>
          ))}
        </select>
      </label>
      <label>
        撮合方式
        <select
          value={value.execution_constraints ? "real" : "standard"}
          onChange={(e) =>
            onChange({
              ...value,
              execution_constraints: e.target.value === "real" ? {} : null,
            })
          }
        >
          <option value="standard">标准研究模式</option>
          <option value="real">A 股真实约束</option>
        </select>
      </label>
      {value.execution_constraints && (
        <label>
          双边滑点 bps
          <input
            type="number"
            min="0"
            max="50"
            value={value.execution_constraints.slippage_bps ?? 10}
            onChange={(e) =>
              onChange({
                ...value,
                execution_constraints: {
                  ...value.execution_constraints,
                  slippage_bps: +e.target.value,
                },
              })
            }
          />
        </label>
      )}
    </div>
  );
}
export function Costs({ bt }: { bt: Item }) {
  if (bt.net_annual_return == null)
    return <p>区间收益 {bt.return_pct?.toFixed(2)}%</p>;
  return (
    <section className="costs">
      <h3>交易成本与收益归因</h3>
      <div className="lab-stats">
        {[
          ["成本加回年化估计", pct(bt.gross_annual_return)],
          ["净年化收益", pct(bt.net_annual_return)],
          ["累计交易成本", "¥" + bt.total_transaction_cost.toFixed(2)],
          ["占初始资金", pct(bt.cost_ratio)],
        ].map(([k, v]) => (
          <div key={k}>
            <small>{k}</small>
            <b>{v}</b>
          </div>
        ))}
      </div>
      <p>
        涨停买入拦截 {bt.blocked_orders_summary.blocked_limit_up}{" "}
        次　跌停卖出拦截 {bt.blocked_orders_summary.blocked_limit_down}{" "}
        次　停牌拦截 {bt.blocked_orders_summary.blocked_suspended} 次
      </p>
    </section>
  );
}
export function Evidence({ data, trace }: { data?: Item; trace?: Item }) {
  const [msg, set] = useState("");
  return (
    <details className="evidence">
      <summary>查看计算公式与执行过程</summary>
      {data && (
        <>
          <h3>四维证据评分 · {Math.round(data.confidence_score)} / 100</h3>
          {data.confidence_breakdown.map((d: Item) => (
            <div key={d.key} className="evidence-line">
              <b>{d.label}</b>
              <span>
                {d.value} × {d.max}%
              </span>
              <small>{d.reason}</small>
            </div>
          ))}
          <p>
            {data.formula} = {data.confidence_score.toFixed(2)}
          </p>
          <p>{data.uncertainty}</p>
        </>
      )}
      {trace && (
        <>
          <code>{trace.formula}</code>
          <p>{trace.process}</p>
          <pre>{JSON.stringify(trace.parameters ?? trace.params, null, 2)}</pre>
          <pre>{trace.code}</pre>
          <button
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(
                  JSON.stringify({ trace, data }, null, 2),
                );
                set("已复制");
              } catch {
                set("请选中上方内容复制");
              }
            }}
          >
            复制计算摘要
          </button>{" "}
          {msg}
        </>
      )}
    </details>
  );
}
