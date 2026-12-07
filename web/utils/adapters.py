"""
数据适配器 (Data Adapters)
--------------------------
将 Skill 函数返回的字典结果转换为 Plotly 图表所需的数据格式。
Skills 返回的是 LLM 决策用的摘要值，图表需要完整的时间序列，
因此部分指标在此层重新计算。
"""

import pandas as pd
import numpy as np


def extract_ohlc_data(raw_result: dict) -> pd.DataFrame:
    """
    从 fetch_historical_data 的结果中提取 OHLC DataFrame。

    Args:
        raw_result: fetch_historical_data 的返回字典

    Returns:
        pd.DataFrame 包含 date, open, high, low, close, volume 列
    """
    data = raw_result.get("data", [])
    if not data:
        return pd.DataFrame()

    df = pd.DataFrame(data)
    # 确保必要列存在
    required = {"open", "high", "low", "close"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"数据缺少必要列: {missing}")

    # 确保 date 列存在并转为 datetime
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"])
    elif "datetime" in df.columns:
        df["date"] = pd.to_datetime(df["datetime"])

    # 数值类型转换
    for col in ["open", "high", "low", "close"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    if "volume" in df.columns:
        df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0).astype(int)

    return df


def compute_ma_series(df: pd.DataFrame, periods: list[int] = None) -> dict:
    """计算 MA 时间序列。返回 {f'ma_{p}': np.array, ...}"""
    if periods is None:
        periods = [5, 10, 20, 50]
    result = {}
    close = df["close"].values
    for p in periods:
        ma = pd.Series(close).rolling(window=p).mean().round(4).values
        result[f"ma_{p}"] = ma
    return result


def compute_macd_series(df: pd.DataFrame) -> dict:
    """
    计算 MACD 完整时间序列。

    Returns:
        dict with keys: dif (np.array), dea (np.array), bar (np.array)
    """
    close = df["close"].values
    ema12 = pd.Series(close).ewm(span=12, adjust=False).mean().values
    ema26 = pd.Series(close).ewm(span=26, adjust=False).mean().values
    dif = ema12 - ema26
    dea = pd.Series(dif).ewm(span=9, adjust=False).mean().values
    bar = 2 * (dif - dea)

    return {
        "dif": np.round(dif, 4),
        "dea": np.round(dea, 4),
        "bar": np.round(bar, 4),
    }


def compute_rsi_series(df: pd.DataFrame, period: int = 14) -> np.ndarray:
    """
    计算 RSI 完整时间序列（Wilder 平滑）。

    Returns:
        np.array of RSI values
    """
    close = df["close"].values
    delta = np.diff(close, prepend=close[0])
    gain = np.where(delta > 0, delta, 0.0)
    loss = np.where(delta < 0, -delta, 0.0)

    n = len(close)
    rsi = np.full(n, np.nan)

    if n <= period:
        return rsi

    # 初始平均值（简单平均）
    avg_gain = np.mean(gain[1:period + 1])
    avg_loss = np.mean(loss[1:period + 1])

    if avg_loss == 0:
        rsi[period] = 100.0
    else:
        rs = avg_gain / avg_loss
        rsi[period] = 100.0 - (100.0 / (1.0 + rs))

    # Wilder 平滑
    for i in range(period + 1, n):
        avg_gain = (avg_gain * (period - 1) + gain[i]) / period
        avg_loss = (avg_loss * (period - 1) + loss[i]) / period
        if avg_loss == 0:
            rsi[i] = 100.0
        else:
            rs = avg_gain / avg_loss
            rsi[i] = 100.0 - (100.0 / (1.0 + rs))

    return np.round(rsi, 2)


def compute_bollinger_series(df: pd.DataFrame, period: int = 20, std_multiplier: float = 2.0) -> dict:
    """
    计算布林带完整时间序列。

    Returns:
        dict with keys: upper, mid, lower (np.array)
    """
    close = df["close"].values
    mid = pd.Series(close).rolling(window=period).mean().values
    std = pd.Series(close).rolling(window=period).std().values
    upper = mid + std_multiplier * std
    lower = mid - std_multiplier * std

    return {
        "upper": np.round(upper, 4),
        "mid": np.round(mid, 4),
        "lower": np.round(lower, 4),
    }


def convert_backtest_to_plot_data(result) -> dict:
    """
    将 BacktestResult 转为绘图所需数据。
    优先使用回测引擎的逐日权益账本，旧结果回退到成交记录。

    Returns:
        dict with: dates, equity_values, drawdowns
    """
    if getattr(result, "equity_dates", None):
        return {
            "dates": list(result.equity_dates),
            "equity_values": list(result.equity_values),
            "drawdowns": list(result.drawdowns_pct),
        }
    # 兼容旧版持久化结果；旧结果只有成交日数据，无法还原逐日权益。
    trades = result.trades
    if not trades:
        return {"dates": [], "equity_values": [], "drawdowns": []}

    dates = []
    equity_values = []
    if hasattr(result, "ticker"):
        pass  # 使用 trades 中的总价值数据

    for t in trades:
        dates.append(t.date)
        equity_values.append(t.total_value_after)

    # 计算回撤
    equity_arr = np.array(equity_values)
    peak = np.maximum.accumulate(equity_arr)
    drawdowns = (equity_arr - peak) / peak  # 负数（比例）

    return {
        "dates": dates,
        "equity_values": equity_values,
        "drawdowns": list(np.round(drawdowns * 100, 2)),  # 转为百分比
    }
