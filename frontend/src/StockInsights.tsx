import { useState, type ReactNode } from "react";
import { ChevronDown } from "lucide-react";
import { api, type Item } from "./api";
import { MetricHelp } from "./MetricHelp";
import "./stock-insights.css";

const decimal = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 3 });
const price = new Intl.NumberFormat("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 3 });
const quote = (value: number) => Number.isFinite(value) ? price.format(value) : "—";
function number(value: number, unit = "") {
  return Number.isFinite(value) ? decimal.format(value) + unit : "—";
}
function change(value: number) {
  if (!Number.isFinite(value)) return "—";
  return <span className={value > 0 ? "gain" : value < 0 ? "loss" : ""}>
    {value > 0 ? "+" : ""}{number(value, "%")}
  </span>;
}
function Stat({ label, children, note }: { label: string; children: ReactNode; note?: string }) {
  return <div><dt>{label}</dt><dd>{children}{note && <small>{note}</small>}</dd></div>;
}

const criteria: Record<string, string> = {
  factor_ic_stability: "因子稳定性", oos_robustness: "收益持续性",
  signal_alignment: "信号一致性", data_completeness: "数据完整度",
};
function reason(row: Item) {
  const raw = String(row.reason ?? "");
  // Existing fact packs store the three signal values in a single text field.
  if (row.key === "signal_alignment") {
    const values = raw.match(/\[([^\]]+)\]/)?.[1].split(",");
    if (values?.length !== 3) return "信号明细暂缺";
    return ["技术", "财报", "事件"].map((name, index) => {
      const v = Number(values[index].trim());
      return name + (Number.isFinite(v) ? v > 0 ? "偏多" : v < 0 ? "偏空" : "中性" : "缺失");
    }).join(" · ");
  }
  if (row.key === "oos_robustness" && raw === "缺少正收益参照区间") return "缺少正收益区间，无法比较";
  return raw.replaceAll("PIT 财报", "财报").replace(/近窗有效 IC (\d+) 个，均值 /, "$1 期 IC 均值 ").replace("IC-IR", "稳定性比率") || "—";
}

export function HistoryEvidence({ pack }: { pack: Item }) {
  const a = pack.analogues || {};
  const rows: Item[] = pack.breakdown ?? [];
  const total = rows.reduce((sum, row) => sum + row.score, 0);
  return <div className="stock-insights history-evidence">
    <div className="insight-title">
      <h3>历史相似情境</h3>
      <small>{[a.relaxed && "已放宽匹配条件", a.sample_count > 0 && a.sample_count < 3 && "样本偏少"].filter(Boolean).join(" · ")}</small>
    </div>
    {a.sample_count > 0 ? <dl className="insight-stats">
      <Stat label="相似样本">{a.sample_count} 次</Stat>
      <Stat label="后 10 日上涨占比">{number(a.win_rate_10d, "%")}</Stat>
      <Stat label="平均收益">{change(a.avg_return_10d)}</Stat>
      <Stat label="最大回撤">{change(a.max_drawdown_10d)}</Stat>
    </dl> : <p className="insight-empty">暂无可比较的历史样本</p>}
    <details className="evidence-details">
      <summary>
        <span>证据评分</span>
        <strong>{number(pack.confidence)} <small>/ 100</small></strong>
        <span className="evidence-action">评分明细 <ChevronDown size={16} aria-hidden="true" /></span>
      </summary>
      {rows.length ? <div className="score-grid">
        <div className="score-row score-header" aria-hidden="true">
          <span>评分项</span><span>原始分</span><span>权重</span><span>计入总分</span><span>计算依据</span>
        </div>
        {rows.map(row => <div key={row.key} className="score-row">
          <b>{criteria[row.key] ?? row.label}</b>
          <span aria-label="原始分">{number(row.value)}</span>
          <span aria-label="权重">{number(row.max, "%")}</span>
          <strong aria-label="计入总分">{number(row.score)}</strong>
          <span>{reason(row)}</span>
        </div>)}
        {Number.isFinite(total) && total !== pack.confidence &&
          <div className="score-total">加权合计 {number(total)} 分，取整后 {pack.confidence} 分</div>}
      </div> : <p className="insight-empty">暂无评分明细</p>}
    </details>
  </div>;
}

const captions: Record<string, string> = {
  neutral: "中性", overbought: "超买", oversold: "超卖", strong_bullish: "偏强", strong_bearish: "偏弱",
  golden_cross: "金叉", death_cross: "死叉", none: "无交叉", insufficient_data: "样本不足",
  strong: "强", weak: "弱", developing: "形成中", bearish: "偏空", bullish: "偏多",
  above_upper: "突破上轨", below_lower: "跌破下轨", near_upper: "接近上轨", near_lower: "接近下轨", middle: "中轨附近",
  accumulation: "高于均线", distribution: "低于均线", positive: "正动量", negative: "负动量",
  high_volatility: "高波动", low_volatility: "低波动", normal_volatility: "正常",
  high: "偏高", low: "偏低", normal: "正常", no_volume: "缺少成交量",
};
const tag = (key: string) => captions[key] || "—";
type Measure = [string, number, string?];
type Indicator = [string, string, Measure[], string?];

function indicatorGroups(data: Item, bars: number): Record<string, Indicator[]> {
  const { ma = {}, ema = {}, macd = {}, adx = {}, rsi = {}, stochastic: kdj = {}, cci = {},
    williams_r: wr = {}, roc = {}, volume_ma: volume = {}, obv = {}, mfi = {},
    bollinger: band = {}, atr = {}, volatility: vol = {} } = data;
  const averages: Measure[] = [5, 10, 20, 50, 200].map(days => [
    days + " 日", days > bars ? NaN : ma["ma_" + days],
  ]);
  const short = bars >= 20 && ma.ma_5 && ma.ma_20
    ? ma.ma_5 > ma.ma_20 ? "短线偏多" : ma.ma_5 < ma.ma_20 ? "短线偏空" : "均线持平"
    : "样本不足";
  return {
    趋势: [
      ["ma", "移动平均线 MA", averages, short],
      ["ema", "指数均线 EMA", [["12 日", ema.ema_12], ["26 日", ema.ema_26]]],
      ["macd", "MACD", [["DIF", macd.macd_dif], ["DEA", macd.macd_dea], ["柱值", macd.macd_bar]], tag(macd.cross_signal)],
      ["adx", "趋势强度 ADX", [["ADX", adx.adx], ["+DI", adx.plus_di], ["−DI", adx.minus_di]],
        tag(adx.direction) + " · 趋势" + tag(adx.strength)],
    ],
    动量: [
      ["rsi", "相对强弱 RSI", [["RSI", rsi.rsi], ["超买线", rsi.threshold_overbought], ["超卖线", rsi.threshold_oversold]], tag(rsi.zone)],
      ["stochastic", "随机指标 KDJ", [["K", kdj.k], ["D", kdj.d], ["J", kdj.j]], tag(kdj.zone)],
      ["cci", "顺势指标 CCI", [["CCI", cci.cci]], tag(cci.zone)],
      ["williams_r", "威廉指标 WR", [["WR", wr.williams_r]], tag(wr.zone)],
      ["roc", "变动率 ROC", [["ROC", roc.roc, "%"]], tag(roc.momentum)],
    ],
    量能: [
      ["volume_ma", "成交量", [["当日", volume.current_volume], ["20 日均量", volume.volume_ma], ["相对均量", volume.vol_ratio, " 倍"]], volume.description],
      ["obv", "能量潮 OBV", [["OBV", obv.obv], ["20 日均值", obv.obv_ma20]], tag(obv.trend)],
      ["mfi", "资金流量 MFI", [["MFI", mfi.mfi]], tag(mfi.zone)],
    ],
    波动: [
      ["bollinger", "布林带 BOLL", [["上轨", band.bb_upper], ["中轨", band.bb_mid], ["下轨", band.bb_lower], ["带宽", band.bb_width], ["带内位置", band.position_pct, "%"]], tag(band.position)],
      ["atr", "真实波幅 ATR", [["ATR", atr.atr], ["占股价", atr.atr_pct, "%"]], tag(atr.regime)],
      ["volatility", "历史波动率", [["年化", vol.historical_volatility_pct, "%"]], tag(vol.regime)],
    ],
  };
}

export function TechnicalView({ matrix, bars, currency }: { matrix: Item; bars: number; currency: string }) {
  const [active, setActive] = useState("趋势");
  const data = matrix.indicators?.indicators || {};
  const groups = indicatorGroups(data, bars);
  const { trend_analysis: trend = {}, support_resistance: sr = {}, pattern_analysis: pattern = {} } = matrix.price_action || {};
  const distance = (value: number) => Number.isFinite(value) ? "距收盘价 " + number(value, "%") : undefined;
  const direction = bars < 50 ? "样本不足" : trend.description?.split(/[（，]/)[0] || "—";
  const patterns = pattern.recent_patterns?.map((s: string) => s.replace(/第(\d+)根: /, (_, index) => {
    const ago = Math.min(bars, 5) - Number(index);
    return ago === 0 ? "最新交易日 · " : ago === 1 ? "上一交易日 · " : ago + " 个交易日前 · ";
  })).join("、");
  return <div className="stock-insights">
    {matrix.price_action?.success ? <>
      <div className="insight-title">
        <b>收盘价 {quote(sr.current_price)} {currency}</b>
        <small>{patterns}</small>
      </div>
      <dl className="insight-stats">
        <Stat label="价格趋势">{direction}</Stat>
        <Stat label="5 日动量">{change(trend.momentum_5d_pct)}</Stat>
        <Stat label="最近支撑" note={distance(sr.dist_to_support_pct)}>{quote(sr.nearest_support)}</Stat>
        <Stat label="最近阻力" note={distance(sr.dist_to_resistance_pct)}>{quote(sr.nearest_resistance)}</Stat>
      </dl>
    </> : <p className="insight-empty">暂无价格走势数据</p>}
    {matrix.indicators?.success ? <>
      <div className="tab-strip indicator-tabs" role="group" aria-label="指标分类">
        {Object.keys(groups).map(group => <button type="button" key={group} onClick={() => setActive(group)}
          aria-pressed={group === active}>{group}</button>)}
      </div>
      {groups[active].map(([key, title, fields, state]) => {
        const metric = data[key];
        const missing = !metric || metric.error || (state === "样本不足" && key !== "ma");
        return <div className="indicator-row" key={key}>
          <div className="indicator-label">
            <b>{title}</b><MetricHelp name={key.toUpperCase()} />
            {metric?.period && <small>{metric.period} 日</small>}
          </div>
          <div className="indicator-fields">
            {missing ? state === "样本不足" ? state : "暂无数据" :
              fields.map(([label, value, unit]) => <span key={label}>{label} <b>{
                key === "ma" && Number.isNaN(value) ? "样本不足" : number(value, unit)
              }</b></span>)}
          </div>
          {!missing && state && <span className="indicator-note">{state}</span>}
        </div>;
      })}
    </> : <p className="insight-empty">暂无技术指标数据</p>}
  </div>;
}

export function TechnicalPanel({ symbol, pack }: { symbol: string; pack: Item }) {
  const [matrix, setMatrix] = useState<Item>();
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  async function load() {
    setLoading(true);
    setFailed(false);
    try { setMatrix(await api("/stock/" + symbol + "/technical-matrix")); }
    catch { setFailed(true); }
    finally { setLoading(false); }
  }
  return <details className="technical-panel" onToggle={event => {
    if (event.currentTarget.open && !matrix && !loading) void load();
  }}>
    <summary>技术指标与价格走势 <ChevronDown size={17} aria-hidden="true" /></summary>
    {loading && <p role="status">正在计算技术指标…</p>}
    {failed && <p role="alert">暂时无法读取技术指标。 <button onClick={load}>重试</button></p>}
    {matrix && <TechnicalView matrix={matrix} bars={pack.candles?.length ?? 0} currency={pack.currency_label || "元"} />}
  </details>;
}
