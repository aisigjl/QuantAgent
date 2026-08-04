"""
选股策略服务 (Screener Service)
------------------------------
实现三倍成交量筛选 + 缩量阳线突破筛选的核心逻辑。
不依赖 LLM，纯规则引擎，确定性强。

策略说明:
  Panel 1 — 三倍成交量个股:
    当日成交量 >= X日均量 × 倍数（默认3倍，X默认20天）

  Panel 2 — 缩量阳线突破:
    在过去20个交易日内出现过三倍量的个股中，
    寻找三倍量日后出现的"缩量阳线突破"信号:
    - 收盘价 > 三倍量日收盘价
    - 成交量 < 三倍量日成交量 × 阈值%（默认50%）
"""

import concurrent.futures
import csv
import io
import os
from datetime import datetime, timedelta
from typing import Any

from skills.data_fetcher import fetch_historical_data

# ============================================================
# 选股池 — 覆盖主要行业的流动性好的 A 股
# ============================================================

SCREENER_WATCHLIST: list[tuple[str, str, str]] = [
    # 白酒/消费
    ("sh600519", "贵州茅台", "白酒"),
    ("sz000858", "五粮液", "白酒"),
    ("sh600809", "山西汾酒", "白酒"),
    ("sz000568", "泸州老窖", "白酒"),
    ("sz002304", "洋河股份", "白酒"),
    # 新能源
    ("sz300750", "宁德时代", "新能源"),
    ("sz002594", "比亚迪", "新能源车"),
    ("sz300274", "阳光电源", "光伏"),
    ("sh601012", "隆基绿能", "光伏"),
    ("sz300014", "亿纬锂能", "锂电池"),
    # 银行/金融
    ("sh601398", "工商银行", "银行"),
    ("sh600036", "招商银行", "银行"),
    ("sh601318", "中国平安", "保险"),
    ("sz300059", "东方财富", "券商"),
    ("sh600030", "中信证券", "券商"),
    # 芯片/半导体
    ("sh688981", "中芯国际", "芯片"),
    ("sz002371", "北方华创", "芯片"),
    ("sz603986", "兆易创新", "芯片"),
    ("sz002049", "紫光国微", "芯片"),
    # 家电
    ("sz000651", "格力电器", "家电"),
    ("sz000333", "美的集团", "家电"),
    ("sh600690", "海尔智家", "家电"),
    # 医药
    ("sh600276", "恒瑞医药", "医药"),
    ("sz300760", "迈瑞医疗", "医疗器械"),
    ("sz300015", "爱尔眼科", "医疗服务"),
    ("sz002007", "华兰生物", "生物制品"),
    # 有色/资源
    ("sh601899", "紫金矿业", "有色"),
    ("sz002460", "赣锋锂业", "锂矿"),
    ("sh600547", "山东黄金", "黄金"),
    # AI / 科技
    ("sz002230", "科大讯飞", "AI"),
    ("sz300033", "同花顺", "金融科技"),
    ("sh603019", "中科曙光", "算力"),
    # 电力
    ("sh600900", "长江电力", "电力"),
    ("sh601985", "中国核电", "核电"),
    # 消费电子
    ("sz002475", "立讯精密", "消费电子"),
    ("sh600745", "闻泰科技", "消费电子"),
    # 石油/化工
    ("sh601857", "中国石油", "石油"),
    ("sh600028", "中国石化", "石油"),
    ("sz000301", "东方盛虹", "化工"),
    # 通信
    ("sz000063", "中兴通讯", "通信"),
    ("sh600941", "中国移动", "通信"),
    # 建材/地产
    ("sh600585", "海螺水泥", "建材"),
    ("sz000002", "万科A", "地产"),
    ("sh600048", "保利发展", "地产"),
    # 汽车
    ("sh601238", "广汽集团", "汽车"),
    ("sz000625", "长安汽车", "汽车"),
    # 军工
    ("sh600760", "中航沈飞", "军工"),
    ("sz002013", "中航机电", "军工"),
    # 农业
    ("sz002714", "牧原股份", "养殖"),
    ("sz300498", "温氏股份", "养殖"),
]


def _code_to_ticker(sina_code: str) -> str:
    """将新浪代码 (sh600519) 转为通用 ticker (600519)"""
    if sina_code.startswith(("sh", "sz", "SH", "SZ")):
        return sina_code[2:]
    return sina_code


def _sina_to_eastmoney_ticker(sina_code: str) -> str:
    """将新浪代码转为东方财富格式 (如 600519.SH 或不带后缀)"""
    code = sina_code[2:] if sina_code.startswith(("sh", "sz", "SH", "SZ")) else sina_code
    prefix = sina_code[:2].lower()
    if prefix == "sh":
        return f"{code}.SH"
    elif prefix == "sz":
        return f"{code}.SZ"
    return code


# ============================================================
# 全 A 股列表（动态获取 + 本地缓存）
# ============================================================

_A_SHARE_LIST_CACHE: list[tuple[str, str, str]] | None = None
_A_SHARE_LIST_CACHE_TIME: datetime | None = None
_A_SHARE_LIST_CACHE_TTL = 24 * 3600  # 24 小时


def get_a_share_list(force_refresh: bool = False) -> list[tuple[str, str, str]]:
    """
    获取全 A 股列表（代码, 名称, 行业）。
    优先使用 24 小时本地缓存，过期后通过 akshare 动态获取。
    akshare 不可用时回退到内置精选池。

    Returns:
        [(code, name, sector), ...]  code 为 6 位数字字符串
    """
    global _A_SHARE_LIST_CACHE, _A_SHARE_LIST_CACHE_TIME

    now = datetime.now()
    if (
        not force_refresh
        and _A_SHARE_LIST_CACHE is not None
        and _A_SHARE_LIST_CACHE_TIME is not None
        and (now - _A_SHARE_LIST_CACHE_TIME).total_seconds() < _A_SHARE_LIST_CACHE_TTL
    ):
        return _A_SHARE_LIST_CACHE

    # 尝试从本地 JSON 缓存加载
    from pathlib import Path
    cache_file = Path(__file__).resolve().parent.parent.parent / "data" / "a_share_list.json"
    if not force_refresh and cache_file.exists():
        try:
            import json
            with open(cache_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            cached_at = data.get("cached_at", "")
            if cached_at:
                cache_time = datetime.fromisoformat(cached_at)
                if (now - cache_time).total_seconds() < _A_SHARE_LIST_CACHE_TTL:
                    stocks = [(s[0], s[1], s[2]) for s in data.get("stocks", [])]
                    if stocks:
                        _A_SHARE_LIST_CACHE = stocks
                        _A_SHARE_LIST_CACHE_TIME = cache_time
                        return stocks
        except Exception:
            pass

    # 动态获取：优先直连东方财富 HTTP（绕过代理问题），失败再试 akshare
    stocks = _fetch_a_share_list_direct()
    if stocks is None:
        stocks = _fetch_a_share_list_from_akshare()
    if stocks:
        _A_SHARE_LIST_CACHE = stocks
        _A_SHARE_LIST_CACHE_TIME = now
        # 持久化到本地
        try:
            import json
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "stocks": [list(s) for s in stocks],
                "cached_at": now.isoformat(timespec="seconds"),
                "count": len(stocks),
            }
            cache_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
        return stocks

    # 回退到内置精选池
    return list(SCREENER_WATCHLIST)


def _requests_get(url: str, *, use_env_proxy: bool, **kwargs):
    """与 data_fetcher._requests_get 完全一致的代理控制逻辑。每次调用新建 Session。"""
    import requests as _requests
    session = _requests.Session()
    session.trust_env = use_env_proxy
    try:
        return session.get(url, **kwargs)
    finally:
        session.close()


def _fetch_a_share_list_direct() -> list[tuple[str, str, str]] | None:
    """
    直连东方财富 HTTP API 获取全 A 股列表。
    完全复用 data_fetcher 已验证的代理/重试策略：
      - 每次请求新建 Session（避免连接复用导致的 RemoteDisconnected）
      - 先直连，再系统代理
      - 同时尝试 HTTPS / HTTP 两个 endpoint
      - 每页最多重试 3 次，指数退避
    返回 [(code, name, sector), ...] 或 None。
    """
    import json
    import time as _time

    try:
        import requests as _requests
    except ImportError:
        return None

    # 通用参数
    base_params = {
        "po": "1", "np": "1", "fltt": "2", "invt": "2", "fid": "f3",
        "fs": "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23",
        "fields": "f12,f14",
        "pz": "100",
    }
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
        ),
        "Accept": "application/json,text/plain,*/*",
        "Referer": "https://quote.eastmoney.com/",
    }
    endpoints = [
        "https://push2.eastmoney.com/api/qt/clist/get",
        "http://push2.eastmoney.com/api/qt/clist/get",
        "https://push2his.eastmoney.com/api/qt/clist/get",
        "http://push2his.eastmoney.com/api/qt/clist/get",
    ]

    all_items: list = []
    total = 0
    total_pages = 0

    # ---- 第一页：确定 total 和总页数 ----
    for use_env_proxy in (False, True):
        for endpoint in endpoints:
            for attempt in range(3):
                try:
                    resp = _requests_get(
                        endpoint,
                        use_env_proxy=use_env_proxy,
                        params={**base_params, "pn": "1"},
                        timeout=12,
                        headers=headers,
                    )
                    resp.raise_for_status()
                    payload = resp.json()
                    data = payload.get("data") or {}
                    total = int(data.get("total", 0))
                    if total == 0:
                        continue
                    all_items = list(data.get("diff") or [])
                    total_pages = (total + 99) // 100
                    break
                except Exception as exc:
                    if attempt < 2:
                        _time.sleep(0.8 * (attempt + 1))
            else:
                continue
            break
        else:
            continue
        break
    else:
        print("[ScreenerService] 获取股票列表第一页失败（所有端点/代理模式均已尝试）")
        return None

    # ---- 剩余页 ----
    for page in range(2, total_pages + 1):
        page_ok = False
        for use_env_proxy in (False, True):
            for endpoint in endpoints:
                for attempt in range(2):
                    try:
                        resp = _requests_get(
                            endpoint,
                            use_env_proxy=use_env_proxy,
                            params={**base_params, "pn": str(page)},
                            timeout=10,
                            headers=headers,
                        )
                        resp.raise_for_status()
                        pg_items = (resp.json().get("data") or {}).get("diff") or []
                        all_items.extend(pg_items)
                        page_ok = True
                        break
                    except Exception:
                        if attempt < 1:
                            _time.sleep(0.5)
                if page_ok:
                    break
            if page_ok:
                break
        # 页间短暂停顿，避免触发限流
        _time.sleep(0.2)

    if not all_items:
        return None

    # ---- 解析 ----
    stocks = []
    for item in all_items:
        code = str(item.get("f12", "")).strip()
        name = str(item.get("f14", "")).strip()
        if not code or len(code) != 6 or not code.isdigit():
            continue
        if "ST" in name or "退" in name:
            continue
        stocks.append((code, name, ""))

    if stocks:
        print(f"[ScreenerService] ✅ 获取到 {len(stocks)} 只 A 股 "
              f"(API total={total}, {total_pages} 页)")
        return stocks

    return None


def _fetch_a_share_list_from_akshare() -> list[tuple[str, str, str]] | None:
    """通过 akshare 获取全 A 股实时行情列表"""
    try:
        import akshare as ak
        df = ak.stock_zh_a_spot_em()
        if df is None or df.empty:
            return None

        stocks = []
        for _, row in df.iterrows():
            code = str(row.get("代码", "")).strip()
            name = str(row.get("名称", "")).strip()
            if not code or len(code) != 6 or not code.isdigit():
                continue
            # 过滤掉 ST、*ST、退市等
            if any(kw in name for kw in ("ST", "退", "N", "C")):
                # N/C 新股次新股也跳过（数据不足）
                if "ST" in name or "退" in name:
                    continue
            stocks.append((code, name, ""))

        if stocks:
            return stocks
    except ImportError:
        pass
    except Exception as e:
        print(f"[ScreenerService] akshare 获取股票列表失败: {e}")

    return None


def _prefilter_by_volume(
    stocks: list[tuple[str, str, str]],
    avg_days: int,
    volume_multiplier: float,
) -> list[tuple[str, str, str]]:
    """
    利用 Sina 实时行情批量获取当日成交量，做粗筛：
    保留当日成交额/成交量较高的股票，大幅减少后续历史数据请求量。

    阈值：保留成交额 > 全市场中位数 × 0.25 的股票（宽松）。
    至少保留 500 只，最多 3000 只。
    """
    if len(stocks) <= 100:
        return stocks

    import urllib.request as _urllib
    import time as _time

    code_vol_map: dict[str, float] = {}
    code_amount_map: dict[str, float] = {}
    batch_size = 80

    print(f"[ScreenerService] 预过滤: 通过 Sina API 获取 {len(stocks)} 只股票的实时成交量...")

    for b in range(0, len(stocks), batch_size):
        batch = stocks[b:b + batch_size]
        # Build Sina codes (need sh/sz prefix)
        sina_codes = []
        code_map = {}
        for code, name, sector in batch:
            if code.startswith(('600', '601', '603', '605', '688', '689')):
                sc = f'sh{code}'
            else:
                sc = f'sz{code}'
            sina_codes.append(sc)
            code_map[sc] = code

        try:
            url = f'https://hq.sinajs.cn/list={",".join(sina_codes)}'
            req = _urllib.Request(url, headers={'Referer': 'https://finance.sina.com.cn'})
            resp = _urllib.urlopen(req, timeout=10)
            text = resp.read().decode('gbk', errors='replace')

            for line in text.strip().split('\n'):
                if 'hq_str_' not in line:
                    continue
                parts = line.split('=\"')
                if len(parts) < 2:
                    continue
                sc = parts[0].replace('var hq_str_', '').strip()
                data = parts[1].rstrip(';').strip('\"')
                if not data or len(data) < 10:
                    continue
                fields = data.split(',')
                if len(fields) < 10:
                    continue
                try:
                    vol = float(fields[8]) if fields[8] else 0
                    amt = float(fields[9]) if fields[9] else 0
                except (ValueError, TypeError):
                    continue
                code = code_map.get(sc, '')
                if code:
                    code_vol_map[code] = vol
                    code_amount_map[code] = amt
        except Exception:
            pass
        _time.sleep(0.15)

    if len(code_amount_map) < 100:
        print("[ScreenerService] 预过滤: Sina 数据不足，使用全量")
        return stocks

    # Use amount (成交额) for filtering — more stable than volume
    amounts = sorted([v for v in code_amount_map.values() if v > 0])
    if len(amounts) < 100:
        return stocks

    median_amount = amounts[len(amounts) // 2]
    cutoff = median_amount * 0.25  # loose threshold

    filtered = [
        (code, name, sector)
        for code, name, sector in stocks
        if code_amount_map.get(code, 0) >= cutoff
    ]

    # Cap at 3000 and floor at 500
    if len(filtered) > 3000:
        # Keep top 3000 by amount
        top_codes = set(
            sorted(code_amount_map, key=code_amount_map.get, reverse=True)[:3000]
        )
        filtered = [(c, n, s) for c, n, s in stocks if c in top_codes]
    elif len(filtered) < 500:
        print(f"[ScreenerService] 预过滤结果太少 ({len(filtered)})，使用全量")
        return stocks

    print(f"[ScreenerService] 预过滤: {len(stocks)} → {len(filtered)} 只 "
          f"(成交额阈值: {cutoff/1e4:.0f}万, median={median_amount/1e4:.0f}万)")
    return filtered


# ============================================================
# 筛选核心算法
# ============================================================

def _compute_rolling_avg(data: list[dict], window: int) -> list[float]:
    """计算滚动成交量均值序列，前 window-1 个值为 nan"""
    import math
    result = []
    for i in range(len(data)):
        if i < window - 1:
            result.append(float("nan"))
        else:
            window_slice = data[i - window + 1 : i + 1]
            avg = sum(d.get("volume", 0) for d in window_slice) / window
            result.append(avg)
    return result


def _check_triple_volume(
    data: list[dict],
    volume_multiplier: float,
    avg_days: int,
    check_idx: int | None = None,
) -> dict | None:
    """
    检查某一天是否出现三倍成交量。

    Args:
        data: K线数据列表 (按日期升序)
        volume_multiplier: 成交量倍数阈值
        avg_days: 均量计算天数
        check_idx: 要检查的索引，默认为最后一天（当天）

    Returns:
        三倍量信息 dict，不满足时返回 None
    """
    if check_idx is None:
        check_idx = len(data) - 1

    if check_idx < avg_days:
        return None

    # 计算前 avg_days 天的均量（不含 check_idx 当天）
    prev_volumes = [data[i].get("volume", 0) for i in range(check_idx - avg_days, check_idx)]
    avg_vol = sum(prev_volumes) / avg_days
    today_vol = data[check_idx].get("volume", 0)

    if avg_vol <= 0:
        return None

    ratio = today_vol / avg_vol
    if ratio >= volume_multiplier:
        return {
            "date": data[check_idx].get("date", ""),
            "close": data[check_idx].get("close", 0),
            "volume": today_vol,
            "avg_volume": round(avg_vol, 0),
            "ratio": round(ratio, 2),
            "idx": check_idx,
        }
    return None


def _check_shrinking_volume_breakout(
    data: list[dict],
    volume_multiplier: float,
    avg_days: int,
    volume_threshold_pct: float,
    lookback_days: int = 20,
) -> list[dict]:
    """
    扫描过去 lookback_days 个交易日，寻找"缩量阳线突破"信号。

    对于每个三倍量日 N (在过去 lookback_days 天内)，
    检查后续每一天 N+i 是否满足:
      - close[N+i] > close[N]
      - volume[N+i] < volume[N] * volume_threshold_pct / 100

    Returns:
        所有满足条件的信号列表，按日期倒序排列
    """
    if len(data) < avg_days + 2:
        return []

    signals = []
    last_idx = len(data) - 1
    scan_start = max(avg_days, last_idx - lookback_days)

    for n in range(scan_start, last_idx):  # N 不能是最后一天（当天）
        triple_info = _check_triple_volume(data, volume_multiplier, avg_days, check_idx=n)
        if triple_info is None:
            continue

        n_close = triple_info["close"]
        n_volume = triple_info["volume"]
        vol_threshold = n_volume * volume_threshold_pct / 100.0

        for i_offset in range(1, last_idx - n + 1):
            ni = n + i_offset
            ni_close = data[ni].get("close", 0)
            ni_volume = data[ni].get("volume", 0)

            if ni_close > n_close and ni_volume < vol_threshold:
                price_change_pct = round((ni_close - n_close) / n_close * 100, 2)
                signals.append({
                    "triple_vol_date": triple_info["date"],
                    "triple_vol_close": n_close,
                    "triple_vol_volume": n_volume,
                    "triple_vol_ratio": triple_info["ratio"],
                    "breakout_date": data[ni].get("date", ""),
                    "breakout_close": ni_close,
                    "breakout_volume": ni_volume,
                    "volume_pct_of_n": round(ni_volume / n_volume * 100, 1) if n_volume > 0 else 0,
                    "price_change_from_n_pct": price_change_pct,
                    "n_idx": n,
                    "ni_idx": ni,
                })

    # 按 breakout_date 倒序排列
    signals.sort(key=lambda s: s["breakout_date"], reverse=True)
    return signals


# ============================================================
# 主筛选入口
# ============================================================

def run_screener(
    volume_multiplier: float = 3.0,
    avg_days: int = 20,
    volume_threshold_pct: float = 50.0,
    watchlist: list[tuple[str, str, str]] | None = None,
    use_full_market: bool = True,
    prefilter: bool = True,
    max_workers: int = 12,
    progress_callback=None,
) -> dict:
    """
    执行完整选股筛选。

    Args:
        volume_multiplier: 成交量倍数阈值（默认 3.0）
        avg_days: 均量计算天数 X（默认 20）
        volume_threshold_pct: 缩量阈值百分比（默认 50%）
        watchlist: 指定股票列表（为 None 时自动获取全市场或精选池）
        use_full_market: watchlist 为 None 时，是否使用全 A 股市场（默认 True）
        prefilter: 全市场模式下是否预过滤低成交量股票（默认 True，大幅减少 API 调用）
        max_workers: 并行获取数据的线程数
        progress_callback: 可选进度回调 fn(current, total, stock_name)

    Returns:
        {
            "panel1": [...],   # 三倍成交量个股
            "panel2": [...],   # 缩量阳线突破个股
            "errors": [...],   # 获取失败的股票
            "params": {...},   # 使用的参数
            "scanned_count": int,
        }
    """
    if watchlist is not None:
        stocks = watchlist
        was_prefiltered = False
    elif use_full_market:
        all_stocks = get_a_share_list()
        if prefilter and len(all_stocks) > 100:
            stocks = _prefilter_by_volume(all_stocks, avg_days, volume_multiplier)
            was_prefiltered = len(stocks) < len(all_stocks)
        else:
            stocks = all_stocks
            was_prefiltered = False
    else:
        stocks = list(SCREENER_WATCHLIST)
        was_prefiltered = False

    today_str = datetime.now().strftime("%Y-%m-%d")
    # 获取足够的历史数据: 均量天数 + 回看天数 + 缓冲
    lookback_start = (datetime.now() - timedelta(days=avg_days + 60)).strftime("%Y-%m-%d")

    panel1_results: list[dict] = []
    panel2_results: list[dict] = []
    errors: list[dict] = []

    total = len(stocks)

    def _process_one(stock_info: tuple[str, str, str]) -> dict | None:
        code, name, sector = stock_info
        ticker = _code_to_ticker(code)

        try:
            raw = fetch_historical_data(ticker, lookback_start, today_str)
        except Exception as exc:
            return {"code": code, "name": name, "sector": sector, "error": str(exc)}

        if not raw.get("success"):
            return {
                "code": code,
                "name": name,
                "sector": sector,
                "error": raw.get("error", "数据获取失败"),
            }

        if raw.get("_demo") or raw.get("metadata", {}).get("is_demo"):
            return {
                "code": code,
                "name": name,
                "sector": sector,
                "error": "演示数据，跳过",
            }

        data = raw.get("data", [])
        if len(data) < avg_days + 2:
            return {
                "code": code,
                "name": name,
                "sector": sector,
                "error": f"数据不足（仅{len(data)}条）",
            }

        # ---- Panel 1: 三倍成交量 ----
        triple_today = _check_triple_volume(data, volume_multiplier, avg_days)
        p1 = None
        if triple_today is not None:
            last_close = data[-1].get("close", 0)
            prev_close = data[-2].get("close", 0) if len(data) >= 2 else last_close
            change_pct = (
                round((last_close - prev_close) / prev_close * 100, 2)
                if prev_close and prev_close != 0
                else 0
            )
            p1 = {
                "code": code,
                "name": name,
                "sector": sector,
                "date": triple_today["date"],
                "close": round(triple_today["close"], 2),
                "volume": triple_today["volume"],
                "avg_volume": triple_today["avg_volume"],
                "volume_ratio": triple_today["ratio"],
                "change_pct": change_pct,
            }

        # ---- Panel 2: 缩量阳线突破 ----
        p2_signals = _check_shrinking_volume_breakout(
            data, volume_multiplier, avg_days, volume_threshold_pct
        )
        p2_list = []
        for sig in p2_signals:
            p2_list.append({
                "code": code,
                "name": name,
                "sector": sector,
                **sig,
            })

        return {"p1": p1, "p2": p2_list}

    # 并行执行
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_map = {
            executor.submit(_process_one, stock): stock for stock in stocks
        }
        completed = 0
        for future in concurrent.futures.as_completed(future_map):
            completed += 1
            stock = future_map[future]
            stock_name = stock[1]
            try:
                result = future.result()
            except Exception as exc:
                errors.append({
                    "code": stock[0],
                    "name": stock[1],
                    "sector": stock[2],
                    "error": str(exc),
                })
                if progress_callback:
                    progress_callback(completed, total, stock_name)
                continue

            if result is None:
                if progress_callback:
                    progress_callback(completed, total, stock_name)
                continue

            if "error" in result:
                errors.append(result)
            else:
                if result.get("p1"):
                    panel1_results.append(result["p1"])
                if result.get("p2"):
                    panel2_results.extend(result["p2"])

            if progress_callback:
                progress_callback(completed, total, stock_name)

    # Panel 1 按量比降序排列
    panel1_results.sort(key=lambda r: r["volume_ratio"], reverse=True)
    # Panel 2 按突破日期倒序排列
    panel2_results.sort(key=lambda r: r["breakout_date"], reverse=True)

    return {
        "panel1": panel1_results,
        "panel2": panel2_results,
        "errors": errors,
        "params": {
            "volume_multiplier": volume_multiplier,
            "avg_days": avg_days,
            "volume_threshold_pct": volume_threshold_pct,
            "use_full_market": use_full_market,
            "prefiltered": was_prefiltered,
        },
        "scanned_count": total,
        "full_market_count": len(stocks),
        "success_count": total - len([e for e in errors if "演示数据" not in str(e.get("error", ""))]),
    }


# ============================================================
# CSV 导出
# ============================================================

def export_panel1_csv(results: list[dict]) -> str:
    """将 Panel 1 结果导出为 CSV 字符串"""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "股票代码", "股票名称", "行业", "日期",
        "收盘价", "当日成交量", "均量(X日)", "量比", "涨跌幅(%)",
    ])
    for r in results:
        writer.writerow([
            r.get("code", ""),
            r.get("name", ""),
            r.get("sector", ""),
            r.get("date", ""),
            r.get("close", ""),
            r.get("volume", ""),
            r.get("avg_volume", ""),
            r.get("volume_ratio", ""),
            r.get("change_pct", ""),
        ])
    return output.getvalue()


def export_panel2_csv(results: list[dict]) -> str:
    """将 Panel 2 结果导出为 CSV 字符串"""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "股票代码", "股票名称", "行业",
        "三倍量日期", "三倍量日收盘价", "三倍量日成交量", "三倍量日量比",
        "突破日期", "突破日收盘价", "突破日成交量",
        "缩量比例(%N)", "突破涨幅(%vs N)",
    ])
    for r in results:
        writer.writerow([
            r.get("code", ""),
            r.get("name", ""),
            r.get("sector", ""),
            r.get("triple_vol_date", ""),
            r.get("triple_vol_close", ""),
            r.get("triple_vol_volume", ""),
            r.get("triple_vol_ratio", ""),
            r.get("breakout_date", ""),
            r.get("breakout_close", ""),
            r.get("breakout_volume", ""),
            r.get("volume_pct_of_n", ""),
            r.get("price_change_from_n_pct", ""),
        ])
    return output.getvalue()


def write_csv_file(content: str, filename: str) -> str:
    """将 CSV 内容写入 data/ 目录下的文件，返回文件路径"""
    from pathlib import Path
    data_dir = Path(__file__).resolve().parent.parent.parent / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    filepath = data_dir / filename
    filepath.write_text(content, encoding="utf-8-sig")  # UTF-8 BOM for Excel
    return str(filepath)
