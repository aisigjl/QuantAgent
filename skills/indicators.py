"""
技术指标计算 Skill
------------------
提供常用的技术分析指标计算，包括：
- 移动平均线 (MA / SMA / EMA)
- MACD (异同移动平均线)
- RSI (相对强弱指标)
- 布林带 (Bollinger Bands)
- 成交量移动平均
- ATR / ADX / KDJ / CCI / OBV / MFI / Williams %R / ROC / 历史波动率
使用 ta (Technical Analysis Library) 库进行计算。
"""
from typing import Optional

import pandas as pd
import numpy as np
from pydantic import BaseModel, Field


# ============================================================
# Pydantic 参数模型
# ============================================================

class IndicatorInput(BaseModel):
    """技术指标计算的输入模型"""
    ticker: str = Field(..., description="股票代码")
    data_json: list = Field(
        ...,
        description="由 fetch_historical_data 返回的 data 列表",
    )
    indicators: list[str] = Field(
        default=["all"],
        description=(
            "需要计算的指标列表，可选: 'ma','ema','macd','rsi','bollinger','volume_ma',"
            "'atr','adx','stochastic','cci','obv','mfi','williams_r','roc','volatility' 或 'all'"
        ),
    )


# ============================================================
# 内部指标计算函数（不暴露给 Agent）
# ============================================================

def _safe_to_float(series: pd.Series, default: float = 0.0) -> float:
    """安全地将 Series 的最后一个有效值转为 float"""
    clean = series.dropna()
    if clean.empty:
        return default
    return float(clean.iloc[-1])


def _calc_ma(df: pd.DataFrame, periods: list[int] = None) -> dict:
    """计算简单移动平均线 (SMA)"""
    if periods is None:
        periods = [5, 10, 20, 50, 200]
    result = {}
    close = df["close"]
    for p in periods:
        col = f"ma_{p}"
        df[col] = close.rolling(window=p).mean().round(4)
        result[col] = _safe_to_float(df[col])
    return result


def _calc_ema(df: pd.DataFrame, periods: list[int] = None) -> dict:
    """计算指数移动平均线 (EMA)"""
    if periods is None:
        periods = [12, 26]
    result = {}
    close = df["close"]
    for p in periods:
        col = f"ema_{p}"
        df[col] = close.ewm(span=p, adjust=False).mean().round(4)
        result[col] = _safe_to_float(df[col])
    return result


def _calc_macd(df: pd.DataFrame) -> dict:
    """计算 MACD 指标"""
    close = df["close"]
    # 快线：12 日 EMA
    ema_12 = close.ewm(span=12, adjust=False).mean()
    # 慢线：26 日 EMA
    ema_26 = close.ewm(span=26, adjust=False).mean()
    # DIF = 快线 - 慢线
    df["macd_dif"] = (ema_12 - ema_26).round(4)
    # DEA (Signal) = DIF 的 9 日 EMA
    df["macd_dea"] = df["macd_dif"].ewm(span=9, adjust=False).mean().round(4)
    # MACD 柱 = 2 * (DIF - DEA)
    df["macd_bar"] = (2 * (df["macd_dif"] - df["macd_dea"])).round(4)

    # 金叉/死叉判断
    dif = df["macd_dif"].values
    dea = df["macd_dea"].values
    current_dif = _safe_to_float(df["macd_dif"])
    current_dea = _safe_to_float(df["macd_dea"])

    # 前一根柱的 DIF vs DEA
    prev_dif = float(dif[-2]) if len(dif) >= 2 and not np.isnan(dif[-2]) else None
    prev_dea = float(dea[-2]) if len(dea) >= 2 and not np.isnan(dea[-2]) else None

    if prev_dif is not None and prev_dea is not None:
        if prev_dif <= prev_dea and current_dif > current_dea:
            cross = "golden_cross"  # 金叉
        elif prev_dif >= prev_dea and current_dif < current_dea:
            cross = "death_cross"   # 死叉
        else:
            cross = "none"
    else:
        cross = "insufficient_data"

    return {
        "macd_dif": current_dif,
        "macd_dea": current_dea,
        "macd_bar": _safe_to_float(df["macd_bar"]),
        "cross_signal": cross,
    }


def _calc_rsi(df: pd.DataFrame, period: int = 14) -> dict:
    """计算 RSI (相对强弱指标)"""
    close = df["close"]
    delta = close.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = (-delta).where(delta < 0, 0.0)
    avg_gain = gain.rolling(window=period).mean()
    avg_loss = loss.rolling(window=period).mean()

    # 使用 Wilder 平滑（更常见于 RSI 计算）
    for i in range(period, len(avg_gain)):
        avg_gain.iloc[i] = (avg_gain.iloc[i - 1] * (period - 1) + gain.iloc[i]) / period
        avg_loss.iloc[i] = (avg_loss.iloc[i - 1] * (period - 1) + loss.iloc[i]) / period

    rs = avg_gain / avg_loss.replace(0, np.nan)
    df["rsi"] = (100.0 - (100.0 / (1.0 + rs))).round(2)

    current_rsi = _safe_to_float(df["rsi"])
    # 判断超买超卖区间
    if current_rsi == 0:
        zone = "insufficient_data"
    elif current_rsi > 70:
        zone = "overbought"   # 超买
    elif current_rsi < 30:
        zone = "oversold"     # 超卖
    else:
        zone = "neutral"

    return {
        "rsi": current_rsi,
        "zone": zone,
        "threshold_overbought": 70,
        "threshold_oversold": 30,
    }


def _calc_bollinger(df: pd.DataFrame, period: int = 20, std_multiplier: float = 2.0) -> dict:
    """计算布林带 (Bollinger Bands)"""
    close = df["close"]
    df["bb_mid"] = close.rolling(window=period).mean().round(4)
    std = close.rolling(window=period).std()
    df["bb_upper"] = (df["bb_mid"] + std_multiplier * std).round(4)
    df["bb_lower"] = (df["bb_mid"] - std_multiplier * std).round(4)
    df["bb_width"] = (df["bb_upper"] - df["bb_lower"]).round(4)
    df["bb_position"] = ((close - df["bb_lower"]) / (df["bb_upper"] - df["bb_lower"] + 1e-10)).round(4)

    current_close = _safe_to_float(close)
    current_bb_mid = _safe_to_float(df["bb_mid"])
    current_bb_upper = _safe_to_float(df["bb_upper"])
    current_bb_lower = _safe_to_float(df["bb_lower"])
    current_bb_position = _safe_to_float(df["bb_position"])

    # 判断价格在布林带中的位置
    if current_bb_position > 1.0:
        position_desc = "above_upper"   # 突破上轨
    elif current_bb_position < 0.0:
        position_desc = "below_lower"   # 跌破下轨
    elif current_bb_position > 0.8:
        position_desc = "near_upper"    # 接近上轨
    elif current_bb_position < 0.2:
        position_desc = "near_lower"    # 接近下轨
    else:
        position_desc = "middle"        # 中轨附近

    return {
        "bb_mid": current_bb_mid,
        "bb_upper": current_bb_upper,
        "bb_lower": current_bb_lower,
        "bb_width": _safe_to_float(df["bb_width"]),
        "position": position_desc,
        "position_pct": round(current_bb_position * 100, 1),
    }


def _calc_volume_ma(df: pd.DataFrame, period: int = 20) -> dict:
    """计算成交量移动平均"""
    if "volume" not in df.columns and "Volume" not in df.columns:
        return {"volume_ma": None, "error": "数据中缺少成交量列"}

    vol_col = "volume" if "volume" in df.columns else "Volume"
    df["vol_ma"] = df[vol_col].rolling(window=period).mean().round(0)
    current_vol = _safe_to_float(df[vol_col])
    current_vol_ma = _safe_to_float(df["vol_ma"])

    if current_vol_ma > 0:
        vol_ratio = round(current_vol / current_vol_ma, 2)
    else:
        vol_ratio = 1.0

    return {
        "current_volume": int(current_vol),
        "volume_ma": int(current_vol_ma),
        "vol_ratio": vol_ratio,
        "description": "放量" if vol_ratio > 1.5 else ("缩量" if vol_ratio < 0.5 else "正常"),
    }


def _true_range(df: pd.DataFrame) -> pd.Series:
    high = df["high"]
    low = df["low"]
    prev_close = df["close"].shift(1)
    return pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs(),
    ], axis=1).max(axis=1)


def _calc_atr(df: pd.DataFrame, period: int = 14) -> dict:
    """计算 ATR 平均真实波幅。"""
    atr = _true_range(df).ewm(alpha=1 / period, adjust=False).mean().round(4)
    close = _safe_to_float(df["close"])
    value = _safe_to_float(atr)
    atr_pct = round(value / close * 100, 2) if close else 0.0
    regime = "high_volatility" if atr_pct > 4 else "low_volatility" if atr_pct < 1.5 else "normal_volatility"
    return {"atr": value, "atr_pct": atr_pct, "regime": regime, "period": period}


def _calc_adx(df: pd.DataFrame, period: int = 14) -> dict:
    """计算 ADX 趋势强度。"""
    high = df["high"]
    low = df["low"]
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = up_move.where((up_move > down_move) & (up_move > 0), 0.0)
    minus_dm = down_move.where((down_move > up_move) & (down_move > 0), 0.0)
    atr = _true_range(df).ewm(alpha=1 / period, adjust=False).mean()
    plus_di = (100 * plus_dm.ewm(alpha=1 / period, adjust=False).mean() / atr.replace(0, np.nan)).round(2)
    minus_di = (100 * minus_dm.ewm(alpha=1 / period, adjust=False).mean() / atr.replace(0, np.nan)).round(2)
    dx = (100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)).round(2)
    adx = dx.ewm(alpha=1 / period, adjust=False).mean().round(2)
    current_adx = _safe_to_float(adx)
    current_plus = _safe_to_float(plus_di)
    current_minus = _safe_to_float(minus_di)
    strength = "strong" if current_adx >= 25 else "developing" if current_adx >= 18 else "weak"
    direction = "bullish" if current_plus > current_minus else "bearish" if current_minus > current_plus else "neutral"
    return {"adx": current_adx, "plus_di": current_plus, "minus_di": current_minus, "strength": strength, "direction": direction, "period": period}


def _calc_stochastic(df: pd.DataFrame, k_period: int = 14, d_period: int = 3) -> dict:
    """计算随机指标 K/D/J。"""
    low_min = df["low"].rolling(k_period).min()
    high_max = df["high"].rolling(k_period).max()
    k = (100 * (df["close"] - low_min) / (high_max - low_min).replace(0, np.nan)).round(2)
    d = k.rolling(d_period).mean().round(2)
    j = (3 * k - 2 * d).round(2)
    current_k = _safe_to_float(k)
    current_d = _safe_to_float(d)
    zone = "overbought" if current_k > 80 and current_d > 80 else "oversold" if current_k < 20 and current_d < 20 else "neutral"
    cross = "none"
    if len(k.dropna()) >= 2 and len(d.dropna()) >= 2:
        prev_k = float(k.dropna().iloc[-2])
        prev_d = float(d.dropna().iloc[-2])
        if prev_k <= prev_d and current_k > current_d:
            cross = "golden_cross"
        elif prev_k >= prev_d and current_k < current_d:
            cross = "death_cross"
    return {"k": current_k, "d": current_d, "j": _safe_to_float(j), "zone": zone, "cross_signal": cross}


def _calc_cci(df: pd.DataFrame, period: int = 20) -> dict:
    """计算 CCI 顺势指标。"""
    typical = (df["high"] + df["low"] + df["close"]) / 3
    ma = typical.rolling(period).mean()
    mean_dev = typical.rolling(period).apply(lambda x: np.mean(np.abs(x - np.mean(x))), raw=True)
    cci = ((typical - ma) / (0.015 * mean_dev.replace(0, np.nan))).round(2)
    value = _safe_to_float(cci)
    zone = "strong_bullish" if value > 100 else "strong_bearish" if value < -100 else "neutral"
    return {"cci": value, "zone": zone, "period": period}


def _calc_obv(df: pd.DataFrame) -> dict:
    """计算 OBV 能量潮。"""
    if "volume" not in df.columns:
        return {"obv": 0, "trend": "no_volume", "error": "数据中缺少成交量列"}
    direction = np.sign(df["close"].diff()).fillna(0)
    obv = (direction * df["volume"]).cumsum()
    obv_ma = obv.rolling(20).mean()
    current = _safe_to_float(obv)
    current_ma = _safe_to_float(obv_ma)
    trend = "accumulation" if current > current_ma else "distribution" if current < current_ma else "neutral"
    return {"obv": int(current), "obv_ma20": int(current_ma), "trend": trend}


def _calc_mfi(df: pd.DataFrame, period: int = 14) -> dict:
    """计算 MFI 资金流量指标。"""
    if "volume" not in df.columns:
        return {"mfi": 0, "zone": "no_volume", "error": "数据中缺少成交量列"}
    typical = (df["high"] + df["low"] + df["close"]) / 3
    raw_money = typical * df["volume"]
    positive = raw_money.where(typical.diff() > 0, 0.0)
    negative = raw_money.where(typical.diff() < 0, 0.0)
    ratio = positive.rolling(period).sum() / negative.rolling(period).sum().replace(0, np.nan)
    mfi = (100 - (100 / (1 + ratio))).round(2)
    value = _safe_to_float(mfi)
    zone = "overbought" if value > 80 else "oversold" if value < 20 else "neutral"
    return {"mfi": value, "zone": zone, "period": period}


def _calc_williams_r(df: pd.DataFrame, period: int = 14) -> dict:
    """计算 Williams %R。"""
    highest = df["high"].rolling(period).max()
    lowest = df["low"].rolling(period).min()
    wr = (-100 * (highest - df["close"]) / (highest - lowest).replace(0, np.nan)).round(2)
    value = _safe_to_float(wr)
    zone = "overbought" if value > -20 else "oversold" if value < -80 else "neutral"
    return {"williams_r": value, "zone": zone, "period": period}


def _calc_roc(df: pd.DataFrame, period: int = 12) -> dict:
    """计算 ROC 价格变动率。"""
    roc = ((df["close"] / df["close"].shift(period) - 1) * 100).round(2)
    value = _safe_to_float(roc)
    return {"roc": value, "momentum": "positive" if value > 0 else "negative" if value < 0 else "neutral", "period": period}


def _calc_volatility(df: pd.DataFrame, period: int = 20) -> dict:
    """计算年化历史波动率。"""
    vol = (df["close"].pct_change().rolling(period).std() * np.sqrt(252) * 100).round(2)
    value = _safe_to_float(vol)
    regime = "high" if value > 45 else "low" if value < 20 else "normal"
    return {"historical_volatility_pct": value, "regime": regime, "period": period}


# ============================================================
# Skill 主函数
# ============================================================

def calculate_technical_indicators(
    ticker: str,
    data_json: list = None,
    indicators: Optional[list[str]] = None,
    **kwargs,
) -> dict:
    """
    【Skill: 计算技术指标】

    基于历史 K 线数据计算多种常用技术指标，帮助判断趋势、动能和超买超卖状态。

    计算指标包括：
    - MA (移动平均线): MA5, MA10, MA20, MA50, MA200
    - EMA (指数移动平均线): EMA12, EMA26
    - MACD: DIF/DEA/柱状图，包含金叉死叉信号
    - RSI (14日): 数值 + 超买/超卖/中性区间判断
    - 布林带 (20日, 2σ): 上轨/中轨/下轨 + 价格位置
    - 成交量均线: 当前量 / 20日均量比率
    - ATR/ADX/KDJ/CCI/OBV/MFI/Williams %R/ROC/历史波动率: 趋势强度、动量、波动和量价确认

    Args:
        ticker:      股票代码
        data_json:   由 fetch_historical_data 返回的 data 列表
        indicators:  需要计算的指标列表，传 None 或 ['all'] 表示全部计算。
                     可选值: 'ma','ema','macd','rsi','bollinger','volume_ma',
                     'atr','adx','stochastic','cci','obv','mfi','williams_r','roc','volatility'

    Returns:
        dict: {
            "success": bool,
            "ticker": str,
            "indicators": dict,   # 按指标名称组织的计算结果
            "summary": str,       # 一句话总结
            "error": str | None
        }
    """
    # 兼容 LLM 传参变体: 'data' → 'data_json'
    if data_json is None and "data" in kwargs:
        data_json = kwargs["data"]

    # 参数默认值处理
    if indicators is None or "all" in indicators:
        indicators = [
            "ma", "ema", "macd", "rsi", "bollinger", "volume_ma",
            "atr", "adx", "stochastic", "cci", "obv", "mfi",
            "williams_r", "roc", "volatility",
        ]

    try:
        # ---------- 数据格式转换 ----------
        if not data_json:
            return {
                "success": False,
                "ticker": ticker.upper(),
                "indicators": {},
                "summary": "",
                "error": "输入数据为空，无法计算指标",
            }

        df = pd.DataFrame(data_json)

        # 确保有 close 列
        if "close" not in df.columns:
            return {
                "success": False,
                "ticker": ticker.upper(),
                "indicators": {},
                "summary": "",
                "error": f"数据中未找到 'close' 列，请确认数据格式。当前列: {list(df.columns)}",
            }

        # 确保数据足够
        if len(df) < 20:
            return {
                "success": False,
                "ticker": ticker.upper(),
                "indicators": {},
                "summary": "",
                "error": f"数据量不足（仅 {len(df)} 条），计算指标至少需要 20 条记录",
            }

        # ---------- 按需计算指标 ----------
        results: dict = {}
        errors: list[str] = []

        for ind in indicators:
            try:
                if ind == "ma":
                    results["ma"] = _calc_ma(df)
                elif ind == "ema":
                    results["ema"] = _calc_ema(df)
                elif ind == "macd":
                    results["macd"] = _calc_macd(df)
                elif ind == "rsi":
                    results["rsi"] = _calc_rsi(df)
                elif ind == "bollinger":
                    results["bollinger"] = _calc_bollinger(df)
                elif ind == "volume_ma":
                    results["volume_ma"] = _calc_volume_ma(df)
                elif ind == "atr":
                    results["atr"] = _calc_atr(df)
                elif ind == "adx":
                    results["adx"] = _calc_adx(df)
                elif ind in ("stochastic", "kdj"):
                    results["stochastic"] = _calc_stochastic(df)
                elif ind == "cci":
                    results["cci"] = _calc_cci(df)
                elif ind == "obv":
                    results["obv"] = _calc_obv(df)
                elif ind == "mfi":
                    results["mfi"] = _calc_mfi(df)
                elif ind == "williams_r":
                    results["williams_r"] = _calc_williams_r(df)
                elif ind == "roc":
                    results["roc"] = _calc_roc(df)
                elif ind == "volatility":
                    results["volatility"] = _calc_volatility(df)
            except Exception as ie:
                errors.append(f"[{ind}] 计算失败: {ie}")

        # ---------- 生成一句话摘要 ----------
        summary_parts = []

        # RSI 状态
        rsi_data = results.get("rsi", {})
        rsi_val = rsi_data.get("rsi", None)
        if rsi_val is not None:
            summary_parts.append(f"RSI={rsi_val:.1f}({rsi_data.get('zone','')})")

        # MACD 信号
        macd_data = results.get("macd", {})
        if macd_data.get("cross_signal") == "golden_cross":
            summary_parts.append("MACD金叉")
        elif macd_data.get("cross_signal") == "death_cross":
            summary_parts.append("MACD死叉")

        # 均线排列
        ma_data = results.get("ma", {})
        if ma_data.get("ma_5") and ma_data.get("ma_20"):
            if ma_data["ma_5"] > ma_data.get("ma_20", 0):
                summary_parts.append("短线多头排列")
            else:
                summary_parts.append("短线空头排列")

        # 布林带位置
        bb_data = results.get("bollinger", {})
        if bb_data.get("position"):
            summary_parts.append(f"布林带位置:{bb_data['position']}")

        adx_data = results.get("adx", {})
        if adx_data.get("adx"):
            summary_parts.append(f"ADX={adx_data['adx']:.1f}({adx_data.get('strength','')}/{adx_data.get('direction','')})")

        atr_data = results.get("atr", {})
        if atr_data.get("atr_pct") is not None:
            summary_parts.append(f"ATR={atr_data.get('atr_pct')}%")

        stoch_data = results.get("stochastic", {})
        if stoch_data.get("zone"):
            summary_parts.append(f"KDJ:{stoch_data.get('zone')}")

        mfi_data = results.get("mfi", {})
        if mfi_data.get("mfi"):
            summary_parts.append(f"MFI={mfi_data['mfi']:.1f}({mfi_data.get('zone','')})")

        obv_data = results.get("obv", {})
        if obv_data.get("trend"):
            summary_parts.append(f"OBV:{obv_data['trend']}")

        summary = "；".join(summary_parts) if summary_parts else "指标计算完成"

        return {
            "success": True,
            "ticker": ticker.upper(),
            "indicators": results,
            "summary": summary,
            "error": ("; ".join(errors) if errors else None),
        }

    except Exception as e:
        return {
            "success": False,
            "ticker": ticker.upper(),
            "indicators": {},
            "summary": "",
            "error": f"指标计算异常: {type(e).__name__}: {e}",
        }
