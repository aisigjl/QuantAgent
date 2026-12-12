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
from web.utils.persistence import _atomic_write, _ensure_data_dir, get_data_dir, load_settings

CACHE_FILE = get_data_dir() / "market_cache.json"
CACHE_TTL_SECONDS = 30 * 60  # 30 minutes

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
    获取原始市场数据：指数、热门个股、财经头条。
    基于新浪财经公开 API，无频率限制。

    Returns:
        dict: {indices, hot_stocks, news_headlines, fetched_at}
    """
    result = {
        "indices": [],
        "hot_stocks": [],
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
                    "change_pct": round(change_pct, 2),
                    "change_amount": round(price - prev, 2),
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
                    "change_pct": round(change_pct, 2),
                    "volume": d["volume"],
                    "amount": d["amount"],
                })
        # 按涨跌幅排序，取 Top10 + Bottom5
        stocks.sort(key=lambda x: x["change_pct"], reverse=True)
        result["hot_stocks"] = stocks[:10]
    except Exception as e:
        print(f"[MarketService] 获取个股行情失败: {e}")

    if not result["indices"] or not result["hot_stocks"]:
        import requests
        codes = list(INDEX_CODES) + [code for code, _, _ in WATCHLIST]
        try:
            response = requests.get("https://qt.gtimg.cn/q=" + ",".join(codes), timeout=6)
            response.raise_for_status()
            indices, stocks = [], []
            for line in response.content.decode("gbk", errors="replace").splitlines():
                key, _, raw = line.partition("=")
                code = key.strip().removeprefix("v_")
                fields = raw.strip('";').split("~")
                if code not in codes or len(fields) < 33 or not fields[3]:
                    continue
                row = dict(code=code, name=INDEX_CODES.get(code, fields[1]),
                           price=float(fields[3]), change_pct=float(fields[32] or 0))
                (indices if code in INDEX_CODES else stocks).append(row)
            result["indices"] = result["indices"] or indices
            result["hot_stocks"] = result["hot_stocks"] or sorted(stocks, key=lambda r: r["change_pct"], reverse=True)[:10]
        except (requests.RequestException, ValueError) as exc:
            print(f"[MarketService] 备用行情源暂不可用: {type(exc).__name__}")

    # ---- 财经头条 ----
    try:
        from skills.web_sources import search_financial_web
        news = search_financial_web("A股 大盘 行情", top_k=10)
        if news.get("success"):
            for item in news.get("results", []):
                result["news_headlines"].append({
                    "title": item.get("title", ""),
                    "source": item.get("source", ""),
                    "url": item.get("url", ""),
                })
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
    saved = load_settings()
    api_key = saved.get("llm_api_key", "")
    base_url = saved.get("llm_base_url") or settings.LLM_BASE_URL
    model = saved.get("llm_model") or settings.LLM_MODEL
    if not api_key:
        result = _fallback_analysis(market_data)
        result.setdefault("risk_warnings", []).append("模型凭据尚未配置，当前展示行情与规则摘要。")
        return result
    client = OpenAI(base_url=base_url, api_key=api_key)

    system_prompt = (
        "你是一位资深A股市场分析师，拥有20年从业经验。"
        "你擅长从大盘指数、板块轮动、资金流向中识别市场机会和风险。"
        "你的分析风格专业、简洁、有洞察力，用中文输出。"
        "请严格按 JSON 格式回复，不要包含任何其他文字。"
    )

    user_prompt = _serialize_market_data(market_data)

    try:
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            timeout=90,
            temperature=saved.get("temperature",0.3),
        )
        content = response.choices[0].message.content or "{}"
        content = content.strip()
        if content.startswith("```"):
            lines = content.split("\n")
            content = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])
        return json.loads(content)
    except json.JSONDecodeError as e:
        print(f"[MarketService] LLM 返回非 JSON 格式: {e}")
        return _fallback_analysis(market_data)
    except Exception as e:
        print(f"[MarketService] LLM 分析失败: {type(e).__name__}")
        result = _fallback_analysis(market_data)
        result.setdefault("risk_warnings", []).append(f"模型请求失败（{getattr(e, 'status_code', None) or type(e).__name__}），当前显示规则摘要。")
        return result


def get_cached_market_analysis(force_refresh: bool = False, cache_only: bool = False, analyze: bool = True, analyze_cached: bool = False, observations: dict | None = None) -> dict:
    """
    获取市场分析结果（带缓存）。

    Args:
        force_refresh: 是否强制刷新，跳过缓存

    Returns:
        dict: {market_data, ai_analysis, cached_at, is_cached}
    """
    _ensure_data_dir()

    if not force_refresh and not analyze_cached and CACHE_FILE.exists():
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                cached = json.load(f)
            cached_at = cached.get("cached_at", "")
            if cached_at:
                cache_time = datetime.fromisoformat(cached_at)
                age = (datetime.now() - cache_time).total_seconds()
                if age < CACHE_TTL_SECONDS or cache_only:
                    cached["is_cached"] = True
                    cached["is_stale"] = age >= CACHE_TTL_SECONDS
                    return cached
        except Exception as e:
            print(f"[MarketService] 读取缓存失败: {e}")

    if cache_only:
        return {"market_data": {}, "ai_analysis": {"market_summary": "暂无缓存，请点击刷新数据与分析。"},
                "cached_at": "", "is_cached": True, "cache_missing": True}

    if analyze_cached:
        if not CACHE_FILE.exists():
            raise ValueError('请先刷新行情，再分析已有行情。')
        cached = json.loads(CACHE_FILE.read_text(encoding='utf-8'))
        market_data = cached.get('market_data', {})
        if not market_data:
            raise ValueError('缓存没有可分析的行情，请先刷新行情。')
    else:
        market_data = fetch_market_data()
    if observations: market_data={**market_data,**observations}
    ai_analysis = generate_ai_analysis(market_data) if analyze else {'market_summary':'行情已更新，尚未调用模型分析。'}

    payload = {
        "market_data": market_data,
        "ai_analysis": ai_analysis,
        "cached_at": cached["cached_at"] if analyze_cached else datetime.now().isoformat(timespec="seconds"),
        "analysis_at": datetime.now().isoformat(timespec="seconds") if analyze else None,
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


def _serialize_market_data(md: dict) -> str:
    """将市场数据序列化为 LLM 友好的文本"""
    lines = ["以下是今日A股市场实时数据，请基于这些数据进行专业分析：\n"]

    if md.get("indices"):
        lines.append("## 大盘指数")
        for idx in md["indices"]:
            change = idx.get("change_pct", 0)
            sign = "+" if change > 0 else ""
            lines.append(
                f"- {idx['name']}({idx['code']}): {idx['price']:.2f}, "
                f"涨跌幅 {sign}{change:.2f}%"
            )
        lines.append("")

    if md.get("hot_stocks"):
        lines.append("## 热门个股（涨跌幅排序）")
        for hs in md["hot_stocks"][:10]:
            change = hs.get("change_pct", 0)
            sign = "+" if change > 0 else ""
            lines.append(
                f"- [{hs.get('sector', '')}] {hs['name']}({hs['code']}): "
                f"{hs['price']:.2f}, 涨跌幅 {sign}{change:.2f}%, "
                f"成交额 {hs.get('amount', 0)/1e8:.1f}亿"
            )
        lines.append("")

    for anchor in md.get("macro_anchors",[]):
        lines.append(f"海外与大宗：{anchor['name']} {anchor['change_pct']}% · {anchor['as_of_time']}")
    if md.get("news_headlines"):
        lines.append("## 今日财经头条")
        for i, news in enumerate(md["news_headlines"], 1):
            lines.append(f"{i}. [{news.get('source', '')}] {news.get('title', '')}")
        lines.append("")

    lines.append("\n请输出以下JSON格式的分析结果（严格JSON，不要markdown代码块）：")
    lines.append(json.dumps({
        "market_summary": "当日市场一句话总览（50字以内）",
        "index_commentary": "对各指数的技术点评（100-200字），分析涨跌原因和趋势",
        "sector_analysis": "从热门个股的行业分布分析板块轮动和资金流向（100-200字）",
        "hot_stock_recommendations": [
            {"ticker": "股票代码", "name": "股票名称", "reason": "推荐理由（从涨跌幅、成交量和行业热度角度）", "risk": "风险提示"}
        ],
        "risk_warnings": ["风险因素1", "风险因素2", "风险因素3"],
    }, ensure_ascii=False, indent=2))

    return "\n".join(lines)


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
            "reason": f"涨幅 {hs.get('change_pct', 0):+.2f}%，属于{hs.get('sector', '')}板块",
            "risk": "注意市场波动风险",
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
