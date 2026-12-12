"""
综合分析 Skill
-------------
对历史K线数据进行价格形态分析，并结合技术指标生成交易信号。
包含：
- 支撑位 / 阻力位识别（基于近期高点和低点）
- 简单趋势判断（基于均线排列）
- 综合交易信号生成（Buy / Sell / Hold + 置信度）
"""
from typing import Any

import pandas as pd
import numpy as np
from pydantic import BaseModel, Field


# ============================================================
# Pydantic 模型
# ============================================================

class PriceActionInput(BaseModel):
    """analyze_price_action 的输入参数"""
    ticker: str = Field(..., description="股票代码")
    data_json: list = Field(..., description="由 fetch_historical_data 返回的 data 列表")
    lookback_bars: int = Field(
        default=20,
        ge=5,
        le=200,
        description="回溯 K 线根数，用于寻找最近的支撑/阻力位",
    )


class TradingSignalOutput(BaseModel):
    """交易信号输出模型"""
    ticker: str
    signal: str         # "BUY" / "SELL" / "HOLD"
    confidence: float   # 0.0 ~ 1.0
    reasons: list[str]  # 支持该决策的理由
    warnings: list[str] # 风险提示


# ============================================================
# 内部辅助函数
# ============================================================

def _find_support_resistance(df: pd.DataFrame, lookback: int = 20) -> dict:
    """
    基于近期价格极值点寻找支撑位和阻力位。

    策略：
    - 阻力位 = 近期（lookback 内）的最高点
    - 支撑位 = 近期低点形成的"谷底"
    - 使用局部最小/最大值来找到多级支撑/阻力
    """
    recent = df.tail(lookback).copy()
    highs = recent["high"].values
    lows = recent["low"].values
    closes = recent["close"].values

    # 阻力位：取近期最高点
    resistance_levels = sorted(set(round(h, 2) for h in highs), reverse=True)[:3]

    # 支撑位：取近期最低点
    support_levels = sorted(set(round(l, 2) for l in lows))[:3]

    # 当前价格（最后一根 K 线的收盘价）
    current_price = float(closes[-1])

    # 找到距离当前价格最近的支撑和阻力
    nearest_resistance = None
    nearest_support = None
    for r in resistance_levels:
        if r > current_price:
            nearest_resistance = r
            break
    for s in support_levels:
        if s < current_price:
            nearest_support = s

    # 计算到支撑/阻力的距离百分比
    dist_to_resistance = (
        round((nearest_resistance - current_price) / current_price * 100, 2)
        if nearest_resistance else None
    )
    dist_to_support = (
        round((current_price - nearest_support) / current_price * 100, 2)
        if nearest_support else None
    )

    return {
        "current_price": current_price,
        "support_levels": support_levels,
        "resistance_levels": resistance_levels,
        "nearest_support": nearest_support,
        "nearest_resistance": nearest_resistance,
        "dist_to_support_pct": dist_to_support,
        "dist_to_resistance_pct": dist_to_resistance,
    }


def _analyze_trend(df: pd.DataFrame) -> dict:
    """
    基于均线排列和 MACD 判断当前趋势方向。
    需要数据量 >= 50 根 K 线才能有效判断。
    """
    close = df["close"]

    if len(df) < 50:
        return {"trend": "insufficient_data", "strength": 0, "description": "数据不足，无法判断趋势"}

    ma20 = close.rolling(20).mean()
    ma50 = close.rolling(50).mean()
    current_ma20 = float(ma20.dropna().iloc[-1]) if not ma20.dropna().empty else 0
    current_ma50 = float(ma50.dropna().iloc[-1]) if not ma50.dropna().empty else 0
    current_price = float(close.iloc[-1])

    # 价格涨幅（最近 5 天）
    if len(close) >= 5:
        momentum_5d = round((float(close.iloc[-1]) - float(close.iloc[-5])) / float(close.iloc[-5]) * 100, 2)
    else:
        momentum_5d = 0

    # 判断趋势
    if current_ma20 > current_ma50 and current_price > current_ma20:
        trend = "uptrend"
        strength = "strong" if momentum_5d > 3 else "moderate"
        desc = f"上升趋势（价格>MA20>MA50），5日动量 {momentum_5d}%"
    elif current_ma20 < current_ma50 and current_price < current_ma20:
        trend = "downtrend"
        strength = "strong" if momentum_5d < -3 else "moderate"
        desc = f"下降趋势（价格<MA20<MA50），5日动量 {momentum_5d}%"
    elif current_ma20 > current_ma50:
        trend = "uptrend"
        strength = "weak"
        desc = f"偏多震荡（MA20>MA50 但价格在 MA20 下方），5日动量 {momentum_5d}%"
    elif current_ma20 < current_ma50:
        trend = "downtrend"
        strength = "weak"
        desc = f"偏空震荡（MA20<MA50 但价格在 MA20 上方），5日动量 {momentum_5d}%"
    else:
        trend = "sideways"
        strength = "neutral"
        desc = "横盘整理"

    return {
        "trend": trend,
        "strength": strength,
        "ma20": round(current_ma20, 2),
        "ma50": round(current_ma50, 2),
        "current_price": current_price,
        "momentum_5d_pct": momentum_5d,
        "description": desc,
    }


def _recent_price_pattern(df: pd.DataFrame) -> dict:
    """
    简单的近期价格形态识别。
    识别连续阳线、连续阴线、十字星、大阳线/大阴线等。
    """
    tail = df.tail(5)
    closes = tail["close"].values
    opens = tail["open"].values

    patterns = []
    for i in range(len(tail)):
        body = closes[i] - opens[i]
        body_pct = abs(body) / opens[i] * 100 if opens[i] > 0 else 0
        if body_pct < 0.1:
            patterns.append(f"第{i+1}根: 十字星")
        elif body > 0 and body_pct > 3:
            patterns.append(f"第{i+1}根: 大阳线(+{body_pct:.1f}%)")
        elif body < 0 and body_pct > 3:
            patterns.append(f"第{i+1}根: 大阴线(-{body_pct:.1f}%)")

    # 连续涨跌判断
    daily_returns = np.diff(closes)
    if len(daily_returns) >= 3:
        if np.all(daily_returns[-3:] > 0):
            patterns.append("三连阳")
        elif np.all(daily_returns[-3:] < 0):
            patterns.append("三连阴")

    return {
        "recent_patterns": patterns if patterns else ["无明显特殊形态"],
        "last_5_days_change_pct": round((closes[-1] - closes[0]) / closes[0] * 100, 2) if len(closes) >= 5 else 0,
    }


# ============================================================
# Skill 函数
# ============================================================

def analyze_price_action(
    ticker: str,
    data_json: list = None,
    lookback_bars: int = 20,
    **kwargs,
) -> dict:
    """
    【Skill: 价格行为分析】

    对股票的历史价格行为进行分析，包括：
    1. 支撑位 / 阻力位识别（基于最近 N 根 K 线的高低点）
    2. 趋势方向判断（基于 MA20/MA50 排列 + 近期动量）
    3. 简单 K 线形态识别（十字星、大阳/阴线、连阳/连阴）

    Args:
        ticker:        股票代码
        data_json:     由 fetch_historical_data 返回的 data 列表
        lookback_bars: 回溯 K 线根数，默认 20

    Returns:
        dict: {
            "success": bool,
            "ticker": str,
            "support_resistance": dict,
            "trend_analysis": dict,
            "pattern_analysis": dict,
            "summary": str,
            "error": str | None
        }
    """
    # 兼容 LLM 传参变体: 'data' → 'data_json'
    if data_json is None and "data" in kwargs:
        data_json = kwargs["data"]

    try:
        if not data_json:
            return {
                "success": False,
                "ticker": ticker.upper(),
                "error": "输入数据为空",
            }

        df = pd.DataFrame(data_json)

        # 确保必要列存在
        required_cols = {"open", "high", "low", "close"}
        missing = required_cols - set(df.columns)
        if missing:
            return {
                "success": False,
                "ticker": ticker.upper(),
                "error": f"数据中缺少必要列: {missing}. 现有列: {list(df.columns)}",
            }

        # ---------- 支撑/阻力 ----------
        sr = _find_support_resistance(df, lookback_bars)

        # ---------- 趋势判断 ----------
        trend = _analyze_trend(df)

        # ---------- K 线形态 ----------
        pattern = _recent_price_pattern(df)

        # ---------- 生成摘要 ----------
        summary_parts = [
            f"当前价格: ${sr['current_price']:.2f}",
            f"趋势: {trend.get('description','N/A')}",
        ]
        if sr["nearest_support"]:
            summary_parts.append(
                f"最近支撑: ${sr['nearest_support']:.2f}(距离 {sr['dist_to_support_pct']}%)"
            )
        if sr["nearest_resistance"]:
            summary_parts.append(
                f"最近阻力: ${sr['nearest_resistance']:.2f}(距离 {sr['dist_to_resistance_pct']}%)"
            )
        if pattern["recent_patterns"]:
            summary_parts.append(f"形态: {', '.join(pattern['recent_patterns'])}")

        return {
            "success": True,
            "ticker": ticker.upper(),
            "support_resistance": sr,
            "trend_analysis": trend,
            "pattern_analysis": pattern,
            "summary": "；".join(summary_parts),
            "error": None,
        }

    except Exception as e:
        return {
            "success": False,
            "ticker": ticker.upper(),
            "error": f"价格分析异常: {type(e).__name__}: {e}",
        }


def generate_trading_signal(
    ticker: str,
    context_data: dict = None,
    **kwargs,
) -> dict:
    """
    【Skill: 生成交易信号】

    综合技术指标分析和价格行为分析的结果，生成最终的交易信号。
    兼容 LLM 拍平 context_data 直接传 indicators/price_action 作为独立关键字参数。

    信号生成逻辑（基于规则，也可由 LLM 覆写）：
    1. 趋势向上 + MACD 金叉 + RSI < 70 → BUY
    2. 趋势向下 + MACD 死叉 + RSI > 30 → SELL
    3. RSI > 80 → 倾向 SELL（超买）
    4. RSI < 20 → 倾向 BUY（超卖）
    5. 其他情况 → HOLD
    """
    reasons: list[str] = []
    warnings: list[str] = []
    buy_score = 0.0
    sell_score = 0.0

    # ---- 智能合并参数: 兼容两种调用方式 ----
    # 方式1: generate_trading_signal("AAPL", context_data={"indicators":..., "price_action":...})
    # 方式2: generate_trading_signal("AAPL", indicators={...}, price_action={...})
    if context_data is None:
        context_data = {}
    if not isinstance(context_data, dict):
        return {"success": False, "error": "请提供结构化的技术指标与价格行为数据。"}

    # 如果 LLM 拍平了 context_data，从 **kwargs 中提取
    if "indicators" in kwargs and "indicators" not in context_data:
        context_data["indicators"] = kwargs.pop("indicators")
    if "price_action" in kwargs and "price_action" not in context_data:
        context_data["price_action"] = kwargs.pop("price_action")
    try:
        # ---------- 提取数据 ----------
        indicators = context_data.get("indicators", {})
        price_action = context_data.get("price_action", {})

        # 兼容 calculate_technical_indicators / analyze_price_action 的完整返回结构
        if isinstance(indicators, dict) and "indicators" in indicators:
            indicators = indicators.get("indicators", {})
        if isinstance(price_action, dict) and "trend_analysis" not in price_action and "price_action" in price_action:
            price_action = price_action.get("price_action", {})

        # 技术指标
        if not isinstance(indicators, dict) or not isinstance(price_action, dict):
            return {"success": False, "error": "技术指标或价格行为格式错误，请重新计算。"}
        for key in ("rsi", "macd", "ma", "bollinger", "volume_ma", "adx", "atr",
                    "stochastic", "cci", "obv", "mfi", "williams_r", "roc", "volatility"):
            if key in indicators and not isinstance(indicators[key], dict):
                return {"success": False, "error": f"{key} 缺少指标明细，请使用工具计算的完整结果。"}
        for key in ("trend_analysis", "support_resistance"):
            if key in price_action and not isinstance(price_action[key], dict):
                return {"success": False, "error": f"{key} 缺少价格行为明细，请重新分析。"}
        rsi_data = indicators.get("rsi", {})
        macd_data = indicators.get("macd", {})
        ma_data = indicators.get("ma", {})
        bb_data = indicators.get("bollinger", {})
        vol_data = indicators.get("volume_ma", {})
        adx_data = indicators.get("adx", {})
        atr_data = indicators.get("atr", {})
        stoch_data = indicators.get("stochastic", {})
        cci_data = indicators.get("cci", {})
        obv_data = indicators.get("obv", {})
        mfi_data = indicators.get("mfi", {})
        wr_data = indicators.get("williams_r", {})
        roc_data = indicators.get("roc", {})
        hv_data = indicators.get("volatility", {})

        # 价格分析
        trend_data = price_action.get("trend_analysis", {})
        sr_data = price_action.get("support_resistance", {})

        # ---------- 趋势评分 ----------
        trend = trend_data.get("trend", "sideways")
        trend_strength = trend_data.get("strength", "neutral")
        if trend == "uptrend":
            if trend_strength == "strong":
                buy_score += 0.4
                reasons.append("强上升趋势 (价格 > MA20 > MA50)")
            else:
                buy_score += 0.2
                reasons.append("偏多趋势")
        elif trend == "downtrend":
            if trend_strength == "strong":
                sell_score += 0.4
                reasons.append("强下降趋势 (价格 < MA20 < MA50)")
            else:
                sell_score += 0.2
                reasons.append("偏空趋势")
        else:
            reasons.append("横盘/震荡趋势")

        # ---------- ADX 趋势强度确认 ----------
        adx_strength = adx_data.get("strength")
        adx_direction = adx_data.get("direction")
        adx_value = adx_data.get("adx")
        if adx_strength == "strong":
            if adx_direction == "bullish":
                buy_score += 0.15
                reasons.append(f"ADX={adx_value:.1f} 显示多头趋势强")
            elif adx_direction == "bearish":
                sell_score += 0.15
                reasons.append(f"ADX={adx_value:.1f} 显示空头趋势强")
        elif adx_strength == "weak":
            warnings.append("ADX 偏弱，趋势延续性不足，容易震荡")

        # ---------- MACD 评分 ----------
        cross = macd_data.get("cross_signal", "none")
        if cross == "golden_cross":
            buy_score += 0.25
            reasons.append("MACD 金叉信号 (DIF 上穿 DEA)")
        elif cross == "death_cross":
            sell_score += 0.25
            reasons.append("MACD 死叉信号 (DIF 下穿 DEA)")

        macd_bar = macd_data.get("macd_bar", 0)
        if isinstance(macd_bar, (int, float)):
            if macd_bar > 0:
                buy_score += 0.05
            else:
                sell_score += 0.05

        # ---------- RSI 评分 ----------
        rsi_val = rsi_data.get("rsi", 50)
        rsi_zone = rsi_data.get("zone", "neutral")
        if rsi_zone == "oversold":
            buy_score += 0.15
            reasons.append(f"RSI={rsi_val:.1f} 处于超卖区间")
        elif rsi_zone == "overbought":
            sell_score += 0.15
            reasons.append(f"RSI={rsi_val:.1f} 处于超买区间")
        elif isinstance(rsi_val, (int, float)):
            if rsi_val > 60:
                buy_score += 0.05
            elif rsi_val < 40:
                sell_score += 0.05
            reasons.append(f"RSI={rsi_val:.1f} 处于中性区间")

        if isinstance(rsi_val, (int, float)) and 25 < rsi_val < 35:
            warnings.append(f"RSI 接近超卖({rsi_val:.1f})，注意可能的反弹或继续下跌")

        # ---------- 布林带评分 ----------
        bb_pos = bb_data.get("position", "")
        if bb_pos == "below_lower":
            buy_score += 0.1
            reasons.append("价格跌破布林带下轨，可能超跌反弹")
        elif bb_pos == "above_upper":
            sell_score += 0.1
            reasons.append("价格突破布林带上轨，注意回调风险")
        elif bb_pos == "near_lower":
            buy_score += 0.05
            reasons.append("价格接近布林带下轨")
        elif bb_pos == "near_upper":
            sell_score += 0.05
            reasons.append("价格接近布林带上轨")

        # ---------- 摆动/动量指标 ----------
        if stoch_data.get("cross_signal") == "golden_cross":
            buy_score += 0.08
            reasons.append("KDJ 金叉，短线动能改善")
        elif stoch_data.get("cross_signal") == "death_cross":
            sell_score += 0.08
            reasons.append("KDJ 死叉，短线动能转弱")
        if stoch_data.get("zone") == "overbought":
            sell_score += 0.05
            warnings.append("KDJ 处于超买区，注意短线回落")
        elif stoch_data.get("zone") == "oversold":
            buy_score += 0.05
            reasons.append("KDJ 处于超卖区，存在修复可能")

        cci_zone = cci_data.get("zone")
        cci_value = cci_data.get("cci")
        if cci_zone == "strong_bullish":
            buy_score += 0.08
            reasons.append(f"CCI={cci_value:.1f}，趋势动能偏强")
        elif cci_zone == "strong_bearish":
            sell_score += 0.08
            reasons.append(f"CCI={cci_value:.1f}，趋势动能偏弱")

        mfi_zone = mfi_data.get("zone")
        mfi_value = mfi_data.get("mfi")
        if mfi_zone == "overbought":
            sell_score += 0.08
            warnings.append(f"MFI={mfi_value:.1f} 资金流过热")
        elif mfi_zone == "oversold":
            buy_score += 0.08
            reasons.append(f"MFI={mfi_value:.1f} 资金流超卖")

        wr_zone = wr_data.get("zone")
        if wr_zone == "overbought":
            sell_score += 0.04
        elif wr_zone == "oversold":
            buy_score += 0.04

        roc_val = roc_data.get("roc")
        if isinstance(roc_val, (int, float)):
            if roc_val > 5:
                buy_score += 0.06
                reasons.append(f"ROC={roc_val:.1f}%，中短期动量为正")
            elif roc_val < -5:
                sell_score += 0.06
                reasons.append(f"ROC={roc_val:.1f}%，中短期动量为负")

        # ---------- 成交量评分 ----------
        vol_ratio = vol_data.get("vol_ratio", 1.0)
        if isinstance(vol_ratio, (int, float)):
            if vol_ratio > 2.0:
                warnings.append(f"成交量异常放大 ({vol_ratio:.1f}x 均量)，注意异动")
            elif vol_ratio > 1.5:
                reasons.append(f"成交量放大 ({vol_ratio:.1f}x 均量)，市场活跃")

        obv_trend = obv_data.get("trend")
        if obv_trend == "accumulation":
            buy_score += 0.06
            reasons.append("OBV 高于均线，量价资金呈累积状态")
        elif obv_trend == "distribution":
            sell_score += 0.06
            reasons.append("OBV 低于均线，量价资金呈派发状态")

        # ---------- 支撑/阻力 ----------
        dist_to_support = sr_data.get("dist_to_support_pct")
        dist_to_resistance = sr_data.get("dist_to_resistance_pct")
        if dist_to_support is not None and dist_to_support < 2:
            buy_score += 0.1
            reasons.append(f"价格接近支撑位（距离 {dist_to_support}%），有反弹可能")
        if dist_to_resistance is not None and dist_to_resistance < 2:
            sell_score += 0.1
            reasons.append(f"价格接近阻力位（距离 {dist_to_resistance}%），有受阻可能")

        # ---------- 动量 ----------
        momentum = trend_data.get("momentum_5d_pct", 0)
        if isinstance(momentum, (int, float)):
            if momentum > 5:
                warnings.append(f"5日涨幅 {momentum}%，短期涨幅较大，追高风险")
            elif momentum < -5:
                warnings.append(f"5日跌幅 {momentum}%，短期跌幅较大")

        atr_pct = atr_data.get("atr_pct")
        if isinstance(atr_pct, (int, float)) and atr_pct > 4:
            warnings.append(f"ATR 占价格 {atr_pct:.2f}%，波动偏高，仓位和止损需更谨慎")
        hv_pct = hv_data.get("historical_volatility_pct")
        if isinstance(hv_pct, (int, float)) and hv_pct > 45:
            warnings.append(f"20日年化波动率约 {hv_pct:.1f}%，短期风险较高")

        # ---------- 决策 ----------
        net_score = buy_score - sell_score

        if net_score > 0.3:
            signal = "BUY"
            confidence = min(0.9, buy_score)
        elif net_score < -0.3:
            signal = "SELL"
            confidence = min(0.9, sell_score)
        elif net_score > 0.1:
            signal = "BUY"
            confidence = min(0.7, buy_score)
        elif net_score < -0.1:
            signal = "SELL"
            confidence = min(0.7, sell_score)
        else:
            signal = "HOLD"
            confidence = max(buy_score, sell_score) + 0.3
            reasons.append("多空信号不明确，建议观望")

        # 确保 confidence 在 [0, 1]
        confidence = max(0.1, min(1.0, confidence))

        # 如果没有任何理由，补充说明
        if not reasons:
            reasons.append("基于当前数据，未检测到明确的交易信号")

        output = TradingSignalOutput(
            ticker=ticker.upper(),
            signal=signal,
            confidence=round(confidence, 2),
            reasons=reasons,
            warnings=warnings,
        )

        return {
            "success": True,
            **output.model_dump(),
            "error": None,
        }

    except Exception as e:
        return {
            "success": False,
            "ticker": ticker.upper(),
            "signal": "HOLD",
            "confidence": 0.0,
            "reasons": [],
            "warnings": [],
            "error": f"信号生成异常: {type(e).__name__}: {e}",
        }
