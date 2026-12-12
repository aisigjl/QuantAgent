import { useEffect, useState } from "react";
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  ResponsiveContainer,
  CartesianGrid,
} from "recharts";
import { HoverTip } from "./HoverTip";
import { MetricHelp } from "./MetricHelp";
import { ChartTooltip } from "./ChartTooltip";
import { api, type Item } from "./api";
const pct = (v: number) => (v * 100).toFixed(2) + "%";
const shades = ["#76d6b5", "#e3b46c", "#93aef4"];
const metrics = [
  ["net_return", "净收益", "含模拟交易成本的区间收益"],
  ["max_drawdown", "最大回撤", "净值从历史高点下跌的最大幅度"],
  [
    "sharpe_ratio",
    "夏普比率",
    "日收益均值除以日波动率，再按252日年化，无风险利率取零",
  ],
  ["alpha", "超额收益 Alpha", "区间策略净收益减去同区间基准收益"],
  ["calmar_ratio", "卡玛比率", "年化收益与最大回撤之比"],
];
function metric(k: string, v: number | null) {
  return v == null ? "—" : k.endsWith("ratio") ? v.toFixed(2) : pct(v);
}
function Curves({
  items,
  benchmark = false,
}: {
  items: Item[];
  benchmark?: boolean;
}) {
  const dates: Record<string, Item> = {};
  items.forEach((r, i) =>
    r.series.forEach((s: Item) => {
      const row = dates[s.date] || { date: s.date };
      row["v" + i] = s.nav;
      if (i === 0) row.benchmark = s.benchmark;
      dates[s.date] = row;
    }),
  );
  return (
    <div style={{ height: 210, minWidth: 0 }}>
      <ResponsiveContainer>
        <LineChart
          data={Object.values(dates).sort((a, b) =>
            a.date.localeCompare(b.date),
          )}
        >
          <CartesianGrid stroke="#304344" strokeDasharray="3 5" />
          <XAxis
            dataKey="date"
            tickFormatter={(v) => v.slice(5)}
            minTickGap={24}
          />
          <YAxis
            domain={["auto", "auto"]}
            width={52}
            tickFormatter={(v) => v.toFixed(3)}
          />
          <ChartTooltip />
          {items.map((r, i) => (
            <Line
              key={r.id}
              name={r.parameters.window + "日 · " + r.id.slice(0, 5)}
              dataKey={"v" + i}
              dot={false}
              strokeWidth={2}
              stroke={shades[i]}
              isAnimationActive={false}
            />
          ))}
          {benchmark && (
            <Line
              name={items[0].benchmark_basis}
              dataKey="benchmark"
              dot={false}
              stroke="#92a4be"
              strokeDasharray="4 4"
              isAnimationActive={false}
            />
          )}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
export function Robustness({ run }: { run: string }) {
  const [report, R] = useState<Item>(),
    [perf, P] = useState<Item>(),
    [busy, B] = useState(false),
    [error, E] = useState(""),
    [bench, S] = useState(true);
  useEffect(() => {
    let active = true;
    api("/finance/runs/" + run + "/performance")
      .then((r) => {
        if (active) P(r);
      })
      .catch((e) => {
        if (active) E(e.message);
      });
    return () => {
      active = false;
    };
  }, [run]);
  return (
    <section className="panel m4-review">
      {perf && (
        <>
          <h3>策略与基准净值</h3>
          <label className="check-option">
            <input
              type="checkbox"
              checked={bench}
              onChange={(e) => S(e.target.checked)}
            />
            {perf.benchmark_basis}
          </label>
          <Curves items={[perf]} benchmark={bench} />
          <div className="toolbar">
            {metrics.slice(2).map(([k, l, h]) => (
              <span key={k}>
                {l} <MetricHelp name={l} description={h} />　{metric(k, perf.metrics[k])}
              </span>
            ))}
          </div>
        </>
      )}
      <details>
        <summary>稳健性与防过拟合检验</summary>
        <button
          disabled={busy}
          onClick={async () => {
            B(true);
            E("");
            try {
              R(await api("/finance/runs/" + run + "/robustness", {}));
            } catch (e) {
              E((e as Error).message);
            } finally {
              B(false);
            }
          }}
        >
          {busy ? "正在计算20组参数…" : "运行稳健性体检"}
        </button>
        {report && (
          <article id="robust-result">
            <h2>参数敏感性与历史分段诊断</h2>
            <p>
              <b className="pill">{report.robustness_level}</b>　
              {report.explanation}
            </p>
            <div className="m4-pair">
              <div>
                <h3>参数热力图 · 净收益</h3>
                <table className="heat">
                  <thead>
                    <tr>
                      {["窗口 / 调仓", "3日", "5日", "10日", "15日"].map(
                        (s) => (
                          <th key={s}>{s}</th>
                        ),
                      )}
                    </tr>
                  </thead>
                  <tbody>
                    {[5, 10, 15, 20, 30].map((n) => (
                      <tr key={n}>
                        <th>{n}日</th>
                        {report.grid
                          .filter((c: Item) => c.window === n)
                          .map((c: Item) => (
                            <HoverTip as="td"
                              key={c.rebalance}
                              tip={
                                "收益 " +
                                pct(c.net_return) +
                                " · 回撤 " +
                                pct(c.max_drawdown) +
                                " · 夏普 " +
                                metric("sharpe_ratio", c.sharpe_ratio)
                              }
                              style={{
                                backgroundColor:
                                  c.net_return >= 0
                                    ? "rgba(35,145,100," +
                                      (0.25 +
                                        Math.min(
                                          0.65,
                                          Math.abs(c.net_return) * 12,
                                        )) +
                                      ")"
                                    : "rgba(190,77,73," +
                                      (0.25 +
                                        Math.min(
                                          0.65,
                                          Math.abs(c.net_return) * 12,
                                        )) +
                                      ")",
                                outline: c.is_current
                                  ? "2px solid white"
                                  : undefined,
                              }}
                            >
                              {pct(c.net_return)}
                            </HoverTip>
                          ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
                <small>白框表示当前参数</small>
              </div>
              <div>
                <h3>固定参数 · 前60% / 后40%</h3>
                {[report.in_sample, report.out_sample].map((f, i) => (
                  <article className="impact" key={i}>
                    <b>
                      {i ? "历史后段" : "历史前段"} · {f.days} 日
                    </b>
                    <small>{f.period.join(" 至 ")}</small>
                    <p>
                      年化 {pct(f.annual_return)}　日胜率 {pct(f.win_rate)}
                    </p>
                    <progress max={1} value={f.win_rate} />
                  </article>
                ))}
                <small>
                  胜率衰减 {(report.win_rate_decay * 100).toFixed(2)} 个百分点
                </small>
              </div>
            </div>
          </article>
        )}
      </details>
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
export function RunDiff({
  items,
  differences,
}: {
  items: Item[];
  differences: string[];
}) {
  const labels: Record<string, string> = {
    window: "因子窗口",
    rebalance: "调仓间隔",
    mode: "策略",
    factor: "因子",
    count: "选股数",
    news_filter: "新闻过滤",strategy_template:"策略模板",execution_constraints:"撮合约束",max_weight:"单票上限",drawdown_threshold:"回撤阈值",defensive_exposure:"防御仓位",
  };
  return (
    <section id="run-diff" className="panel">
      <h2>研究任务并排对比</h2>
      <div className="toolbar">
        {items.map((r, i) => (
          <span key={r.id} style={{ color: shades[i] }}>
            {r.title} · {r.id.slice(0, 6)}
          </span>
        ))}
      </div>
      <p className="notice">
        {differences
          .map(
            (k) =>
              labels[k] +
              "　" +
              items.map((r) => typeof r.parameters[k]==="object"?JSON.stringify(r.parameters[k]):String(r.parameters[k])).join(" / "),
          )
          .join("　") || "主要参数一致"}
      </p>
      <h3>归一化净值</h3>
      <Curves items={items} />
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th>核心指标</th>
              {items.map((r) => (
                <th key={r.id}>
                  {r.parameters.window} 日窗口 · {r.id.slice(0, 6)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {items.some(r=>r.metrics.total_transaction_cost!=null)&&[["gross_annual_return","成本加回年化估计"],["net_annual_return","净年化收益"],["cost_ratio","成本占比"],["total_transaction_cost","交易成本（元）"],["blocked_orders_summary","涨停 / 跌停 / 停牌拦截"]].map(([k,n])=><tr key={k}><th>{n}</th>{items.map(r=><td key={r.id}>{r.metrics[k]==null?"—":k==="blocked_orders_summary"?["blocked_limit_up","blocked_limit_down","blocked_suspended"].map(b=>r.metrics[k][b]).join(" / "):k==="total_transaction_cost"?r.metrics[k].toFixed(2):pct(r.metrics[k])}</td>)}</tr>)}
            {metrics.map(([k, l, h]) => {
              const vals = items
                .map((r) => r.metrics[k])
                .filter((v) => v != null);
              const best =
                k === "max_drawdown" ? Math.min(...vals) : Math.max(...vals);
              return (
                <tr key={k}>
                  <HoverTip as="th" tip={h}>{l}</HoverTip>
                  {items.map((r) => (
                    <td
                      key={r.id}
                      style={{
                        color: r.metrics[k] === best ? "#92e1b5" : undefined,
                      }}
                    >
                      {metric(k, r.metrics[k])}
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <small>
        {items
          .map((r) => r.benchmark_basis)
          .filter((v, i, a) => a.indexOf(v) === i)
          .join(" / ")}
      </small>
    </section>
  );
}
