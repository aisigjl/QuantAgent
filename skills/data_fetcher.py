"""
数据获取 Skill
--------------
提供股票历史 K 线数据的获取功能。

数据源策略（自动降级）:
  1. 本地磁盘缓存 (4h 内有效)
  2. 东方财富公开 K 线接口 — A 股优先
  3. 搜狐历史行情接口 — A 股备用
  4. Yahoo Chart JSON — 国际股票/指数直连接口（绕过 yfinance 限流）
  5. akshare (东方财富) — 国内数据源，A 股/港股/美股
  6. yfinance (Yahoo Finance) — 国际数据源

网络代理说明:
  默认尊重系统/环境代理配置。若你的代理会拦截金融 API，可设置
  FINANCE_BYPASS_PROXY=1 强制直连。
"""

import hashlib
import json
import os
import socket
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field, field_validator

try:
    import requests
except ImportError:
    requests = None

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


if os.getenv("FINANCE_BYPASS_PROXY", "").strip().lower() in {"1", "true", "yes", "on"}:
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


def _eastmoney_secid(ticker: str) -> Optional[str]:
    """Return Eastmoney secid for supported A-share tickers."""
    symbol = ticker.upper().strip().replace(".SS", "").replace(".SH", "").replace(".SZ", "")
    if not (symbol.isdigit() and len(symbol) == 6):
        return None

    # Eastmoney market prefix: 1 = Shanghai, 0 = Shenzhen/Beijing-compatible.
    if symbol.startswith(("600", "601", "603", "605", "688", "689", "900")):
        return f"1.{symbol}"
    return f"0.{symbol}"


def _requests_get(url: str, *, use_env_proxy: bool, **kwargs):
    """requests.get with explicit proxy behavior."""
    if requests is None:
        raise RuntimeError("requests 未安装")
    session = requests.Session()
    session.trust_env = use_env_proxy
    try:
        return session.get(url, **kwargs)
    finally:
        session.close()


# ============================================================
# 数据源适配
# ============================================================

def _fetch_via_eastmoney_http(ticker: str, start: str, end: str, interval: str) -> tuple[Optional[dict], Optional[str]]:
    """Fetch A-share K lines from Eastmoney's public HTTP API."""
    if requests is None:
        return None, "requests 未安装"

    secid = _eastmoney_secid(ticker)
    if secid is None:
        return None, "非 A 股代码，跳过东方财富 HTTP 源"

    klt_map = {"1d": "101", "5d": "101", "1wk": "102", "1mo": "103", "3mo": "103"}
    klt = klt_map.get(interval)
    if not klt:
        return None, f"东方财富 HTTP 源不支持周期 {interval}"

    params = {
        "secid": secid,
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
        "klt": klt,
        "fqt": "1",  # 前复权
        "beg": start.replace("-", ""),
        "end": end.replace("-", ""),
    }

    errors = []
    endpoints = [
        "https://push2his.eastmoney.com/api/qt/stock/kline/get",
        "http://push2his.eastmoney.com/api/qt/stock/kline/get",
    ]
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
        ),
        "Accept": "application/json,text/plain,*/*",
        "Referer": "https://quote.eastmoney.com/",
    }

    # First try direct connection. Some local proxies close Eastmoney connections.
    # If direct DNS is unavailable, retry once with environment proxy settings.
    for use_env_proxy in (False, True):
        for endpoint in endpoints:
            for attempt in range(3):
                try:
                    resp = _requests_get(
                        endpoint,
                        use_env_proxy=use_env_proxy,
                        params=params,
                        timeout=12,
                        headers=headers,
                    )
                    resp.raise_for_status()
                    payload = resp.json()
                    data = (payload.get("data") or {})
                    klines = data.get("klines") or []
                    if not klines:
                        return None, f"东方财富 HTTP 源无数据: {payload.get('message') or payload.get('rc')}"
                    break
                except Exception as exc:
                    mode = "系统代理" if use_env_proxy else "直连"
                    errors.append(f"{mode}/{endpoint}: {type(exc).__name__}: {exc}")
                    if attempt < 2:
                        time.sleep(0.8 * (attempt + 1))
            else:
                continue
            break
        else:
            continue
        break
    else:
        return None, "东方财富 HTTP 源失败: " + " | ".join(errors[-4:])

    try:
        data = (payload.get("data") or {})
        klines = data.get("klines") or []

        records = []
        for row in klines:
            parts = row.split(",")
            if len(parts) < 6:
                continue
            records.append({
                "date": parts[0],
                "open": float(parts[1]),
                "close": float(parts[2]),
                "high": float(parts[3]),
                "low": float(parts[4]),
                "volume": float(parts[5]),
                "amount": float(parts[6]) if len(parts) > 6 and parts[6] not in {"", "-"} else None,
                "amplitude_pct": float(parts[7]) if len(parts) > 7 and parts[7] not in {"", "-"} else None,
                "change_pct": float(parts[8]) if len(parts) > 8 and parts[8] not in {"", "-"} else None,
                "change": float(parts[9]) if len(parts) > 9 and parts[9] not in {"", "-"} else None,
                "turnover_pct": float(parts[10]) if len(parts) > 10 and parts[10] not in {"", "-"} else None,
            })

        if not records:
            return None, "东方财富 HTTP 源返回内容无法解析"

        result = _process_raw_dataframe(pd.DataFrame(records), ticker, start, end, interval)
        result.setdefault("metadata", {})["source"] = "eastmoney_http"
        result["metadata"]["source_name"] = "东方财富公开K线接口"
        result["metadata"]["source_url"] = resp.url
        result["metadata"]["proxy_mode"] = "system_proxy" if use_env_proxy else "direct"
        return result, None
    except Exception as exc:
        return None, f"东方财富 HTTP 源解析失败: {type(exc).__name__}: {exc}"


def _fetch_via_sohu_hq(ticker: str, start: str, end: str, interval: str) -> tuple[Optional[dict], Optional[str]]:
    """Fetch A-share historical K lines from Sohu's public hisHq endpoint."""
    if requests is None:
        return None, "requests 未安装"
    if not _is_a_share(ticker):
        return None, "非 A 股代码，跳过搜狐历史行情源"
    if interval != "1d":
        return None, f"搜狐历史行情源不支持周期 {interval}"

    symbol = ticker.upper().strip().replace(".SS", "").replace(".SH", "").replace(".SZ", "")
    params = {
        "code": f"cn_{symbol}",
        "start": start.replace("-", ""),
        "end": end.replace("-", ""),
        "stat": "1",
        "order": "D",
        "period": "d",
        "callback": "historySearchHandler",
        "rt": "jsonp",
    }
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
        ),
        "Accept": "text/javascript,application/javascript,text/plain,*/*",
        "Referer": "https://q.stock.sohu.com/",
    }

    errors = []
    try:
        payload = None
        resp = None
        used_env_proxy = False
        for use_env_proxy in (False, True):
            try:
                resp = _requests_get(
                    "https://q.stock.sohu.com/hisHq",
                    use_env_proxy=use_env_proxy,
                    params=params,
                    timeout=12,
                    headers=headers,
                )
                resp.raise_for_status()
                text = resp.text.strip()
                prefix = "historySearchHandler("
                if text.startswith(prefix) and text.endswith(")"):
                    text = text[len(prefix):-1]
                payload = json.loads(text)
                used_env_proxy = use_env_proxy
                break
            except Exception as exc:
                mode = "系统代理" if use_env_proxy else "直连"
                errors.append(f"{mode}: {type(exc).__name__}: {exc}")

        if payload is None:
            return None, "搜狐历史行情源失败: " + " | ".join(errors)
        if not payload or payload[0].get("status") != 0:
            return None, f"搜狐历史行情源无数据: {payload}"

        rows = payload[0].get("hq") or []
        records = []
        for row in rows:
            if len(row) < 9:
                continue
            records.append({
                "date": row[0],
                "open": float(row[1]),
                "close": float(row[2]),
                "change": float(str(row[3]).replace("%", "")),
                "change_pct": float(str(row[4]).replace("%", "")),
                "low": float(row[5]),
                "high": float(row[6]),
                "volume": float(row[7]),
                "amount": float(row[8]),
                "turnover_pct": float(str(row[9]).replace("%", "")) if len(row) > 9 else None,
            })

        if not records:
            return None, "搜狐历史行情源返回内容无法解析"

        df = pd.DataFrame(records).sort_values("date")
        result = _process_raw_dataframe(df, ticker, start, end, interval)
        result.setdefault("metadata", {})["source"] = "sohu_his_hq"
        result["metadata"]["source_name"] = "搜狐历史行情接口"
        result["metadata"]["source_url"] = resp.url if resp is not None else ""
        result["metadata"]["proxy_mode"] = "system_proxy" if used_env_proxy else "direct"
        return result, None
    except Exception as exc:
        return None, f"搜狐历史行情源解析失败: {type(exc).__name__}: {exc}"


def _fetch_via_akshare(ticker: str, start: str, end: str, interval: str) -> tuple[Optional[dict], Optional[str]]:
    if ak is None:
        return None, "akshare 未安装"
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
            return None, "akshare 返回空数据或缺少 close 列"

        result = _process_raw_dataframe(df, ticker, start, end, interval)
        result.setdefault("metadata", {})["source"] = "akshare"
        result["metadata"]["source_name"] = "akshare/东方财富"
        return result, None
    except Exception as exc:
        return None, f"akshare 源失败: {type(exc).__name__}: {exc}"


def _fetch_via_yfinance(ticker: str, start: str, end: str, interval: str) -> tuple[Optional[dict], Optional[str]]:
    if yf is None:
        return None, "yfinance 未安装"
    last_error = None
    for attempt in range(2):
        try:
            tk = yf.Ticker(ticker)
            df: pd.DataFrame = tk.history(start=start, end=end, interval=interval, auto_adjust=True)
            if df.empty:
                last_error = "yfinance 返回空数据"
                if attempt < 1:
                    time.sleep(3)
                    continue
                return None, last_error
            result = _process_raw_dataframe(df, ticker, start, end, interval)
            result.setdefault("metadata", {})["source"] = "yfinance"
            result["metadata"]["source_name"] = "Yahoo Finance"
            return result, None
        except Exception as exc:
            last_error = f"yfinance 源失败: {type(exc).__name__}: {exc}"
            if attempt < 1:
                time.sleep(3)
    return None, last_error


def _fetch_via_yahoo_chart(ticker: str, start: str, end: str, interval: str) -> tuple[Optional[dict], Optional[str]]:
    """Fetch international OHLCV directly from Yahoo's public Chart JSON API."""
    if requests is None:
        return None, "requests 未安装"
    interval_map = {"1d": "1d", "5d": "5d", "1wk": "1wk", "1mo": "1mo", "3mo": "3mo"}
    yahoo_interval = interval_map.get(interval)
    if not yahoo_interval:
        return None, f"Yahoo Chart 不支持周期 {interval}"

    try:
        start_ts = int(datetime.strptime(start, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
        # Yahoo 的 period2 是开区间；增加一天保证 end_date 当日可返回。
        end_ts = int(
            (datetime.strptime(end, "%Y-%m-%d").replace(tzinfo=timezone.utc) + timedelta(days=1)).timestamp()
        )
    except ValueError as exc:
        return None, f"Yahoo Chart 日期无效: {exc}"

    from urllib.parse import quote

    endpoint = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(ticker, safe='')}"
    params = {
        "period1": start_ts,
        "period2": end_ts,
        "interval": yahoo_interval,
        "events": "history",
    }
    headers = {
        "Accept": "application/json,text/plain,*/*",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 Chrome/126.0 Safari/537.36"
        ),
    }
    errors = []
    for use_env_proxy in (False, True):
        try:
            response = _requests_get(
                endpoint,
                use_env_proxy=use_env_proxy,
                params=params,
                timeout=12,
                headers=headers,
            )
            response.raise_for_status()
            chart = response.json().get("chart") or {}
            if chart.get("error"):
                return None, f"Yahoo Chart 返回错误: {chart['error']}"
            result_rows = chart.get("result") or []
            if not result_rows:
                return None, "Yahoo Chart 返回空数据"
            result = result_rows[0]
            timestamps = result.get("timestamp") or []
            quote_rows = ((result.get("indicators") or {}).get("quote") or [{}])[0]
            records = []
            for index, timestamp in enumerate(timestamps):
                try:
                    close = quote_rows.get("close", [])[index]
                    if close is None:
                        continue
                    records.append({
                        # Yahoo 时间戳是 UTC；显式使用 UTC，避免在亚洲时区把
                        # 美股收盘时间错误平移到下一个自然日。
                        "date": datetime.fromtimestamp(int(timestamp), timezone.utc).strftime("%Y-%m-%d"),
                        "open": quote_rows.get("open", [])[index],
                        "high": quote_rows.get("high", [])[index],
                        "low": quote_rows.get("low", [])[index],
                        "close": close,
                        "volume": quote_rows.get("volume", [])[index],
                    })
                except (IndexError, TypeError, ValueError):
                    continue
            if not records:
                return None, "Yahoo Chart 内容无法解析"
            payload = _process_raw_dataframe(pd.DataFrame(records), ticker, start, end, interval)
            payload.setdefault("metadata", {})["source"] = "yahoo_chart"
            payload["metadata"]["source_name"] = "Yahoo Finance Chart API"
            payload["metadata"]["source_url"] = response.url
            payload["metadata"]["proxy_mode"] = "system_proxy" if use_env_proxy else "direct"
            return payload, None
        except Exception as exc:
            mode = "系统代理" if use_env_proxy else "直连"
            errors.append(f"{mode}: {type(exc).__name__}: {exc}")
    return None, "Yahoo Chart 失败: " + " | ".join(errors)


# ============================================================
# 数据处理
# ============================================================

def _process_raw_dataframe(df: pd.DataFrame, ticker: str, start: str, end: str, interval: str) -> dict:
    lower_cols = {str(c).lower().replace(" ", "_") for c in df.columns}
    df = df.reset_index(drop=("date" in lower_cols or "datetime" in lower_cols))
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
            "source": "unknown",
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
    source_errors: list[str] = []
    if _is_a_share(t):
        result, err = _fetch_via_eastmoney_http(t, s, e, itv)
        if err:
            source_errors.append(err)
        if result is None:
            result, err = _fetch_via_sohu_hq(t, s, e, itv)
            if err:
                source_errors.append(err)
        if result is None:
            result, err = _fetch_via_akshare(t, s, e, itv)
            if err:
                source_errors.append(err)
    elif _is_hk_stock(t):
        result, err = _fetch_via_akshare(t, s, e, itv)
        if err:
            source_errors.append(err)
        if result is None:
            result, err = _fetch_via_yfinance(t, s, e, itv)
            if err:
                source_errors.append(err)
    else:
        result, err = _fetch_via_yahoo_chart(t, s, e, itv)
        if err:
            source_errors.append(err)
        if result is None:
            result, err = _fetch_via_yfinance(t, s, e, itv)
            if err:
                source_errors.append(err)
        if result is None:
            result, err = _fetch_via_akshare(t, s, e, itv)
            if err:
                source_errors.append(err)

    if result is not None:
        result.setdefault("metadata", {})["source_errors"] = source_errors
        _save_cache(t, s, e, itv, result)
        return result

    # 3. 降级为演示数据（仅在 Web UI 模式下）
    demo = _generate_demo_data(t, s, e)
    demo["_demo"] = True
    demo.setdefault("metadata", {})["is_demo"] = True
    demo.setdefault("metadata", {})["source"] = "demo"
    demo.setdefault("metadata", {})["warning"] = "演示数据：真实金融数据源不可用时自动生成，不代表真实行情。"
    demo.setdefault("metadata", {})["source_errors"] = source_errors
    if source_errors:
        demo["error"] = "真实金融数据源不可用: " + " | ".join(source_errors)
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
