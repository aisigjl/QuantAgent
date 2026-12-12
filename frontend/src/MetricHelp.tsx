import { HoverTip } from "./HoverTip";
import { Info } from "lucide-react";

const help: Record<string, string> = {
  "Rank IC": "比较因子排名与随后 5 个交易日的收益排名。正值表示高分股通常排得更靠前，接近 0 表示排序关系弱。",
  ICIR: "各期因子相关系数的平均值除以标准差，用来衡量相关性是否稳定。这里未年化，波动为零时无法计算。",
  "Rank ICIR": "各期排名相关系数的平均值除以标准差。绝对值越大，排名关系通常越稳定。这里未年化。",
  最大回撤: "从账户净值的某个高点到后续低点，跌幅最大的一次。例如从 10 万降到 9 万，回撤为 10%。",
  RSI: "相对强弱指数，比较近期上涨和下跌的幅度。高值代表近期上涨较强，不能单独判断反转。",
  MACD: "用快慢均线的差和它的平滑值观察趋势变化。柱线反映两者的距离。",
  ADX: "衡量趋势强弱。数值高表示趋势较强，上涨还是下跌还要看方向指标。",
  ATR: "平均真实波幅，包含跳空影响，用来估计一段时期的典型价格波动范围。",
  MFI: "资金流量指数，结合价格与成交量观察买卖压力，不能代表实际资金流入金额。",
  OBV: "能量潮。上涨日累加成交量，下跌日扣减成交量，用来观察量价方向是否一致。",
  MA: "移动平均线，表示过去若干个交易日的平均收盘价。周期越长，变化通常越慢。",
  BOLLINGER: "布林带。用移动平均线和波动范围观察价格相对位置，带宽扩大通常表示波动加大。",
};

export function MetricHelp({name, description = help[name], icon}: {name: string; description?: string; icon?: "info"}) {
  if (!description) return null;
  return <HoverTip as="button" type="button" className="metric-help" aria-label={name + "说明"} tip={description}>
    {icon === "info" ? <Info aria-hidden="true" /> : "?"}
  </HoverTip>;
}
