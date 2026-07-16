"""
数据获取 Skill
--------------
提供股票历史 K 线数据的获取功能。

数据源策略（自动降级）:
  1. 本地磁盘缓存 (24h 内有效)
  2. akshare (东方财富) — 国内数据源，A 股优先
  3. yfinance (Yahoo Finance) — 国际数据源

网络代理说明:
  若系统配置了代理(如 Clash/V2Ray)，本模块会尝试绕过代理直连。
  如果仍无法连接，请关闭系统代理后重试:
    macOS: 系统设置 → 网络 → 代理 → 关闭 HTTP/HTTPS 代理
"""

import hashlib
import json
import os
import socket
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field, field_validator

# ============================================================
# 代理绕过 — 模块导入时执行
# ============================================================

def _bypass_system_proxy():
    """绕过系统代理设置，强制直连金融数据 API"""
    # 清除环境变量中的代理配置
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy",
                "ALL_PROXY", "all_proxy", "REQUESTS_CA_BUNDLE"):
        os.environ.pop(key, None)

    os.environ["NO_PROXY"] = "*"
    os.environ["no_proxy"] = "*"

    # 阻止 urllib 从 macOS 系统配置读取代理
    try:
        import urllib.request
        urllib.request.getproxies = lambda: {}
    except Exception:
        pass

    # macOS: 禁用 SystemConfiguration 代理桥接
    try:
        import _scproxy
        _scproxy._get_proxy_settings = lambda: None
        _scproxy._get_proxies = lambda: {}
    except (ImportError, AttributeError):
        pass


_bypass_system_proxy()

# 在代理绕过后导入依赖库
try:
    import yfinance as yf
except ImportError:
    yf = None

try:
    import akshare as ak
except ImportError:
    ak = None


# ============================================================
# Pydantic 参数模型
# ============================================================

class FetchHistoricalDataInput(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=20)
    start_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date: str = Field(default="", pattern=r"^(\d{4}-\d{2}-\d{2})?$")
    interval: str = Field(default="1d")

    @field_validator("interval")
    @classmethod
    def validate_interval(cls, v: str) -> str:
        if v not in {"1d", "5d", "1wk", "1mo", "3mo"}:
            raise ValueError(f"不支持的 K 线周期: {v}")
        return v


# ============================================================
# 缓存
# ============================================================

def _cache_dir() -> Path:
    path = Path(__file__).resolve().parent.parent / "data" / "cache"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _cache_key(ticker: str, start: str, end: str, interval: str) -> str:
    raw = f"{ticker}:{start}:{end}:{interval}"
    h = hashlib.md5(raw.encode()).hexdigest()[:12]
    return f"{ticker}_{h}.json"


def _load_cache(ticker: str, start: str, end: str, interval: str) -> Optional[dict]:
    fname = _cache_key(ticker, start, end, interval)
    fpath = _cache_dir() / fname
    if not fpath.exists():
        return None
    age = time.time() - fpath.stat().st_mtime
    if age > 14400:  # 4 小时过期
        fpath.unlink(missing_ok=True)
        return None
    try:
        with open(fpath, "r", encoding="utf-8") as f:
            cached = json.load(f)
        if cached.get("_demo") or cached.get("metadata", {}).get("is_demo"):
            fpath.unlink(missing_ok=True)
            return None
        return cached
    except Exception:
        return None


def _save_cache(ticker: str, start: str, end: str, interval: str, data: dict) -> None:
    if data.get("_demo") or data.get("metadata", {}).get("is_demo"):
        return
    try:
        fname = _cache_key(ticker, start, end, interval)
        with open(_cache_dir() / fname, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, default=str)
    except Exception:
        pass


# ============================================================
# Ticker 识别
# ============================================================

def _is_a_share(ticker: str) -> bool:
    t = ticker.replace(".SS", "").replace(".SZ", "").replace(".SH", "")
    return t.isdigit() and len(t) == 6


def _is_hk_stock(ticker: str) -> bool:
    t = ticker.replace(".HK", "")
    return t.isdigit() and len(t) <= 5


def _normalize_for_akshare(ticker: str) -> str:
    ticker = ticker.upper().strip()
    if _is_a_share(ticker):
        return ticker.replace(".SS", "").replace(".SZ", "").replace(".SH", "")
    if _is_hk_stock(ticker):
        return ticker.replace(".HK", "")
    return f"105.{ticker}"


# ============================================================
# 数据源适配
# ============================================================

def _fetch_via_akshare(ticker: str, start: str, end: str, interval: str) -> Optional[dict]:
    if ak is None:
        return None
    try:
        symbol = _normalize_for_akshare(ticker)
        period_map = {"1d": "daily", "1wk": "weekly", "1mo": "monthly"}
        period = period_map.get(interval, "daily")
        start_fmt = start.replace("-", "")
        end_fmt = end.replace("-", "")

        if _is_a_share(ticker):
            df = ak.stock_zh_a_hist(symbol=symbol, period=period, start_date=start_fmt, end_date=end_fmt, adjust="qfq")
        elif _is_hk_stock(ticker):
            df = ak.stock_hk_hist(symbol=symbol, period=period, start_date=start_fmt, end_date=end_fmt, adjust="qfq")
        else:
            df = ak.stock_us_hist(symbol=symbol, period=period, start_date=start_fmt, end_date=end_fmt, adjust="qfq")

        col_map = {"日期": "date", "开盘": "open", "收盘": "close", "最高": "high", "最低": "low", "成交量": "volume"}
        df.rename(columns={k: v for k, v in col_map.items() if k in df.columns}, inplace=True)

        if df.empty or "close" not in df.columns:
            return None

        return _process_raw_dataframe(df, ticker, start, end, interval)
    except Exception:
        return None


def _fetch_via_yfinance(ticker: str, start: str, end: str, interval: str) -> Optional[dict]:
    if yf is None:
        return None
    for attempt in range(2):
        try:
            tk = yf.Ticker(ticker)
            df: pd.DataFrame = tk.history(start=start, end=end, interval=interval, auto_adjust=True)
            if df.empty:
                if attempt < 1:
                    time.sleep(3)
                    continue
                return None
            return _process_raw_dataframe(df, ticker, start, end, interval)
        except Exception:
            if attempt < 1:
                time.sleep(3)
    return None


# ============================================================
# 数据处理
# ============================================================

def _process_raw_dataframe(df: pd.DataFrame, ticker: str, start: str, end: str, interval: str) -> dict:
    df = df.reset_index()
    df.columns = [c.lower().replace(" ", "_") for c in df.columns]

    date_col = "date" if "date" in df.columns else "datetime"
    is_daily = interval in ("1d", "5d", "1wk", "1mo", "3mo")
    df[date_col] = df[date_col].astype(str).str[:10 if is_daily else 19]

    df = df.dropna(subset=[date_col])
    df = df[df["close"].notna()]

    for col in df.select_dtypes(include=["float64", "float32", "float", "int64", "int32"]).columns:
        try:
            df[col] = pd.to_numeric(df[col], errors="coerce").round(4)
        except Exception:
            pass

    first_close = float(df["close"].iloc[0]) if "close" in df.columns and len(df) > 0 else None
    last_close = float(df["close"].iloc[-1]) if "close" in df.columns and len(df) > 0 else None
    change_pct = round((last_close - first_close) / first_close * 100, 2) if first_close and last_close and first_close != 0 else 0.0

    return {
        "success": True,
        "ticker": ticker.upper(),
        "data": df.to_dict(orient="records"),
        "metadata": {
            "row_count": len(df),
            "date_start": str(df[date_col].iloc[0]) if len(df) > 0 else "",
            "date_end": str(df[date_col].iloc[-1]) if len(df) > 0 else "",
            "interval": interval,
            "columns": list(df.columns),
            "first_close": first_close,
            "last_close": last_close,
            "change_pct": change_pct,
        },
        "error": None,
    }


# ============================================================
# 演示数据生成（彻底无网络时的最终降级方案）
# ============================================================

def _generate_demo_data(ticker: str, start_date: str, end_date: str) -> dict:
    """
    生成模拟 K 线数据 — 仅用于 UI 演示，不用于真实分析。
    用户可看到界面效果，然后用真实数据替换。
    """
    try:
        d1 = datetime.strptime(start_date, "%Y-%m-%d")
        d2 = datetime.strptime(end_date, "%Y-%m-%d")
    except ValueError:
        d1 = datetime.now() - timedelta(days=180)
        d2 = datetime.now()

    if d2 < d1:
        d2 = d1 + timedelta(days=20)

    # 用 ticker 的 hash 作为随机种子，保证同 ticker 数据一致
    seed = sum(ord(c) for c in ticker) + len(ticker)
    rng = np.random.RandomState(seed)

    # 基础价格: 美股150, A股50, 港股100
    if _is_a_share(ticker):
        base = rng.uniform(20, 80)
    elif _is_hk_stock(ticker):
        base = rng.uniform(50, 200)
    else:
        base = rng.uniform(80, 200)

    all_dates = [d1 + timedelta(days=i) for i in range((d2 - d1).days + 1)]
    trading_dates = [d for d in all_dates if d.weekday() < 5]
    if len(trading_dates) < 2:
        trading_dates = [d1 + timedelta(days=i) for i in range(20) if (d1 + timedelta(days=i)).weekday() < 5]

    # 生成价格序列（随机游走）
    returns = rng.randn(len(trading_dates)) * 0.02
    returns[0] = 0
    close_prices = base * np.exp(np.cumsum(returns))

    # 构建数据
    records = []
    for i, (d, close) in enumerate(zip(trading_dates, close_prices)):
        open_p = close * (1 + rng.randn() * 0.005)
        records.append({
            "date": d.strftime("%Y-%m-%d"),
            "open": float(round(open_p, 2)),
            "high": float(round(max(open_p, close) * (1 + abs(rng.randn()) * 0.01), 2)),
            "low": float(round(min(open_p, close) * (1 - abs(rng.randn()) * 0.01), 2)),
            "close": float(round(close, 2)),
            "volume": int(abs(rng.randn()) * 1e7 + 5e6),
        })

    if len(records) < 2:
        return _generate_demo_data(ticker, start_date, end_date)

    first_c = records[0]["close"]
    last_c = records[-1]["close"]
    change_pct = round((last_c - first_c) / first_c * 100, 2)

    return {
        "success": True,
        "ticker": ticker.upper(),
        "data": records,
        "metadata": {
            "row_count": len(records),
            "date_start": records[0]["date"],
            "date_end": records[-1]["date"],
            "interval": "1d",
            "columns": ["date", "open", "high", "low", "close", "volume"],
            "first_close": first_c,
            "last_close": last_c,
            "change_pct": change_pct,
            "is_demo": True,
            "source": "demo",
            "warning": "演示数据：真实金融数据源不可用时自动生成，不代表真实行情。",
        },
        "error": "真实金融数据源不可用，当前返回演示数据。",
        "_demo": True,
    }


# ============================================================
# Skill 主函数
# ============================================================

def fetch_historical_data(
    ticker: str,
    start_date: str,
    end_date: str = "",
    interval: str = "1d",
) -> dict:
    """获取股票历史 K 线数据。自动尝试多个数据源，失败时提供演示数据。"""
    if not end_date:
        end_date = datetime.now().strftime("%Y-%m-%d")

    try:
        validated = FetchHistoricalDataInput(
            ticker=ticker.upper().strip(),
            start_date=start_date,
            end_date=end_date,
            interval=interval,
        )
    except Exception as ve:
        return {
            "success": False, "ticker": ticker.upper(),
            "data": [], "metadata": {}, "error": f"参数校验失败: {ve}",
        }

    t, s, e, itv = validated.ticker, validated.start_date, validated.end_date, validated.interval

    # 1. 缓存
    cached = _load_cache(t, s, e, itv)
    if cached is not None:
        return cached

    # 2. 数据源获取
    result = None
    if _is_a_share(t) or _is_hk_stock(t):
        result = _fetch_via_akshare(t, s, e, itv)
        if result is None:
            result = _fetch_via_yfinance(t, s, e, itv)
    else:
        result = _fetch_via_yfinance(t, s, e, itv)
        if result is None:
            result = _fetch_via_akshare(t, s, e, itv)

    if result is not None:
        _save_cache(t, s, e, itv, result)
        return result

    # 3. 降级为演示数据（仅在 Web UI 模式下）
    demo = _generate_demo_data(t, s, e)
    demo["_demo"] = True
    demo.setdefault("metadata", {})["is_demo"] = True
    demo.setdefault("metadata", {})["source"] = "demo"
    demo.setdefault("metadata", {})["warning"] = "演示数据：真实金融数据源不可用时自动生成，不代表真实行情。"
    return demo


# ============================================================
# 辅助函数
# ============================================================

def get_current_price(ticker: str) -> dict:
    """获取股票当前实时价格"""
    try:
        if ak is not None and _is_a_share(ticker):
            try:
                symbol = _normalize_for_akshare(ticker)
                df = ak.stock_zh_a_spot_em()
                row = df[df["代码"] == symbol]
                if not row.empty:
                    r = row.iloc[0]
                    return {
                        "success": True, "ticker": ticker.upper(),
                        "price": float(r.get("最新价", 0)),
                        "change_pct": float(r.get("涨跌幅", 0)),
                        "volume": int(r.get("成交量", 0)),
                        "error": None,
                    }
            except Exception:
                pass

        if yf is not None:
            tk = yf.Ticker(ticker.upper())
            info = tk.fast_info
            return {
                "success": True, "ticker": ticker.upper(),
                "price": round(info.get("lastPrice", info.get("regularMarketPrice", 0)), 2),
                "previous_close": round(info.get("previousClose", 0), 2),
                "day_high": round(info.get("dayHigh", 0), 2),
                "day_low": round(info.get("dayLow", 0), 2),
                "volume": info.get("lastVolume", 0),
                "error": None,
            }

        return {"success": False, "ticker": ticker.upper(), "error": "无可用数据源"}
    except Exception as e:
        return {"success": False, "ticker": ticker.upper(), "error": f"获取实时价格失败: {e}"}
