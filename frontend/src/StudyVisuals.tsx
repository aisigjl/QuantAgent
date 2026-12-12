import { MetricHelp } from "./MetricHelp";
import { ChartTooltip } from "./ChartTooltip";
import { useState } from "react";
import {
  ResponsiveContainer,
  LineChart,
  Line,
  BarChart,
  Bar,
  CartesianGrid,
  XAxis,
  YAxis,
} from "recharts";
import type { Item } from "./api";

export const strategyNames: Record<string, string> = {
  timing: "动量择时",
  rank: "动量排序",
  overlay: "排名加新闻过滤",
};
const colors = ["#3c889b", "#8463ac", "#cc7936"];
export function Hint({ text }: { text: string }) {
  return <MetricHelp name="指标" description={text} />;
}
export const explanations = {
  rank: "衡量因子对后续收益排名的预测能力。绝对值越大，选股区分度越强，符号表示方向。",
  drawdown: "从一段时间内的账户最高点，到后续低点的最大跌幅。",
  decay: "每过一个半衰期，公告对研究标的的影响力减半。",
  sell: "A 股当天买入的股票次日才能卖出。空仓账户无法卖空。",
};
function NetTooltip({
  active,
  payload,
  label,
}: {
  active?: boolean;
  payload?: readonly Item[];
  label?: string | number;
}) {
  if (!active || !payload?.length) return null;
  const row = payload[0].payload;
  return (
    <div>
      <b>{label}</b>
      {Object.entries(strategyNames).map(([id, name]) => (
        <p key={id}>
          {name}　{row[id].toFixed(4)}　收益 {((row[id] - 1) * 100).toFixed(2)}
          %　相对排序 {((row[id] - row.rank) * 100).toFixed(2)} 个百分点
        </p>
      ))}
    </div>
  );
}
export function StrategyChart({ results }: { results: Item }) {
  const keys = Object.keys(strategyNames);
  const data = results.rank.equity.map((point: Item, i: number) =>
    Object.fromEntries([
      ["date", point.date],
      ...keys.map((k) => [
        k,
        results[k].equity[i].equity / results[k].initial_cash,
      ]),
    ]),
  );
  const metrics = [
    ["return_pct", "扣费收益", "%"],
    ["max_drawdown_pct", "最大回撤", "%"],
    ["fees", "交易费用", " 元"],
    ["stress_return_pct", "压力收益", "%"],
  ];
  return (
    <>
      <h3>策略净值对照</h3>
      <div className="plot-key">
        {keys.map((k, i) => (
          <span key={k} style={{ color: colors[i] }}>
            ● {strategyNames[k]}
          </span>
        ))}
      </div>
      <ResponsiveContainer width="100%" height={255}>
        <LineChart
          data={data}
          margin={{ top: 12, right: 20, left: 0, bottom: 3 }}
        >
          <CartesianGrid strokeDasharray="3 5" vertical={false} />
          <XAxis
            dataKey="date"
            tickFormatter={(x) => x.slice(5)}
            minTickGap={46}
          />
          <YAxis
            domain={["auto", "auto"]}
            tickFormatter={(v) => v.toFixed(2)}
            width={52}
          />
          <ChartTooltip content={props => <NetTooltip {...props} />} />
          {keys.map((k, i) => (
            <Line
              key={k}
              dataKey={k}
              stroke={colors[i]}
              dot={false}
              strokeWidth={2.6}
              isAnimationActive={false}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
      <div className="table-scroll">
        <table className="metric-table">
          <thead>
            <tr>
              <th>策略</th>
              {metrics.map(([k, label]) => (
                <th key={k}>
                  {label}
                  {k === "max_drawdown_pct" && (
                    <Hint text={explanations.drawdown} />
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {keys.map((k) => (
              <tr key={k}>
                <th>{strategyNames[k]}</th>
                {metrics.map(([metric, , unit]) => {
                  const value = results[k][metric];
                  const vals = keys.map((id) => results[id][metric]);
                  const best =
                    metric === "fees" || metric === "max_drawdown_pct"
                      ? Math.min(...vals)
                      : Math.max(...vals);
                  return (
                    <td key={metric} className={value === best ? "best" : ""}>
                      {value.toFixed(2)}
                      {unit}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
export function FactorChart({ report }: { report: Item }) {
  const study = report.study,
    tests = report.stages["factor.evaluate"];
  const defaultFactor = study.active_factor || study.settings.factor;
  const [factor, setFactor] = useState(defaultFactor),
    [horizon, setHorizon] = useState(5);
  const rows = tests[factor]?.test || [];
  const row = rows.find((r: Item) => r.horizon === horizon) || rows[0];
  if (!row) return <p>当前窗口没有可检验的因子样本。</p>;
  const fmt = (v: number | null | undefined) =>
    v == null ? "样本不足" : v.toFixed(4);
  return (
    <>
      <h3>因子检验</h3>
      <div className="toolbar">
        <label>
          因子
          <select value={factor} onChange={(e) => setFactor(e.target.value)}>
            {Object.keys(tests).map((k) => (
              <option key={k} value={k}>
                {study.catalog?.find((v: Item) => v.id === k)?.name || k}
              </option>
            ))}
          </select>
        </label>
        <label>
          收益标签
          <select value={horizon} onChange={(e) => setHorizon(+e.target.value)}>
            {rows.map((r: Item) => (
              <option key={r.horizon} value={r.horizon}>
                {r.horizon} 个交易日
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="stat-strip">
        {[
          ["有效日期", row.valid_dates],
          ["Rank IC", fmt(row.rank_ic_mean)],
          ["IC", fmt(row.ic_mean)],
          ["ICIR", fmt(row.icir)],
          ["Rank ICIR", fmt(row.rank_icir)],
        ].map(([k, v]) => (
          <div key={k}>
            <small>
              {k}
              {k === "Rank IC" && <Hint text={explanations.rank} />}
            </small>
            <strong>{v}</strong>
          </div>
        ))}
      </div>
      <p className="pill">
        {row.rank_ic_mean == null
          ? "有效样本不足"
          : Math.abs(row.rank_ic_mean) < 0.05
            ? "排名区分较弱"
            : row.rank_ic_mean > 0
              ? "本窗口呈正向排名关系"
              : "本窗口呈反向排名关系"}
      </p>
      <h4>逐日 IC</h4>
      <ResponsiveContainer width="100%" height={210}>
        <BarChart data={row.daily}>
          <CartesianGrid vertical={false} strokeDasharray="3 5" />
          <XAxis
            dataKey="date"
            minTickGap={46}
            tickFormatter={(v) => v.slice(5)}
          />
          <YAxis domain={[-1, 1]} width={42} />
          <ChartTooltip />
          <Bar dataKey="ic" fill="#368578" isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer>
    </>
  );
}
