import type { ReactNode } from "react";
import type { Item } from "./api";
import { MetricHelp } from "./MetricHelp";
import { SentimentMeter } from "./SentimentBadge";
import "./stock-header.css";

const markets: Record<string, string> = { CN_A: "A股", CN_ETF: "ETF", HK: "港股", US: "美股" };
const price = new Intl.NumberFormat("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 3 });
const movement = (n: number) => n > 0 ? "gain" : n < 0 ? "loss" : undefined;

function Percent({ value }: { value?: number | null }) {
  if (value == null || !Number.isFinite(value)) return <b>—</b>;
  return <b className={movement(value)}>{value > 0 ? "+" : ""}{value.toFixed(2)}%</b>;
}

// Keep the source's trading date and local clock, including date-only closes.
function marketTime(stamp?: string, withTime = true) {
  if (!stamp) return "";
  const parts = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}:\d{2}))?/.exec(stamp);
  if (!parts) return stamp;
  const [, year, month, day, time] = parts;
  const prefix = Number(year) === new Date().getFullYear() ? "" : year + " 年 ";
  return `${prefix}${Number(month)} 月 ${Number(day)} 日${withTime && time ? " " + time : ""}`;
}

function IndustryReferences({ anchors }: { anchors: Item[] }) {
  if (anchors.length > 1) return (
    <div className="reference-comparison">
      <div className="comparison-labels">
        <span>行业参考</span><span>5 日涨跌幅</span><span>20 日涨跌幅</span>
      </div>
      {anchors.map(anchor => (
        <div className="comparison-item" key={anchor.symbol}>
          <span>{anchor.name || anchor.symbol}</span>
          <Percent value={anchor.return_5d} />
          <Percent value={anchor.return_20d} />
        </div>
      ))}
    </div>
  );

  const [anchor] = anchors;
  return <div className="stock-stat stock-reference">
    <div className="stat-name">行业参考{anchor && ` · ${anchor.name || anchor.symbol}`}</div>
    <div className="stat-value">
      {anchor ? <>
        <span className="reference-return"><span className="stat-note">5 日</span><Percent value={anchor.return_5d} /></span>
        <span className="reference-return"><span className="stat-note">20 日</span><Percent value={anchor.return_20d} /></span>
      </> : <span className="stat-note">暂无数据</span>}
    </div>
  </div>;
}

export function StockHeader({ pack, symbol, children }: { pack: Item; symbol: string; children: ReactNode }) {
  const { quote, technical, social_heat: heat, anchors = [], market } = pack;
  const currency = pack.currency_label || "元";
  const industry = pack.industry === "港美股研究" ? "" : pack.industry;
  const rules = market === "CN_A" && pack.settlement === "T+1" && pack.lot_size
    ? `${pack.lot_size} 股起买，当天买入的股票最早下个交易日可卖出（T+1）。涨跌幅限制按所属板块执行。`
    : pack.rules_label;
  const hasPrice = Number.isFinite(quote.price) && quote.data_status !== "unavailable";
  const historical = quote.data_status === "stale" || quote.data_status === "historical" || quote.source?.endsWith("收盘");
  const rank = Number(heat?.rank);
  const showRank = !pack.research_only || rank > 0;
  const showReference = !pack.research_only || anchors.length > 0;
  const hasRange = Number.isFinite(technical.low_20d) && Number.isFinite(technical.high_20d);

  return <div className="stock-header">
    <div className="stock-identity">
      <div className="stock-name">
        <h2>{pack.name}</h2>
        <span className="stock-symbol">{symbol}</span>
        <div className="stock-meta">
          <span className="stock-market">{[markets[market], industry].filter(Boolean).join(" · ")}</span>
          {rules && <span>交易规则<MetricHelp name="交易规则" description={rules} /></span>}
        </div>
      </div>
      <div className="stock-price">
        {hasPrice ? <>
          <div className={movement(quote.change_pct)}>
            <strong>{price.format(quote.price)}</strong> {currency}
            <Percent value={quote.change_pct} />
          </div>
          <span className="stock-time">
            {historical && <b>历史行情</b>}
            {[quote.source, marketTime(quote.as_of)].filter(Boolean).join(" · ")}
          </span>
        </> : <span className="stock-time"><b>暂无行情</b></span>}
      </div>
    </div>
    <div className="stock-actions">{children}</div>
    <div className="stock-stats">
      <div className="stock-stat">
        <div className="stat-name">近 20 个交易日股价区间</div>
        <div className="stat-value">
          {hasRange ? <strong>
            {price.format(technical.low_20d)}<span className="range-separator">–</span>{price.format(technical.high_20d)} {currency}
          </strong> : <span className="stat-note">暂无数据</span>}
        </div>
      </div>
      <SentimentMeter value={pack.sentiment} />
      {showRank && <div className="stock-stat">
        <div className="stat-name">东方财富人气榜</div>
        <div className="stat-value">
          {rank > 0 ? <>
            <strong>第 {rank} 名</strong>
            <span className="stat-note">
              {pack.social_heat_status === "stale" && "历史排名 "}{marketTime(heat.as_of, false)}
            </span>
          </> : <span className="stat-note">暂无数据</span>}
        </div>
      </div>}
      {showReference && <IndustryReferences anchors={anchors} />}
    </div>
  </div>;
}
