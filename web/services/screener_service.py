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


def _dedupe_stocks(stocks: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    """按代码去重，保留首次出现顺序。兼容 sh600519 和 600519 双格式。"""
    seen: set[str] = set()
    out = []
    for code, name, sector in stocks:
        key = _code_to_ticker(code)
        if key in seen:
            continue
        seen.add(key)
        out.append((code, name, sector))
    return out


def _fetch_names_via_sina(stocks: list[tuple[str, str, str]]) -> dict[str, str]:
    """通过 Sina 实时行情批量获取股票名称。返回 {code: name}。"""
    import urllib.request as _urllib
    import time as _time

    name_map: dict[str, str] = {}
    batch_size = 80

    for b in range(0, len(stocks), batch_size):
        batch = stocks[b:b + batch_size]
        sina_codes = []
        code_map = {}
        for code, name, sector in batch:
            c = _code_to_ticker(code)
            if c.startswith(("600", "601", "603", "605", "688", "689")):
                sc = f"sh{c}"
            else:
                sc = f"sz{c}"
            sina_codes.append(sc)
            code_map[sc] = c

        try:
            url = f'https://hq.sinajs.cn/list={",".join(sina_codes)}'
            req = _urllib.Request(url, headers={"Referer": "https://finance.sina.com.cn"})
            resp = _urllib.urlopen(req, timeout=10)
            text = resp.read().decode("gbk", errors="replace")

            for line in text.strip().split("\n"):
                if "hq_str_" not in line:
                    continue
                parts = line.split('="')
                if len(parts) < 2:
                    continue
                sc = parts[0].replace("var hq_str_", "").strip()
                data = parts[1].rstrip(";").strip('"')
                if not data or len(data) < 10:
                    continue
                fields = data.split(",")
                name = fields[0].strip() if len(fields) > 0 else ""
                code = code_map.get(sc, "")
                if code and name:
                    name_map[code] = name
        except Exception:
            pass
        _time.sleep(0.15)

    return name_map


# ============================================================
# 全 A 股列表（动态获取 + 本地缓存）
# ============================================================

_A_SHARE_LIST_CACHE: list[tuple[str, str, str]] | None = None
_A_SHARE_LIST_CACHE_TIME: datetime | None = None
_A_SHARE_LIST_CACHE_TTL = 24 * 3600  # 24 小时


def get_a_share_list(force_refresh: bool = False,
                     exclude_gem_star_st: bool = False) -> list[tuple[str, str, str]]:
    """
    获取全 A 股列表（代码, 名称, 行业）。
    优先使用 24 小时本地缓存，过期后动态获取。
    动态获取失败时回退到内置精选池。

    Args:
        force_refresh: 强制刷新缓存
        exclude_gem_star_st: 排除创业板(300/301)、科创板(688/689)、ST 股票

    Returns:
        [(code, name, sector), ...]  code 为 6 位数字字符串
    """
    global _A_SHARE_LIST_CACHE, _A_SHARE_LIST_CACHE_TIME

    def _apply_exclusion(stocks: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
        """应用创业板/科创板/ST 过滤"""
        stocks = _dedupe_stocks(stocks)
        if not exclude_gem_star_st:
            return stocks
        # 排除创业板和科创板
        filtered = [(c, n, s) for c, n, s in stocks
                    if not _code_to_ticker(c).startswith(("300", "301", "688", "689"))]
        # 对空白名称的股票补全名称（stockdb 模式）
        if any(not n for _, n, _ in filtered):
            name_map = _fetch_names_via_sina(filtered)
            filtered = [(c, name_map.get(_code_to_ticker(c), n), s) for c, n, s in filtered]
        # 排除 ST
        filtered = [(c, n, s) for c, n, s in filtered if "ST" not in n]
        return filtered

    now = datetime.now()
    if (
        not force_refresh
        and _A_SHARE_LIST_CACHE is not None
        and _A_SHARE_LIST_CACHE_TIME is not None
        and (now - _A_SHARE_LIST_CACHE_TIME).total_seconds() < _A_SHARE_LIST_CACHE_TTL
    ):
        return _apply_exclusion(_A_SHARE_LIST_CACHE)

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
                    raw = [(s[0], s[1], s[2]) for s in data.get("stocks", [])]
                    if raw:
                        _A_SHARE_LIST_CACHE = _dedupe_stocks(raw)
                        _A_SHARE_LIST_CACHE_TIME = cache_time
                        return _apply_exclusion(_A_SHARE_LIST_CACHE)
        except Exception:
            pass

    # 动态获取：优先 stockdb 本地 → 东方财富 HTTP → akshare → 缓存回退
    stocks = _fetch_a_share_list_stockdb()
    if stocks is None:
        stocks = _fetch_a_share_list_direct()
    if stocks is None:
        stocks = _fetch_a_share_list_from_akshare()
    if stocks:
        stocks = _dedupe_stocks(stocks)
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
        return _apply_exclusion(stocks)

    # 回退到内置精选池
    return _apply_exclusion(_dedupe_stocks(list(SCREENER_WATCHLIST)))


def _requests_get(url: str, *, use_env_proxy: bool, **kwargs):
    """与 data_fetcher._requests_get 完全一致的代理控制逻辑。每次调用新建 Session。"""
    import requests as _requests
    session = _requests.Session()
    session.trust_env = use_env_proxy
    try:
        return session.get(url, **kwargs)
    finally:
        session.close()


def _fetch_a_share_list_stockdb() -> list[tuple[str, str, str]] | None:
    """
    从本地 stockdb 数据库获取全 A 股代码列表（最快，零网络依赖）。
    需要 stockdb.exe 在本地运行（端口 7899）。
    返回 [(code, name, sector), ...] 或 None。
    """
    try:
        import sys
        for candidate in (
            "E:/Desktop/stockdb/stockdb/pybao",
            "E:/Desktop/free-stockdb-windows-v0.2.1-more-power/stockdb/pybao",
        ):
            if candidate not in sys.path and __import__("os").path.isdir(candidate):
                sys.path.insert(0, candidate)

        from stockdb import rd

        # Board mapping: 0=深市主板, 3=创业板, 6=沪市主板+科创板
        data = rd.get("股票代码")
        all_codes = []
        for board in ("0", "3", "6"):
            try:
                all_codes.extend(data[board])
            except (KeyError, TypeError):
                pass

        if not all_codes:
            return None

        # Return codes only (names loaded on-demand during screening)
        stocks = [(code, "", "") for code in all_codes
                  if not any(kw in code for kw in ("ST", "退"))]
        # Basic ST filter by code pattern (ST stocks have unusual codes)
        # Full name-based ST filter happens during screening

        stocks = _dedupe_stocks(stocks)
        print(f"[ScreenerService] ✅ stockdb 获取到 {len(stocks)} 只 A 股 (本地)")
        return stocks
    except ImportError:
        pass
    except Exception as e:
        print(f"[ScreenerService] stockdb 查询失败: {e}")

    return None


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


# ============================================================
# stockdb 本地数据获取（可选，需要 stockdb.exe 运行中）
# ============================================================

_stockdb_available: bool | None = None  # None=未检测, True/False
_stockdb_rd = None


def _is_stockdb_available() -> bool:
    """检测 stockdb 是否可用"""
    global _stockdb_available, _stockdb_rd
    if _stockdb_available is not None:
        return _stockdb_available

    try:
        import sys
        for candidate in (
            "E:/Desktop/stockdb/stockdb/pybao",
            "E:/Desktop/free-stockdb-windows-v0.2.1-more-power/stockdb/pybao",
        ):
            if candidate not in sys.path:
                sys.path.insert(0, candidate)

        from stockdb import rd
        # Quick test
        _ = rd.get("股票代码")
        _stockdb_rd = rd
        _stockdb_available = True
        return True
    except Exception:
        _stockdb_available = False
        return False


def _fetch_data_stockdb(code: str, lookback_days: int = 80) -> dict | None:
    """
    从 stockdb 本地数据库获取个股日K数据。
    返回与 fetch_historical_data 兼容的格式，失败返回 None。
    """
    if not _is_stockdb_available() or _stockdb_rd is None:
        return None

    from datetime import datetime, timedelta
    today = datetime.now()
    start = today - timedelta(days=lookback_days + 10)  # extra buffer for non-trading days

    start_str = start.strftime("%Y%m%d")
    end_str = today.strftime("%Y%m%d")

    try:
        raw = _stockdb_rd.get("日k", code, f"{start_str}>{end_str}")
        if not raw:
            return None

        records = []
        for item in raw:
            # Each item is [key_str, record_dict]
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                rec = item[1] if isinstance(item[1], dict) else {}
            elif isinstance(item, dict):
                rec = item
            else:
                continue

            # Convert date from int (20260701) to str ("2026-07-01")
            date_int = rec.get("date", 0)
            try:
                date_str = str(date_int)
                date_formatted = f"{date_str[:4]}-{date_str[4:6]}-{date_str[6:8]}"
            except (ValueError, IndexError):
                continue

            records.append({
                "date": date_formatted,
                "open": float(rec.get("open", 0)),
                "high": float(rec.get("high", 0)),
                "low": float(rec.get("low", 0)),
                "close": float(rec.get("close", 0)),
                "volume": float(rec.get("volume", 0)),
            })

        if not records:
            return None

        # Add metadata compatible with fetch_historical_data format
        return {
            "success": True,
            "ticker": code,
            "data": records,
            "metadata": {
                "row_count": len(records),
                "date_start": records[0]["date"],
                "date_end": records[-1]["date"],
                "interval": "1d",
                "source": "stockdb_local",
                "source_name": "stockdb 本地数据库",
            },
            "error": None,
        }
    except Exception as e:
        print(f"[ScreenerService] stockdb 获取 {code} 数据失败: {e}")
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


def _dedup_overlapping_events(events: list[dict]) -> list[dict]:
    """事件区间 [n_idx, ni_idx] 有重叠时保留 n_idx 更大的（更新的）事件。"""
    if len(events) <= 1:
        return events
    kept: list[dict] = []
    for ev in sorted(events, key=lambda e: e["n_idx"], reverse=True):
        a0, a1 = ev["n_idx"], ev["ni_idx"]
        if any(not (a1 < b0 or b1 < a0) for k in kept for (b0, b1) in [(k["n_idx"], k["ni_idx"])]):
            continue
        kept.append(ev)
    kept.sort(key=lambda s: s["breakout_date"], reverse=True)
    return kept


def _check_shrinking_volume_breakout(
    data: list[dict],
    volume_multiplier: float,
    avg_days: int,
    volume_threshold_pct: float,
    lookback_days: int = 20,
    volume_surge_mult: float = 2.0,
    anchor_idx: int | None = None,
    breakout_window: int = 2,
    dedup_overlapping: bool = True,
) -> list[dict]:
    """
    扫描缩量阳线突破信号。

    规则：
      1. 在过去 lookback_days 天内找到三倍量日 N
      2. N 日必须是阳线（close > open）
      3. N 日成交量 ≥ volume_surge_mult × (N-1)日成交量
      4. 突破窗口 [max(N+1, T-breakout_window), T] 内取首次突破
      5. 每事件只有一个突破信号；重叠事件保留更新的

    Args:
        anchor_idx: T（锚点索引），None=最后一天
        breakout_window: 突破窗口大小（默认2=T-2..T）
        volume_surge_mult: N日成交量须≥M×前一日成交量
        dedup_overlapping: 是否去重重叠事件
    """
    if len(data) < avg_days + 2:
        return []
    if anchor_idx is None:
        anchor_idx = len(data) - 1
    if anchor_idx < avg_days:
        return []

    scan_start = max(avg_days, anchor_idx - lookback_days)
    events: list[dict] = []

    for n in range(scan_start, anchor_idx):
        triple_info = _check_triple_volume(data, volume_multiplier, avg_days, check_idx=n)
        if triple_info is None:
            continue
        # 需求⑤：三倍量日必须是阳线
        if not (data[n].get("close", 0) > data[n].get("open", 0)):
            continue
        # 需求⑥：量能突增（对比前一日）
        prev_vol = data[n - 1].get("volume", 0)
        if prev_vol <= 0 or data[n].get("volume", 0) < volume_surge_mult * prev_vol:
            continue

        n_close = triple_info["close"]
        n_volume = triple_info["volume"]
        vol_threshold = n_volume * volume_threshold_pct / 100.0

        # 需求②：突破窗口限制为 [max(N+1, T-2), T]，取第一个满足的交易日
        window_start = max(n + 1, anchor_idx - breakout_window)
        if window_start > anchor_idx:
            continue
        for ni in range(window_start, anchor_idx + 1):
            ni_close = data[ni].get("close", 0)
            ni_volume = data[ni].get("volume", 0)
            if ni_close > n_close and ni_volume < vol_threshold:
                events.append({
                    "triple_vol_date": triple_info["date"],
                    "triple_vol_close": n_close,
                    "triple_vol_volume": n_volume,
                    "triple_vol_ratio": triple_info["ratio"],
                    "breakout_date": data[ni].get("date", ""),
                    "breakout_close": ni_close,
                    "breakout_volume": ni_volume,
                    "volume_pct_of_n": round(ni_volume / n_volume * 100, 1) if n_volume > 0 else 0,
                    "price_change_from_n_pct": round((ni_close - n_close) / n_close * 100, 2),
                    "n_idx": n,
                    "ni_idx": ni,
                })
                break  # 首次突破后停止扫描

    if dedup_overlapping:
        events = _dedup_overlapping_events(events)
    else:
        events.sort(key=lambda s: s["breakout_date"], reverse=True)
    return events


# ============================================================
# 主筛选入口
# ============================================================

def run_screener(
    volume_multiplier: float = 3.0,
    avg_days: int = 20,
    volume_threshold_pct: float = 50.0,
    volume_surge_mult: float = 2.0,
    min_price: float = 0.0,
    max_price: float = 0.0,
    min_change_pct: float = -20.0,
    max_change_pct: float = 20.0,
    exclude_gem_star_st: bool = False,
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
        volume_surge_mult: 三倍量日成交量须≥M×前一日（默认 2.0）
        min_price/max_price: 当日股价范围过滤（0=不限）
        min_change_pct/max_change_pct: 当日涨跌幅范围过滤
        exclude_gem_star_st: 是否排除创业板/科创板/ST
        watchlist: 指定股票列表（为 None 时自动获取全市场或精选池）
        use_full_market: watchlist 为 None 时，是否使用全 A 股市场（默认 True）
        prefilter: 全市场模式下是否预过滤低成交量股票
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
        all_stocks = get_a_share_list(exclude_gem_star_st=exclude_gem_star_st)
        # stockdb 可用时跳过预过滤（本地查询极快），否则用 Sina 预过滤
        if not _is_stockdb_available() and prefilter and len(all_stocks) > 100:
            stocks = _prefilter_by_volume(all_stocks, avg_days, volume_multiplier)
            was_prefiltered = len(stocks) < len(all_stocks)
        else:
            stocks = all_stocks
            was_prefiltered = False
        if _is_stockdb_available() and len(stocks) > 100:
            print(f"[ScreenerService] stockdb 模式: 直接扫描 {len(stocks)} 只（跳过预过滤）")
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

        # 优先使用 stockdb 本地数据（极快），回退到远程 API
        raw = None
        if _is_stockdb_available():
            raw = _fetch_data_stockdb(ticker, lookback_days=avg_days + 40)
        if raw is None:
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
            data, volume_multiplier, avg_days, volume_threshold_pct,
            volume_surge_mult=volume_surge_mult,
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

    # Panel 1 去重 + 价格/涨跌幅过滤
    seen_p1: set[str] = set()
    panel1_results = [
        r for r in panel1_results
        if (min_price <= 0 or r["close"] >= min_price)
        and (max_price <= 0 or r["close"] <= max_price)
        and r["change_pct"] >= min_change_pct
        and r["change_pct"] <= max_change_pct
        and not (r["code"] in seen_p1 or seen_p1.add(r["code"]))
    ]
    # Panel 1 按量比降序排列
    panel1_results.sort(key=lambda r: r["volume_ratio"], reverse=True)
    # Panel 2 按突破日期倒序排列
    panel2_results.sort(key=lambda r: r["breakout_date"], reverse=True)

    # ---- 批量查询申万行业（给 CSV 导出用） ----
    all_results = panel1_results + panel2_results
    if all_results and _is_stockdb_available():
        try:
            import sys as _sys
            for p in ("E:/Desktop/stockdb/stockdb/pybao",
                       "E:/Desktop/free-stockdb-windows-v0.2.1-more-power/stockdb/pybao"):
                if p not in _sys.path:
                    _sys.path.insert(0, p)
            from stock_sdk import bk
            unique_codes = list(set(r["code"] for r in all_results))
            sw1_map: dict[str, str] = {}
            sw2_map: dict[str, str] = {}
            for code in unique_codes:
                try:
                    bk_data = bk.get(code)
                    for item in bk_data:
                        if not isinstance(item, dict) or item.get("source") != "sw":
                            continue
                        t = item.get("type", "")
                        name = item.get("name", "")
                        if t == "sw_1" and code not in sw1_map:
                            sw1_map[code] = name
                        elif t == "sw_2" and code not in sw2_map:
                            sw2_map[code] = name
                except Exception:
                    pass
            for r in panel1_results:
                code = r["code"]
                r["industry_sw1"] = sw1_map.get(code, "")
                r["industry_sw2"] = sw2_map.get(code, "")
            for r in panel2_results:
                code = r["code"]
                r["industry_sw1"] = sw1_map.get(code, "")
                r["industry_sw2"] = sw2_map.get(code, "")
        except Exception:
            pass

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
# 策略回测
# ============================================================

def backtest_signals(
    target_date: str,
    volume_multiplier: float = 3.0,
    avg_days: int = 20,
    volume_threshold_pct: float = 50.0,
    watchlist: list[tuple[str, str, str]] | None = None,
    use_full_market: bool = True,
    max_workers: int = 12,
    progress_callback=None,
) -> dict:
    """
    对指定日期的缩量阳线突破信号进行模拟回测。

    模拟逻辑：
      1. 找出 target_date 当天出现缩量阳线突破的所有股票
      2. 以 target_date 的「下一个交易日开盘价」模拟买入
      3. 计算持有 1 日、2 日、3 日、5 日的收益率
      4. 汇总胜率和平均收益

    Args:
        target_date: 目标日期 "YYYY-MM-DD"（如 "2026-07-15"）
        其他参数同 run_screener

    Returns:
        {
            "target_date": "2026-07-15",
            "signal_count": 12,
            "signals": [{code, name, entry_date, entry_open, ...}, ...],
            "summary": {
                "day1": {"win_rate": 0.58, "avg_return": 1.23, "win_count": 7, "total": 12},
                "day2": {...},
                "day3": {...},
                "day5": {...},
            },
            "errors": [...],
        }
    """
    from datetime import datetime, timedelta

    target_dt = datetime.strptime(target_date, "%Y-%m-%d")
    # 需要拉取 target_date 之前 avg_days+20 的数据用于信号检测，
    # 以及 target_date 之后 10 天的数据用于收益计算
    data_start = (target_dt - timedelta(days=avg_days + 40)).strftime("%Y-%m-%d")
    data_end = (target_dt + timedelta(days=15)).strftime("%Y-%m-%d")
    lookback_total = (target_dt - datetime.strptime(data_start, "%Y-%m-%d")).days + 15

    if watchlist is not None:
        stocks = watchlist
    elif use_full_market:
        stocks = get_a_share_list()
    else:
        stocks = list(SCREENER_WATCHLIST)

    total = len(stocks)
    signals: list[dict] = []
    errors: list[dict] = []

    def _process_one(stock_info: tuple[str, str, str]) -> dict | None:
        code, name, sector = stock_info
        ticker = _code_to_ticker(code)

        # 用 stockdb 获取数据（含 target_date 之后的日期）
        raw = None
        if _is_stockdb_available():
            raw = _fetch_data_stockdb(ticker, lookback_days=lookback_total)
        if raw is None:
            try:
                raw = fetch_historical_data(ticker, data_start, data_end)
            except Exception:
                return None

        if not raw.get("success") or raw.get("_demo"):
            return None

        data = raw.get("data", [])
        if len(data) < avg_days + 3:
            return None

        # 在数据中找到 target_date 附近的信号
        # 先找 target_date 在数据中的索引
        target_idx = None
        for i, d in enumerate(data):
            if d.get("date", "") == target_date:
                target_idx = i
                break

        if target_idx is None:
            return None  # target_date 不在数据中（可能是非交易日）

        # 只检查 target_date 这一天的缩量阳线
        p2_signals = _check_shrinking_volume_breakout(
            data, volume_multiplier, avg_days, volume_threshold_pct, lookback_days=20
        )

        # 过滤：只要 breakthrough_date == target_date 的信号
        matched = [s for s in p2_signals if s["breakout_date"] == target_date]
        if not matched:
            return None

        # 对每个匹配的信号，找下一个交易日的开盘价
        results = []
        for sig in matched:
            ni_idx = sig["ni_idx"]

            # 找下一个交易日（ni_idx + 1）
            next_idx = ni_idx + 1
            if next_idx >= len(data):
                continue

            entry_row = data[next_idx]
            entry_date = entry_row.get("date", "")
            entry_open = entry_row.get("open", 0)
            if not entry_open or entry_open <= 0:
                continue

            # 计算各持有期的收益
            returns = {}
            for hold_days, label in [(1, "day1"), (2, "day2"), (3, "day3"), (5, "day5")]:
                exit_idx = next_idx + hold_days
                if exit_idx >= len(data):
                    exit_idx = len(data) - 1
                exit_close = data[exit_idx].get("close", 0)
                if exit_close and entry_open:
                    ret = round((exit_close / entry_open - 1) * 100, 2)
                else:
                    ret = None
                returns[label] = {
                    "return_pct": ret,
                    "exit_date": data[exit_idx].get("date", ""),
                    "exit_close": exit_close,
                }

            results.append({
                "code": code,
                "name": name if name else code,
                "sector": sector,
                "triple_vol_date": sig["triple_vol_date"],
                "triple_vol_close": sig["triple_vol_close"],
                "breakout_date": sig["breakout_date"],
                "breakout_close": sig["breakout_close"],
                "entry_date": entry_date,
                "entry_open": round(entry_open, 2),
                **returns,
            })

        return {"signals": results} if results else None

    # 并行扫描
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_map = {
            executor.submit(_process_one, stock): stock for stock in stocks
        }
        completed = 0
        for future in concurrent.futures.as_completed(future_map):
            completed += 1
            stock = future_map[future]
            try:
                result = future.result()
            except Exception:
                continue

            if result and result.get("signals"):
                signals.extend(result["signals"])

            if progress_callback:
                progress_callback(completed, total, stock[1])

    # ---- 汇总统计 ----
    def _calc_summary(sig_list: list[dict], hold_key: str) -> dict:
        returns = [s[hold_key]["return_pct"] for s in sig_list
                   if s.get(hold_key, {}).get("return_pct") is not None]
        if not returns:
            return {"win_rate": 0, "avg_return": 0, "win_count": 0, "total": 0}
        wins = [r for r in returns if r > 0]
        return {
            "win_rate": round(len(wins) / len(returns), 4),
            "avg_return": round(sum(returns) / len(returns), 2),
            "max_return": round(max(returns), 2),
            "min_return": round(min(returns), 2),
            "median_return": round(sorted(returns)[len(returns)//2], 2),
            "win_count": len(wins),
            "total": len(returns),
        }

    summary = {
        "day1": _calc_summary(signals, "day1"),
        "day2": _calc_summary(signals, "day2"),
        "day3": _calc_summary(signals, "day3"),
        "day5": _calc_summary(signals, "day5"),
    }

    return {
        "target_date": target_date,
        "signal_count": len(signals),
        "signals": signals,
        "summary": summary,
        "params": {
            "volume_multiplier": volume_multiplier,
            "avg_days": avg_days,
            "volume_threshold_pct": volume_threshold_pct,
        },
        "scanned_count": total,
    }


def _calc_summary(sig_list: list[dict], hold_key: str) -> dict:
    """计算胜率/平均收益等汇总指标"""
    returns = [s[hold_key]["return_pct"] for s in sig_list
               if s.get(hold_key, {}).get("return_pct") is not None]
    if not returns:
        return {"win_rate": 0, "avg_return": 0, "win_count": 0, "total": 0,
                "max_return": 0, "min_return": 0, "median_return": 0}
    wins = [r for r in returns if r > 0]
    return {
        "win_rate": round(len(wins) / len(returns), 4),
        "avg_return": round(sum(returns) / len(returns), 2),
        "max_return": round(max(returns), 2),
        "min_return": round(min(returns), 2),
        "median_return": round(sorted(returns)[len(returns)//2], 2),
        "win_count": len(wins),
        "total": len(returns),
    }


def backtest_range(
    start_date: str,
    end_date: str,
    volume_multiplier: float = 3.0,
    avg_days: int = 20,
    volume_threshold_pct: float = 50.0,
    volume_surge_mult: float = 2.0,
    watchlist: list[tuple[str, str, str]] | None = None,
    use_full_market: bool = True,
    max_workers: int = 12,
    progress_callback=None,
) -> dict:
    """
    对自定义日期区间内的缩量阳线突破信号进行批量回测（最长 31 天）。

    模拟逻辑：
      1. 找出区间内每个交易日出现的缩量阳线突破信号
      2. 以突破日次日开盘价模拟买入，持有 1~5 个交易日
      3. 汇总全区间所有信号的胜率和平均收益

    Args:
        start_date: 起始日期 "YYYY-MM-DD"
        end_date:   结束日期 "YYYY-MM-DD"（最大跨度 31 天）
        其他参数同 backtest_signals

    Returns:
        { "start_date", "end_date", "total_signals", "signals": [...],
          "daily_summary": {...}, "summary": {...} }
    """
    from datetime import datetime, timedelta

    start_dt = datetime.strptime(start_date, "%Y-%m-%d")
    end_dt = datetime.strptime(end_date, "%Y-%m-%d")

    # 限制最大跨度
    span = (end_dt - start_dt).days
    if span > 31:
        end_dt = start_dt + timedelta(days=31)
        end_date = end_dt.strftime("%Y-%m-%d")
    if span < 0:
        start_dt, end_dt = end_dt, start_dt
        start_date, end_date = end_date, start_date

    # 数据范围
    data_start = (start_dt - timedelta(days=avg_days + 40)).strftime("%Y-%m-%d")
    data_end = (min(end_dt, datetime.now()) + timedelta(days=10)).strftime("%Y-%m-%d")
    lookback_total = (end_dt - datetime.strptime(data_start, "%Y-%m-%d")).days + 15

    if watchlist is not None:
        stocks = watchlist
    elif use_full_market:
        stocks = get_a_share_list()
    else:
        stocks = list(SCREENER_WATCHLIST)

    total = len(stocks)
    all_signals: list[dict] = []
    daily_signals: dict[str, list[dict]] = {}

    print(f"[BacktestRange] {start_date} ~ {end_date}: {total} 只股票")

    def _process_one_range(stock_info: tuple[str, str, str]) -> dict | None:
        code, name, sector = stock_info
        ticker = _code_to_ticker(code)

        raw = None
        if _is_stockdb_available():
            raw = _fetch_data_stockdb(ticker, lookback_days=lookback_total)
        if raw is None:
            try:
                raw = fetch_historical_data(ticker, data_start, data_end)
            except Exception:
                return None

        if not raw.get("success") or raw.get("_demo"):
            return None

        data = raw.get("data", [])
        if len(data) < avg_days + 3:
            return None

        # 计算 anchor：数据中最后一个 <= end_date 的交易日索引
        anchor_idx = None
        for i in range(len(data) - 1, -1, -1):
            if data[i].get("date", "") <= end_date:
                anchor_idx = i
                break
        if anchor_idx is None:
            return None

        all_p2 = _check_shrinking_volume_breakout(
            data, volume_multiplier, avg_days, volume_threshold_pct,
            lookback_days=60, volume_surge_mult=volume_surge_mult,
            anchor_idx=anchor_idx,
        )
        range_signals = [s for s in all_p2
                         if start_date <= s["breakout_date"] <= end_date]
        if not range_signals:
            return None

        results = []
        for sig in range_signals:
            ni_idx = sig["ni_idx"]
            next_idx = ni_idx + 1
            if next_idx >= len(data):
                continue

            entry_row = data[next_idx]
            entry_open = entry_row.get("open", 0)
            if not entry_open or entry_open <= 0:
                continue

            returns = {}
            for hold_days, label in [(1, "day1"), (2, "day2"), (3, "day3"), (5, "day5")]:
                exit_idx = next_idx + hold_days
                if exit_idx >= len(data):
                    returns[label] = {"return_pct": None, "exit_date": "", "exit_close": 0}
                    continue
                exit_close = data[exit_idx].get("close", 0)
                ret = round((exit_close / entry_open - 1) * 100, 2) if (exit_close and entry_open) else None
                returns[label] = {
                    "return_pct": ret,
                    "exit_date": data[exit_idx].get("date", ""),
                    "exit_close": exit_close,
                }

            results.append({
                "code": code,
                "name": name if name else code,
                "sector": sector,
                "industry": "",
                "triple_vol_date": sig["triple_vol_date"],
                "breakout_date": sig["breakout_date"],
                "breakout_close": sig["breakout_close"],
                "entry_date": entry_row.get("date", ""),
                "entry_open": round(entry_open, 2),
                **returns,
            })

        return {"signals": results} if results else None

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_map = {
            executor.submit(_process_one_range, stock): stock for stock in stocks
        }
        completed = 0
        for future in concurrent.futures.as_completed(future_map):
            completed += 1
            stock = future_map[future]
            try:
                result = future.result()
            except Exception:
                if progress_callback:
                    progress_callback(completed, total, stock[1])
                continue
            if result and result.get("signals"):
                for s in result["signals"]:
                    bdate = s["breakout_date"]
                    all_signals.append(s)
                    daily_signals.setdefault(bdate, []).append(s)
            if progress_callback:
                progress_callback(completed, total, stock[1])

    all_signals.sort(key=lambda s: s["breakout_date"])

    # ---- 批量查询申万行业（一级+二级） ----
    if all_signals and _is_stockdb_available():
        try:
            import sys as _sys
            for p in ("E:/Desktop/stockdb/stockdb/pybao",
                       "E:/Desktop/free-stockdb-windows-v0.2.1-more-power/stockdb/pybao"):
                if p not in _sys.path:
                    _sys.path.insert(0, p)
            from stock_sdk import bk
            unique_codes = list(set(s["code"] for s in all_signals))
            sw1_map: dict[str, str] = {}
            sw2_map: dict[str, str] = {}
            for code in unique_codes:
                try:
                    bk_data = bk.get(code)
                    for item in bk_data:
                        if not isinstance(item, dict) or item.get("source") != "sw":
                            continue
                        t = item.get("type", "")
                        name = item.get("name", "")
                        if t == "sw_1" and code not in sw1_map:
                            sw1_map[code] = name
                        elif t == "sw_2" and code not in sw2_map:
                            sw2_map[code] = name
                except Exception:
                    pass
            for s in all_signals:
                code = s["code"]
                s["industry"] = sw1_map.get(code, "未知")
                s["industry_sw2"] = sw2_map.get(code, sw1_map.get(code, "未知"))
            print(f"[BacktestRange] 行业分类完成: sw_1={len(sw1_map)}, sw_2={len(sw2_map)} / {len(unique_codes)} 只")
        except Exception as e:
            print(f"[BacktestRange] 行业分类失败: {e}")
        except Exception as e:
            print(f"[BacktestRange] 行业分类失败: {e}")

    daily_summary = {}
    for bdate, sigs in sorted(daily_signals.items()):
        daily_summary[bdate] = {
            "signal_count": len(sigs),
            "day1": _calc_summary(sigs, "day1"),
            "day5": _calc_summary(sigs, "day5"),
        }

    summary = {
        "day1": _calc_summary(all_signals, "day1"),
        "day2": _calc_summary(all_signals, "day2"),
        "day3": _calc_summary(all_signals, "day3"),
        "day5": _calc_summary(all_signals, "day5"),
    }

    trading_days = sorted(set(s["breakout_date"] for s in all_signals))

    return {
        "start_date": start_date,
        "end_date": end_date,
        "trading_days": trading_days,
        "total_signals": len(all_signals),
        "signals": all_signals,
        "daily_summary": daily_summary,
        "summary": summary,
        "params": {
            "volume_multiplier": volume_multiplier,
            "avg_days": avg_days,
            "volume_threshold_pct": volume_threshold_pct,
        },
        "scanned_count": total,
    }


def backtest_month(
    year: int,
    month: int,
    volume_multiplier: float = 3.0,
    avg_days: int = 20,
    volume_threshold_pct: float = 50.0,
    watchlist: list[tuple[str, str, str]] | None = None,
    use_full_market: bool = True,
    max_workers: int = 12,
    progress_callback=None,
) -> dict:
    """
    对指定月份的所有交易日进行缩量阳线突破回测。

    模拟逻辑：
      1. 找出当月每个交易日出现的缩量阳线突破信号
      2. 以突破日次日开盘价模拟买入，持有 5 个交易日
      3. 汇总全月所有信号的胜率和平均收益

    Args:
        year: 年份（如 2026）
        month: 月份 1-12（如 3）
        其他参数同 backtest_signals

    Returns:
        {
            "year": 2026, "month": 3,
            "trading_days": [...],
            "total_signals": 45,
            "signals": [...],
            "daily_summary": { "2026-03-05": {...}, ... },
            "summary": { "day1": {...}, "day5": {...} },
        }
    """
    from datetime import datetime, timedelta

    # 确定月份的日期范围
    first_day = datetime(year, month, 1)
    if month == 12:
        last_day = datetime(year + 1, 1, 1) - timedelta(days=1)
    else:
        last_day = datetime(year, month + 1, 1) - timedelta(days=1)

    first_str = first_day.strftime("%Y-%m-%d")
    last_str = last_day.strftime("%Y-%m-%d")

    # 数据范围：当月前 avg_days+40 天 到 当月后 10 天
    data_start = (first_day - timedelta(days=avg_days + 40)).strftime("%Y-%m-%d")
    data_end = (min(last_day, datetime.now()) + timedelta(days=10)).strftime("%Y-%m-%d")
    lookback_total = (last_day - datetime.strptime(data_start, "%Y-%m-%d")).days + 15

    if watchlist is not None:
        stocks = watchlist
    elif use_full_market:
        stocks = get_a_share_list()
    else:
        stocks = list(SCREENER_WATCHLIST)

    total = len(stocks)
    all_signals: list[dict] = []
    daily_signals: dict[str, list[dict]] = {}

    print(f"[BacktestMonth] {year}-{month:02d}: 扫描 {total} 只股票, "
          f"数据范围 {data_start} ~ {data_end}")

    def _process_one_month(stock_info: tuple[str, str, str]) -> dict | None:
        code, name, sector = stock_info
        ticker = _code_to_ticker(code)

        raw = None
        if _is_stockdb_available():
            raw = _fetch_data_stockdb(ticker, lookback_days=lookback_total)
        if raw is None:
            try:
                raw = fetch_historical_data(ticker, data_start, data_end)
            except Exception:
                return None

        if not raw.get("success") or raw.get("_demo"):
            return None

        data = raw.get("data", [])
        if len(data) < avg_days + 3:
            return None

        # 一次性找出数据中所有缩量阳线信号
        all_p2 = _check_shrinking_volume_breakout(
            data, volume_multiplier, avg_days, volume_threshold_pct, lookback_days=60
        )

        # 只保留 breakthrough_date 在当月的信号
        month_signals = [s for s in all_p2
                         if first_str <= s["breakout_date"] <= last_str]
        if not month_signals:
            return None

        results = []
        for sig in month_signals:
            ni_idx = sig["ni_idx"]
            next_idx = ni_idx + 1
            if next_idx >= len(data):
                continue

            entry_row = data[next_idx]
            entry_date = entry_row.get("date", "")
            entry_open = entry_row.get("open", 0)
            if not entry_open or entry_open <= 0:
                continue

            returns = {}
            for hold_days, label in [(1, "day1"), (2, "day2"), (3, "day3"), (5, "day5")]:
                exit_idx = next_idx + hold_days
                if exit_idx >= len(data):
                    exit_idx = len(data) - 1
                exit_close = data[exit_idx].get("close", 0)
                ret = round((exit_close / entry_open - 1) * 100, 2) if (exit_close and entry_open) else None
                returns[label] = {
                    "return_pct": ret,
                    "exit_date": data[exit_idx].get("date", ""),
                    "exit_close": exit_close,
                }

            results.append({
                "code": code,
                "name": name if name else code,
                "sector": sector,
                "triple_vol_date": sig["triple_vol_date"],
                "triple_vol_close": sig["triple_vol_close"],
                "breakout_date": sig["breakout_date"],
                "breakout_close": sig["breakout_close"],
                "entry_date": entry_date,
                "entry_open": round(entry_open, 2),
                **returns,
            })

        return {"signals": results} if results else None

    # 并行扫描
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_map = {
            executor.submit(_process_one_month, stock): stock for stock in stocks
        }
        completed = 0
        for future in concurrent.futures.as_completed(future_map):
            completed += 1
            stock = future_map[future]
            try:
                result = future.result()
            except Exception:
                if progress_callback:
                    progress_callback(completed, total, stock[1])
                continue

            if result and result.get("signals"):
                for s in result["signals"]:
                    bdate = s["breakout_date"]
                    all_signals.append(s)
                    daily_signals.setdefault(bdate, []).append(s)

            if progress_callback:
                progress_callback(completed, total, stock[1])

    # 按日期排序
    all_signals.sort(key=lambda s: s["breakout_date"])

    # 每日汇总
    daily_summary = {}
    for bdate, sigs in sorted(daily_signals.items()):
        daily_summary[bdate] = {
            "signal_count": len(sigs),
            "day1": _calc_summary(sigs, "day1"),
            "day5": _calc_summary(sigs, "day5"),
        }

    # 确定当月实际交易日（从 stockdb 数据中推断）
    trading_days = sorted(set(
        s["breakout_date"] for s in all_signals
    ))
    # 补充无信号的交易日
    current = first_day
    while current <= last_day:
        ds = current.strftime("%Y-%m-%d")
        if ds not in daily_summary and current.weekday() < 5:
            daily_summary[ds] = {"signal_count": 0, "day1": {}, "day5": {}}
        current += timedelta(days=1)

    # 全月汇总
    summary = {
        "day1": _calc_summary(all_signals, "day1"),
        "day2": _calc_summary(all_signals, "day2"),
        "day3": _calc_summary(all_signals, "day3"),
        "day5": _calc_summary(all_signals, "day5"),
    }

    return {
        "year": year,
        "month": month,
        "trading_days": trading_days,
        "total_signals": len(all_signals),
        "signals": all_signals,
        "daily_summary": daily_summary,
        "summary": summary,
        "params": {
            "volume_multiplier": volume_multiplier,
            "avg_days": avg_days,
            "volume_threshold_pct": volume_threshold_pct,
        },
        "scanned_count": total,
    }


# ============================================================
# CSV 导出
# ============================================================

def export_panel1_csv(results: list[dict]) -> str:
    """将 Panel 1 结果导出为 CSV 字符串"""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "股票代码", "股票名称", "申万一级", "申万二级", "日期",
        "收盘价", "当日成交量", "均量(X日)", "量比", "涨跌幅(%)",
    ])
    for r in results:
        writer.writerow([
            r.get("code", ""),
            r.get("name", ""),
            r.get("industry_sw1", ""),
            r.get("industry_sw2", ""),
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
        "股票代码", "股票名称", "申万一级", "申万二级",
        "三倍量日期", "三倍量日收盘价", "三倍量日成交量", "三倍量日量比",
        "突破日期", "突破日收盘价", "突破日成交量",
        "缩量比例(%N)", "突破涨幅(%vs N)",
    ])
    for r in results:
        writer.writerow([
            r.get("code", ""),
            r.get("name", ""),
            r.get("industry_sw1", ""),
            r.get("industry_sw2", ""),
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
