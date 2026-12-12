import { MetricHelp } from "./MetricHelp";
import type { Item } from "./api";
import "./backtest-summary.css";

const numberFormat = new Intl.NumberFormat("zh-CN", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

type Metric = number | null | undefined;
const percent = (ratio: Metric) => ratio == null ? null : ratio * 100;

function valueLabel(value: Metric, unit = "", signed = false) {
  if (value == null || !Number.isFinite(value)) return <span className="bt-missing">—</span>;
  const rounded = Number(value.toFixed(2)) || 0;
  const color = signed && rounded ? (rounded > 0 ? "gain" : "loss") : undefined;
  return (
    <span className={color}>
      {signed && rounded > 0 && "+"}{numberFormat.format(rounded)}
      {unit === "%" ? "%" : unit && <small> {unit}</small>}
    </span>
  );
}

export function BacktestSummary({ result }: { result: Item }) {
  const p = result.performance;
  return (
    <div className="bt-summary">
      <div className="bt-upper">
        <div>
          <h2>回测结果</h2>
          <span>{result.factorName} · {result.sessions} 个交易日</span>
        </div>
        <div>
          <span>累计盈亏 <b>{valueLabel(result.profit, "元", true)}</b></span>
          <span>成交 <b>{result.trades?.length ?? "—"}</b> 笔</span>
        </div>
      </div>
      <dl className="bt-stats">
        <div>
          <dt>累计收益率</dt>
          <dd>{valueLabel(percent(p?.total_return), "%", true)}</dd>
        </div>
        <div>
          <dt>年化收益率</dt>
          <dd>{valueLabel(percent(p?.annual_return), "%", true)}</dd>
        </div>
        <div>
          <dt>超额收益 · 沪深 300</dt>
          <dd>{valueLabel(percent(result.excess_return), "个百分点", true)}</dd>
        </div>
        <div>
          <dt>年化 Alpha · 沪深 300</dt><dd>{valueLabel(percent(result.alpha), "%", true)}</dd>
        </div><div>
          <dt>最大回撤<MetricHelp name="最大回撤" /></dt>
          <dd>{valueLabel(result.drawdown, "%")}</dd>
        </div>
        <div>
          <dt>夏普比率<MetricHelp name="夏普比率" description="按 252 个交易日年化，无风险利率按 0 计算。" /></dt>
          <dd>{valueLabel(p?.sharpe)}</dd>
        </div>
        <div>
          <dt>日胜率</dt>
          <dd>{valueLabel(percent(p?.win_rate), "%")}</dd>
        </div>
      </dl>
      {result.warnings?.map((message: string) => <p key={message} role="status">{message}</p>)}
    </div>
  );
}
