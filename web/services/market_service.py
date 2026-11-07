"""
市场数据服务 (Market Data Service)
----------------------------------
基于新浪财经公开 API，自主获取 A 股市场数据并进行 LLM 分析。
新浪 API 无频率限制、无需 Referer、稳定可靠。
数据缓存到 data/market_cache.json，TTL 30 分钟。
"""

import json
import re
from datetime import datetime
from pathlib import Path

from openai import OpenAI

from config.settings import settings
from web.utils.persistence import _atomic_write, _ensure_data_dir

CACHE_FILE = Path(__file__).resolve().parent.parent.parent / "data" / "market_cache.json"
CACHE_TTL_SECONDS = 30 * 60  # 30 minutes
MARKET_CACHE_SCHEMA_VERSION = 2

SINA_API = "https://hq.sinajs.cn/list="
SINA_HEADERS = {"Referer": "https://finance.sina.com.cn"}

# 主流 A 股关注列表（覆盖各主要行业）
WATCHLIST = [
    ("sh600519", "贵州茅台", "白酒"),
    ("sz000858", "五粮液", "白酒"),
    ("sz300750", "宁德时代", "新能源"),
    ("sz002594", "比亚迪", "新能源车"),
    ("sh601398", "工商银行", "银行"),
    ("sh600036", "招商银行", "银行"),
    ("sh601318", "中国平安", "保险"),
    ("sz000002", "万科A", "地产"),
    ("sh688981", "中芯国际", "芯片"),
    ("sz002371", "北方华创", "芯片"),
    ("sz300059", "东方财富", "券商"),
    ("sh600030", "中信证券", "券商"),
    ("sz000651", "格力电器", "家电"),
    ("sz000333", "美的集团", "家电"),
    ("sh600276", "恒瑞医药", "医药"),
    ("sz300760", "迈瑞医疗", "医疗器械"),
    ("sh601899", "紫金矿业", "有色"),
    ("sz002230", "科大讯飞", "AI"),
    ("sh600900", "长江电力", "电力"),
    ("sz300274", "阳光电源", "光伏"),
    ("sh600809", "山西汾酒", "白酒"),
    ("sz002475", "立讯精密", "消费电子"),
    ("sh601857", "中国石油", "石油"),
    ("sz000063", "中兴通讯", "通信"),
    ("sh600585", "海螺水泥", "建材"),
]

# 主要大盘指数代码
INDEX_CODES = {
    "sh000001": "上证指数",
    "sz399001": "深证成指",
    "sz399006": "创业板指",
    "sh000688": "科创50",
}


def _parse_sina_response(text: str) -> dict[str, dict]:
    """
    解析新浪行情 API 返回的 JS 变量格式。
    格式: var hq_str_CODE="名称,今开,昨收,现价,最高,最低,...,日期,时间,...";
    返回: {code: {name, open, prev_close, price, high, low, volume, amount, change_pct}}
    """
    results = {}
    pattern = r'var hq_str_(\w+)="([^"]*)"'
    for match in re.finditer(pattern, text):
        code = match.group(1)
        fields = match.group(2).split(",")
        if len(fields) < 32:
            continue
        results[code] = {
            "name": fields[0],
            "open": _safe_float(fields[1]),
            "prev_close": _safe_float(fields[2]),
            "price": _safe_float(fields[3]),
            "high": _safe_float(fields[4]),
            "low": _safe_float(fields[5]),
            "volume": _safe_float(fields[8]),
            "amount": _safe_float(fields[9]),
            "date": fields[30],
        }
    return results


def _fetch_quotes(codes: list[str]) -> str:
    """从新浪 API 批量获取行情数据"""
    import urllib.request
    url = SINA_API + ",".join(codes)
    req = urllib.request.Request(url, headers=SINA_HEADERS)
    with urllib.request.urlopen(req, timeout=10) as resp:
        raw = resp.read()
        # 新浪返回 GBK 编码
        try:
            return raw.decode("gbk")
        except (UnicodeDecodeError, LookupError):
            return raw.decode("utf-8", errors="replace")


def fetch_market_data() -> dict:
    """
    获取原始市场数据：指数、关注列表行情/宽度/板块统计、财经头条。
    基于新浪财经公开 API，无频率限制。

    Returns:
        dict: {indices, hot_stocks, laggard_stocks, market_breadth,
               sector_stats, news_headlines, fetched_at}
    """
    result = {
        "indices": [],
        "hot_stocks": [],
        "laggard_stocks": [],
        "market_breadth": {},
        "sector_stats": [],
        "news_headlines": [],
        "fetched_at": datetime.now().isoformat(timespec="seconds"),
    }

    # ---- 指数行情 ----
    try:
        text = _fetch_quotes(list(INDEX_CODES.keys()))
        parsed = _parse_sina_response(text)
        for code, name in INDEX_CODES.items():
            if code in parsed:
                d = parsed[code]
                prev = d["prev_close"]
                price = d["price"]
                change_pct = ((price - prev) / prev * 100) if prev > 0 else 0
                result["indices"].append({
                    "name": name,
                    "code": code,
                    "price": price,
                    "open": d["open"],
                    "prev_close": prev,
                    "high": d["high"],
                    "low": d["low"],
                    "volume": d["volume"],
                    "amount": d["amount"],
                    "change_pct": round(change_pct, 2),
                    "change_amount": round(price - prev, 2),
                    "from_open_pct": _change_pct(price, d["open"]),
                    "amplitude_pct": _amplitude_pct(d["high"], d["low"], prev),
                    "range_position_pct": _range_position(price, d["low"], d["high"]),
                })
    except Exception as e:
        print(f"[MarketService] 获取指数行情失败: {e}")

    # ---- 热门个股 ----
    try:
        watch_codes = [c for c, _, _ in WATCHLIST]
        text = _fetch_quotes(watch_codes)
        parsed = _parse_sina_response(text)
        stocks = []
        for code, name, sector in WATCHLIST:
            if code in parsed:
                d = parsed[code]
                prev = d["prev_close"]
                price = d["price"]
                change_pct = ((price - prev) / prev * 100) if prev > 0 else 0
                stocks.append({
                    "code": code[2:],  # 去掉 sh/sz 前缀
                    "name": name,
                    "sector": sector,
                    "price": price,
                    "open": d["open"],
                    "prev_close": prev,
                    "high": d["high"],
                    "low": d["low"],
                    "change_pct": round(change_pct, 2),
                    "from_open_pct": _change_pct(price, d["open"]),
                    "amplitude_pct": _amplitude_pct(d["high"], d["low"], prev),
                    "range_position_pct": _range_position(price, d["low"], d["high"]),
                    "volume": d["volume"],
                    "amount": d["amount"],
                })
        # 按涨跌幅排序，同时保留上涨与下跌样本，避免只把强势股交给 LLM。
        stocks.sort(key=lambda x: x["change_pct"], reverse=True)
        result["hot_stocks"] = stocks[:10]
        result["laggard_stocks"] = list(reversed(stocks[-5:]))
        result["market_breadth"] = _market_breadth(stocks)
        result["sector_stats"] = _sector_statistics(stocks)
    except Exception as e:
        print(f"[MarketService] 获取个股行情失败: {e}")

    # Reuse dated HIGH events from the homepage; do not launch a second news search.
    try:
        from event_trigger.archive import NewsArchive
        result["news_headlines"], _ = NewsArchive().recent()
    except Exception as e:
        print(f"[MarketService] 获取财经头条失败: {e}")

    return result


def generate_ai_analysis(market_data: dict) -> dict:
    """
    使用 LLM 对市场数据生成 AI 分析。

    Args:
        market_data: fetch_market_data() 的返回结果

    Returns:
        dict: {market_summary, index_commentary, sector_analysis,
               hot_stock_recommendations: [{ticker, name, reason, risk}],
               risk_warnings: [str]}
    """
    from config.runtime import runtime_config
    config = runtime_config.snapshot()
    if not config.api_key:
        return _fallback_analysis(market_data)
    client = OpenAI(base_url=config.base_url, api_key=config.api_key, timeout=config.timeout, max_retries=0)

    system_prompt = (
        "你是一位严谨的A股市场观察员。请基于提供的当日行情快照解释市场表现。"
        "必须区分可观测数据与推断：成交额不等于资金净流入，新闻标题不证明涨跌因果，"
        "预设关注列表也不代表A股全市场。没有历史序列时不得声称已确认中长期技术趋势。"
        "个股部分只做活跃度与风险观察，不发布买入、卖出或收益承诺。"
        "分析风格专业、简洁、易懂，用中文输出。"
        "请严格按 JSON 格式回复，不要包含任何其他文字。"
    )

    user_prompt = _serialize_market_data(market_data)

    try:
        from agent.context import ContextManager, TokenBudget
        context = ContextManager(TokenBudget.configured(config.model, config.base_url), label="用户盘面解读")
        response = context.call(client,
            model=config.model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            tools=False,
            temperature=config.temperature,
        )
        content = response.choices[0].message.content or "{}"
        content = content.strip()
        if content.startswith("```"):
            lines = content.split("\n")
            content = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])
        parsed = json.loads(content)
        if not isinstance(parsed, dict):
            raise ValueError("LLM 返回结果不是 JSON 对象")
        return parsed
    except json.JSONDecodeError as e:
        print(f"[MarketService] LLM 返回非 JSON 格式: {e}")
        return _fallback_analysis(market_data)
    except Exception as e:
        print(f"[MarketService] LLM 分析失败: {e}")
        return _fallback_analysis(market_data)


def get_cached_market_analysis(force_refresh: bool = False, *, cache_only: bool = False) -> dict:
    """
    获取市场分析结果（带缓存）。

    Args:
        force_refresh: 是否强制刷新，跳过缓存

    Returns:
        dict: {market_data, ai_analysis, cached_at, is_cached}
    """
    _ensure_data_dir()

    from config.runtime import runtime_config
    config = runtime_config.snapshot()
    if not force_refresh and CACHE_FILE.exists():
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                cached = json.load(f)
            cached_at = cached.get("cached_at", "")
            if cached.get("schema_version") != MARKET_CACHE_SCHEMA_VERSION:
                cached_at = ""
            if cached_at:
                cache_time = datetime.fromisoformat(cached_at)
                age = (datetime.now() - cache_time).total_seconds()
                if cache_only or age < CACHE_TTL_SECONDS:
                    cached["is_cached"] = True
                    cached["is_stale"] = age >= CACHE_TTL_SECONDS
                    return cached
        except Exception as e:
            print(f"[MarketService] 读取缓存失败: {e}")

    if cache_only:
        return {"market_data": {}, "ai_analysis": {"market_summary": "尚未生成盘面解读，点击「更新行情与解读」开始。"},
                "cached_at": "", "is_cached": False}
    print("[今日盘面] 来源：用户更新行情与解读")
    market_data = fetch_market_data()
    ai_analysis = generate_ai_analysis(market_data)

    payload = {
        "schema_version": MARKET_CACHE_SCHEMA_VERSION,
        "market_data": market_data,
        "ai_analysis": ai_analysis,
        "cached_at": datetime.now().isoformat(timespec="seconds"),
        "is_cached": False,
    }

    try:
        _atomic_write(CACHE_FILE, payload)
    except Exception as e:
        print(f"[MarketService] 写入缓存失败: {e}")

    return payload


# ============================================================
# 辅助函数
# ============================================================

def _safe_float(val, default=0.0) -> float:
    try:
        return float(val)
    except (ValueError, TypeError):
        return default


def _change_pct(current: float, base: float) -> float:
    """Return a bounded two-decimal percentage change when the base is valid."""
    return round((current - base) / base * 100, 2) if base else 0.0


def _amplitude_pct(high: float, low: float, prev_close: float) -> float:
    """Return today's high-low range as a percentage of previous close."""
    return round((high - low) / prev_close * 100, 2) if prev_close else 0.0


def _range_position(price: float, low: float, high: float) -> float | None:
    """Position of the current price inside today's range: 0=low, 100=high."""
    width = high - low
    if width <= 0:
        return None
    return round(min(100.0, max(0.0, (price - low) / width * 100)), 2)


def _market_breadth(stocks: list[dict]) -> dict:
    changes = [float(item.get("change_pct", 0)) for item in stocks]
    if not changes:
        return {}
    ordered = sorted(changes)
    mid = len(ordered) // 2
    median = ((ordered[mid - 1] + ordered[mid]) / 2
              if len(ordered) % 2 == 0 else ordered[mid])
    return {
        "sample_size": len(stocks),
        "advancers": sum(value > 0 for value in changes),
        "decliners": sum(value < 0 for value in changes),
        "flat": sum(value == 0 for value in changes),
        "average_change_pct": round(sum(changes) / len(changes), 2),
        "median_change_pct": round(median, 2),
        "total_amount": sum(float(item.get("amount") or 0) for item in stocks),
        "scope_note": "仅统计项目预设关注列表，不代表A股全市场宽度",
    }


def _sector_statistics(stocks: list[dict]) -> list[dict]:
    grouped: dict[str, dict] = {}
    for item in stocks:
        sector = str(item.get("sector") or "其他")
        bucket = grouped.setdefault(sector, {
            "sector": sector,
            "sample_size": 0,
            "advancers": 0,
            "decliners": 0,
            "change_sum": 0.0,
            "total_amount": 0.0,
        })
        change = float(item.get("change_pct") or 0)
        bucket["sample_size"] += 1
        bucket["advancers"] += int(change > 0)
        bucket["decliners"] += int(change < 0)
        bucket["change_sum"] += change
        bucket["total_amount"] += float(item.get("amount") or 0)

    results = []
    for bucket in grouped.values():
        count = bucket["sample_size"]
        change_sum = bucket["change_sum"]
        results.append({
            "sector": bucket["sector"],
            "advancers": bucket["advancers"],
            "decliners": bucket["decliners"],
            "sample_size": count,
            "average_change_pct": round(change_sum / count, 2),
            "total_amount": round(bucket["total_amount"], 2),
        })
    return sorted(results, key=lambda item: item["average_change_pct"], reverse=True)


def _serialize_market_data(md: dict) -> str:
    """将市场数据序列化为 LLM 友好的文本"""
    lines = [
        "以下是A股市场的一次行情快照，请只依据给定数据进行分析：",
        f"采集时间：{md.get('fetched_at') or '未知'}",
        "数据边界：指数为当日快照；个股宽度和板块统计仅覆盖项目预设关注列表。",
        "成交额只能表示交易活跃度，不能当作资金净流入。\n",
    ]

    if md.get("indices"):
        lines.append("## 大盘指数")
        for idx in md["indices"]:
            change = idx.get("change_pct", 0)
            sign = "+" if change > 0 else ""
            lines.append(
                f"- {idx['name']}({idx['code']}): {idx['price']:.2f}, "
                f"昨收 {idx.get('prev_close', 0):.2f}, 今开 {idx.get('open', 0):.2f}, "
                f"最高/最低 {idx.get('high', 0):.2f}/{idx.get('low', 0):.2f}, "
                f"涨跌幅 {sign}{change:.2f}%, 较开盘 {idx.get('from_open_pct', 0):+.2f}%, "
                f"振幅 {idx.get('amplitude_pct', 0):.2f}%, "
                f"日内区间位置 {_display_pct(idx.get('range_position_pct'))}, "
                f"成交额 {idx.get('amount', 0)/1e8:.1f}亿"
            )
        lines.append("")

    breadth = md.get("market_breadth") or {}
    if breadth:
        lines.extend([
            "## 关注列表市场宽度",
            (
                f"- 样本 {breadth.get('sample_size', 0)} 只；"
                f"上涨 {breadth.get('advancers', 0)}、下跌 {breadth.get('decliners', 0)}、"
                f"平盘 {breadth.get('flat', 0)}；平均涨跌 {breadth.get('average_change_pct', 0):+.2f}%，"
                f"中位数 {breadth.get('median_change_pct', 0):+.2f}%；"
                f"样本总成交额 {breadth.get('total_amount', 0)/1e8:.1f}亿。"
            ),
            f"- 口径提醒：{breadth.get('scope_note', '仅代表预设关注列表。')}",
            "",
        ])

    if md.get("sector_stats"):
        lines.append("## 关注列表板块表现")
        for item in md["sector_stats"]:
            lines.append(
                f"- {item.get('sector', '其他')}: 样本 {item.get('sample_size', 0)} 只，"
                f"上涨/下跌 {item.get('advancers', 0)}/{item.get('decliners', 0)}，"
                f"平均涨跌 {item.get('average_change_pct', 0):+.2f}%，"
                f"成交额 {item.get('total_amount', 0)/1e8:.1f}亿"
            )
        lines.append("")

    if md.get("hot_stocks"):
        lines.append("## 关注列表涨幅居前个股")
        for hs in md["hot_stocks"][:10]:
            change = hs.get("change_pct", 0)
            sign = "+" if change > 0 else ""
            lines.append(
                f"- [{hs.get('sector', '')}] {hs['name']}({hs['code']}): "
                f"{hs['price']:.2f}, 涨跌幅 {sign}{change:.2f}%, "
                f"较开盘 {hs.get('from_open_pct', 0):+.2f}%, "
                f"振幅 {hs.get('amplitude_pct', 0):.2f}%, "
                f"日内区间位置 {_display_pct(hs.get('range_position_pct'))}, "
                f"成交量 {hs.get('volume', 0):.0f}, 成交额 {hs.get('amount', 0)/1e8:.1f}亿"
            )
        lines.append("")

    if md.get("laggard_stocks"):
        lines.append("## 关注列表跌幅居前个股")
        for hs in md["laggard_stocks"][:5]:
            lines.append(
                f"- [{hs.get('sector', '')}] {hs['name']}({hs['code']}): "
                f"{hs.get('price', 0):.2f}, 涨跌幅 {hs.get('change_pct', 0):+.2f}%, "
                f"成交额 {hs.get('amount', 0)/1e8:.1f}亿"
            )
        lines.append("")

    if md.get("news_headlines"):
        lines.append("## 近五日重要新闻（仅作背景，不代表今日发生，也不能仅凭标题归因行情）")
        for i, news in enumerate(md["news_headlines"][:10], 1):
            lines.append(f"{i}. [{news.get('source', '')}] {news.get('published_at', '时间未知')} {news.get('title', '')}")
        lines.append("")

    lines.append("\n请输出以下JSON格式的分析结果（严格JSON，不要markdown代码块）：")
    lines.append(json.dumps({
        "market_summary": "当日市场一句话总览（50字以内）",
        "index_commentary": "指数当日走势解读（100-200字）：结合开收、高低、振幅和区间位置描述强弱；不得虚构历史技术趋势或确定性涨跌原因",
        "sector_analysis": "关注列表板块表现（100-200字）：结合上涨家数、平均涨跌与成交额描述样本差异；不得把成交额称作资金净流入",
        "hot_stock_recommendations": [
            {"ticker": "股票代码", "name": "股票名称", "reason": "入选活跃观察的客观原因（涨跌幅、振幅、成交量或成交额）", "risk": "数据边界和波动风险提示"}
        ],
        "risk_warnings": ["风险因素1", "风险因素2", "风险因素3"],
    }, ensure_ascii=False, indent=2))

    return "\n".join(lines)


def _display_pct(value) -> str:
    return "未知" if value is None else f"{float(value):.1f}%"


def _fallback_analysis(market_data: dict) -> dict:
    """LLM 不可用时的降级分析"""
    idx_summary = ""
    if market_data.get("indices"):
        ups = sum(1 for i in market_data["indices"] if i.get("change_pct", 0) > 0)
        downs = len(market_data["indices"]) - ups
        idx_summary = f"主要指数中 {ups} 个上涨，{downs} 个下跌"

    hot_stocks = market_data.get("hot_stocks") or []
    top_names = [hs["name"] for hs in hot_stocks[:3]]
    hot_recommendations = [
        {
            "ticker": hs.get("code", ""),
            "name": hs.get("name", ""),
            "reason": f"关注列表中涨幅 {hs.get('change_pct', 0):+.2f}%，属于{hs.get('sector', '')}板块",
            "risk": "仅为当日关注列表行情快照，注意价格波动与样本范围限制",
        }
        for hs in hot_stocks[:5]
    ]

    return {
        "market_summary": (
            f"今日A股市场{idx_summary}。"
            f"涨幅居前: {', '.join(top_names) if top_names else '暂无数据'}。"
        ),
        "index_commentary": "（AI 分析暂时不可用，请点击刷新按钮重试）",
        "sector_analysis": "（AI 分析暂时不可用，请点击刷新按钮重试）",
        "hot_stock_recommendations": hot_recommendations,
        "risk_warnings": ["市场有风险，投资需谨慎", "以上分析仅供参考，不构成投资建议"],
    }
