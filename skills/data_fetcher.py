"""
数据获取 Skill
--------------
提供股票历史 K 线数据的获取功能。
使用 yfinance 作为数据源，支持多种时间周期和日期范围。
包含完善的异常处理与数据校验。
"""
from datetime import datetime, timedelta
from typing import Optional

import pandas as pd
import yfinance as yf
from pydantic import BaseModel, Field, field_validator


# ============================================================
# Pydantic 参数模型 — 为 LLM Function Calling 提供严格校验
# ============================================================

class FetchHistoricalDataInput(BaseModel):
    """fetch_historical_data 的输入参数模型"""
    ticker: str = Field(
        ...,
        description="股票代码，例如 'AAPL', 'TSLA', '600519.SS'（上交所）, '00700.HK'（港交所）",
        min_length=1,
        max_length=20,
    )
    start_date: str = Field(
        ...,
        description="起始日期，格式 YYYY-MM-DD，例如 '2024-01-01'",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
    )
    end_date: str = Field(
        default="",
        description="结束日期，格式 YYYY-MM-DD，例如 '2024-06-30'。若不提供则默认为今天",
        pattern=r"^(\d{4}-\d{2}-\d{2})?$",
    )
    interval: str = Field(
        default="1d",
        description="K 线周期，支持: '1m','2m','5m','15m','30m','60m','90m','1h','1d','5d','1wk','1mo','3mo'",
    )

    @field_validator("interval")
    @classmethod
    def validate_interval(cls, v: str) -> str:
        valid = {"1m", "2m", "5m", "15m", "30m", "60m", "90m", "1h", "1d", "5d", "1wk", "1mo", "3mo"}
        if v not in valid:
            raise ValueError(f"不支持的 K 线周期: {v}，可选值: {valid}")
        return v


# ============================================================
# Skill 函数实现
# ============================================================

def fetch_historical_data(
    ticker: str,
    start_date: str,
    end_date: str = "",
    interval: str = "1d",
) -> dict:
    """
    【Skill: 获取历史行情数据】

    从 Yahoo Finance 获取指定股票的历史 K 线数据。
    返回包含开高低收、成交量等字段的 DataFrame 序列化后的字典。

    Args:
        ticker:      股票代码，支持美股(如 AAPL)、A股(如 600519.SS)、港股(如 00700.HK)
        start_date:  起始日期 YYYY-MM-DD
        end_date:    结束日期 YYYY-MM-DD，默认今天
        interval:    K 线周期，默认 '1d'

    Returns:
        dict: {
            "success": bool,
            "ticker": str,
            "data": list[dict],   # JSON 序列化的行情数据
            "metadata": dict,     # 数据摘要（行数、日期范围等）
            "error": str | None
        }

    Examples:
        >>> fetch_historical_data("AAPL", "2024-01-01", "2024-03-31", "1d")
    """
    # 处理默认日期
    if not end_date:
        end_date = datetime.now().strftime("%Y-%m-%d")

    try:
        # ---------- 参数校验 ----------
        validated = FetchHistoricalDataInput(
            ticker=ticker.upper().strip(),
            start_date=start_date,
            end_date=end_date,
            interval=interval,
        )
    except Exception as ve:
        return {
            "success": False,
            "ticker": ticker.upper(),
            "data": [],
            "metadata": {},
            "error": f"参数校验失败: {ve}",
        }

    try:
        # ---------- 下载数据 ----------
        tk = yf.Ticker(validated.ticker)
        df: pd.DataFrame = tk.history(
            start=validated.start_date,
            end=validated.end_date,
            interval=validated.interval,
            auto_adjust=True,      # 自动使用 adjusted close
        )

        # ---------- 数据校验 ----------
        if df.empty:
            return {
                "success": False,
                "ticker": validated.ticker,
                "data": [],
                "metadata": {"row_count": 0},
                "error": f"未获取到 {validated.ticker} 在 {validated.start_date} ~ {validated.end_date} 期间的数据，请检查代码和日期范围是否正确。",
            }

        # ---------- 清洗数据 ----------
        # 重置索引，将 Date 从 index 变为列
        df = df.reset_index()
        # 统一列名为小写
        df.columns = [c.lower().replace(" ", "_") for c in df.columns]
        # 将日期列转为字符串用于 JSON 序列化
        date_col = "date" if "date" in df.columns else "datetime"
        df[date_col] = df[date_col].dt.strftime("%Y-%m-%d %H:%M:%S" if interval not in ("1d", "5d", "1wk", "1mo", "3mo") else "%Y-%m-%d")
        # 数值列保留 4 位小数
        numeric_cols = df.select_dtypes(include=["float64", "float32"]).columns
        df[numeric_cols] = df[numeric_cols].round(4)

        # ---------- 构建元数据 ----------
        # 计算涨跌幅
        if "close" in df.columns and len(df) >= 2:
            first_close = float(df["close"].iloc[0])
            last_close = float(df["close"].iloc[-1])
            change_pct = round((last_close - first_close) / first_close * 100, 2)
        else:
            first_close = last_close = change_pct = None

        metadata = {
            "row_count": len(df),
            "date_start": str(df[date_col].iloc[0]),
            "date_end": str(df[date_col].iloc[-1]),
            "interval": validated.interval,
            "columns": list(df.columns),
            "first_close": first_close,
            "last_close": last_close,
            "change_pct": change_pct,
        }

        # ---------- 序列化为字典列表 ----------
        records = df.to_dict(orient="records")

        return {
            "success": True,
            "ticker": validated.ticker,
            "data": records,
            "metadata": metadata,
            "error": None,
        }

    except Exception as e:
        return {
            "success": False,
            "ticker": validated.ticker,
            "data": [],
            "metadata": {},
            "error": f"数据获取异常: {type(e).__name__}: {e}",
        }


# ============================================================
# 辅助函数
# ============================================================

def get_current_price(ticker: str) -> dict:
    """
    获取股票当前实时价格及日内摘要。
    用作 Agent 的辅助感知工具。

    Args:
        ticker: 股票代码

    Returns:
        dict: {"ticker": str, "price": float, "change": float, "change_pct": float, ...}
    """
    try:
        tk = yf.Ticker(ticker.upper())
        info = tk.fast_info
        return {
            "success": True,
            "ticker": ticker.upper(),
            "price": round(info.get("lastPrice", info.get("regularMarketPrice", 0)), 2),
            "previous_close": round(info.get("previousClose", 0), 2),
            "day_high": round(info.get("dayHigh", 0), 2),
            "day_low": round(info.get("dayLow", 0), 2),
            "volume": info.get("lastVolume", 0),
            "error": None,
        }
    except Exception as e:
        return {
            "success": False,
            "ticker": ticker.upper(),
            "error": f"获取实时价格失败: {e}",
        }
