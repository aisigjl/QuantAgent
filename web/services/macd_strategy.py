"""
MACD 短线共振策略引擎（完整版）
--------------------------------
行业与个股 MACD 金叉共振 + 大盘过滤 + 分级止盈止损 + 移动止盈 + 仓位管理

数据源：Sina（沪深300+行业K线） + stockdb（个股+成分股映射）
"""

import math
import sys as _sys
import urllib.request
import json
from datetime import datetime, timedelta
from typing import Any

# ---- stockdb 路径 ----
for p in ("E:/Desktop/stockdb/stockdb/pybao",
           "E:/Desktop/free-stockdb-windows-v0.2.1-more-power/stockdb/pybao"):
    if p not in _sys.path and __import__("os").path.isdir(p):
        _sys.path.insert(0, p)

_SINA_H = {"Referer": "https://finance.sina.com.cn"}

# ============================================================
# 技术指标
# ============================================================

def _ema(s: list[float], p: int) -> list[float]:
    if len(s) < p: return [float("nan")] * len(s)
    r = [float("nan")] * len(s)
    r[p - 1] = sum(s[:p]) / p
    a = 2.0 / (p + 1)
    for i in range(p, len(s)): r[i] = a * s[i] + (1 - a) * r[i - 1]
    return r

def _macd(closes: list[float]) -> dict:
    e12, e26 = _ema(closes, 12), _ema(closes, 26)
    dif = [e12[i] - e26[i] if not (math.isnan(e12[i]) or math.isnan(e26[i])) else float("nan")
           for i in range(len(closes))]
    dea = _ema([x if not math.isnan(x) else 0 for x in dif], 9)
    bar = [2 * (dif[i] - dea[i]) if not (math.isnan(dif[i]) or math.isnan(dea[i])) else float("nan")
           for i in range(len(closes))]
    return {"dif": dif, "dea": dea, "bar": bar}

def _rsi(closes: list[float], period: int = 14) -> list[float]:
    if len(closes) <= period: return [float("nan")] * len(closes)
    r = [float("nan")] * len(closes)
    g = [max(closes[i] - closes[i - 1], 0) for i in range(1, len(closes))]
    l = [max(closes[i - 1] - closes[i], 0) for i in range(1, len(closes))]
    ag, al = sum(g[:period]) / period, sum(l[:period]) / period
    r[period] = 100 - 100 / (1 + ag / al) if al > 0 else 100.0
    for i in range(period + 1, len(closes)):
        ag = (ag * (period - 1) + g[i - 1]) / period
        al = (al * (period - 1) + l[i - 1]) / period
        rs = ag / al if al > 0 else float("inf")
        r[i] = 100 - 100 / (1 + rs) if al > 0 else 100.0
    return r

def _ma(s: list[float], p: int) -> list[float]:
    r = [float("nan")] * len(s)
    for i in range(p - 1, len(s)): r[i] = sum(s[i - p + 1:i + 1]) / p
    return r

# ============================================================
# Sina 数据获取
# ============================================================

def _sina_kline(symbol: str, datalen: int = 200) -> list[dict]:
    """从 Sina 获取日K线。返回 [{date,open,high,low,close,volume},...]"""
    url = (f"https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
           f"CN_MarketData.getKLineData?symbol={symbol}&scale=240&datalen={datalen}")
    try:
        req = urllib.request.Request(url, headers=_SINA_H)
        data = json.loads(urllib.request.urlopen(req, timeout=10).read())
        records = []
        for row in data:
            records.append({"date": row.get("day", ""),
                            "open": float(row.get("open", 0)),
                            "high": float(row.get("high", 0)),
                            "low": float(row.get("low", 0)),
                            "close": float(row.get("close", 0)),
                            "volume": float(row.get("volume", 0))})
        return sorted(records, key=lambda r: r["date"])
    except Exception as e:
        print(f"[MACD] Sina {symbol} 获取失败: {e}")
        return []


# ============================================================
# SW2 行业指数构建（stockdb 流通市值加权，申万官方方法）
# ============================================================

def _build_sw2_indices(start: str, end: str, progress_cb=None) -> dict[str, dict]:
    """
    为所有 SW2 行业构建流通市值加权指数。
    返回 {sw2_name: {"members": [codes], "data": [{date,open,high,low,close},...],
                     "dif":[...], "dea":[...], "bar":[...]}, ...}
    """
    from stock_sdk import StockDBClient
    from zb_core import ZHISHU

    _load_sw2_members()
    if not _sw2_members_cache:
        return {}

    client = StockDBClient()
    sd = start.replace("-", ""); ed = end.replace("-", "")
    indices = {}
    total = len(_sw2_members_cache)

    for idx, (name, member_codes) in enumerate(_sw2_members_cache.items()):
        if len(member_codes) < 3:
            continue
        try:
            raw_data = client.get_data(member_codes, sd, ed, frequency="1d",
                fields="date,open,high,low,close,volume,amount,float_mv,total_mv", fq="qfq")
            ci, ds, op, hi, lo, cl, vo, am, fm, tm = [],[],[],[],[],[],[],[],[],[]
            for i, code in enumerate(member_codes):
                rows = sorted((r for r in raw_data.get(code, []) if r and r[0] is not None),
                              key=lambda r: int(r[0]))
                for r in rows:
                    ci.append(i); ds.append(int(r[0]))
                    op.append(float(r[1] or 0)); hi.append(float(r[2] or 0))
                    lo.append(float(r[3] or 0)); cl.append(float(r[4] or 0))
                    vo.append(float(r[5] or 0)); am.append(float(r[6] or 0))
                    fm.append(float(r[7] or 0)); tm.append(float(r[8] or 0))
            if len(ds) < 26: continue
            raw = ZHISHU(ci, ds, op, hi, lo, cl, vo, am, fm, tm, method=2, base=1000)
            data = []
            for i in range(len(raw[0])):
                d = str(raw[0][i])
                data.append({"date": f"{d[:4]}-{d[4:6]}-{d[6:8]}",
                             "open": raw[1][i], "high": raw[2][i], "low": raw[3][i],
                             "close": raw[4][i], "volume": raw[5][i]})
            closes = [r["close"] for r in data]
            m = _macd(closes)
            indices[name] = {"members": member_codes, "data": data,
                             "date_idx": {r["date"]: i for i, r in enumerate(data)},
                             "dif": m["dif"], "dea": m["dea"], "bar": m["bar"]}
        except Exception as e:
            print(f"[MACD] SW2 {name} 指数构建失败: {e}")
        if progress_cb and idx % 20 == 0:
            progress_cb(idx + 1, total, name)
    if progress_cb:
        progress_cb(total, total, "完成")
    print(f"[MACD] 成功构建 {len(indices)}/{total} 个 SW2 行业指数")
    return indices


# ============================================================
# stockdb 数据获取
# ============================================================

def _rd():
    from stockdb import rd
    return rd


def _batch_kline(codes: list[str], start: str, end: str) -> dict[str, list[dict]]:
    """批量获取个股日K"""
    try:
        rd_obj = _rd()
    except Exception:
        return {}
    result = {}
    sd = int(start.replace("-", "")); ed = int(end.replace("-", ""))
    for b in range(0, len(codes), 200):
        batch = codes[b:b + 200]
        try:
            pp = rd_obj.pipe()
            for c in batch: pp.mget("日k", str(c), f"{sd}>{ed}")
            raw = pp.do()
            if raw is None: continue
            if not isinstance(raw, list): raw = [raw]
            for code, items in zip(batch, raw):
                records = []
                for item in (items if isinstance(items, list) else [items]):
                    rec = item[1] if isinstance(item, (list, tuple)) and len(item) > 1 else (
                        item if isinstance(item, dict) else {})
                    d = rec.get("date", 0); ds = str(d)
                    records.append({
                        "date": f"{ds[:4]}-{ds[4:6]}-{ds[6:8]}",
                        "open": float(rec.get("open", 0)), "high": float(rec.get("high", 0)),
                        "low": float(rec.get("low", 0)), "close": float(rec.get("close", 0)),
                        "volume": float(rec.get("volume", 0)),
                        "pre_close": float(rec.get("pre_close", 0)),
                        "is_st": rec.get("is_st", False), "name": rec.get("name", ""),
                    })
                result[code] = sorted(records, key=lambda r: r["date"])
        except Exception as e:
            print(f"[MACD] batch {len(batch)} failed: {e}")
    return result


# ============================================================
# 行业成分股映射（stockdb SW2 → 代码列表）
# ============================================================

_sw2_members_cache: dict[str, list[str]] | None = None
_sw2_name_cache: dict[str, str] = {}  # code → sw2_name


def _load_sw2_members():
    """加载 SW2 行业→成分股列表"""
    global _sw2_members_cache, _sw2_name_cache
    if _sw2_members_cache is not None:
        return
    _sw2_members_cache = {}
    try:
        rd_obj = _rd()
        raw = rd_obj.get("板块*")
        for item in list(raw):
            rec = item[1] if isinstance(item, (list, tuple)) and len(item) > 1 else item
            if isinstance(rec, dict) and rec.get("source") == "sw" and rec.get("type") == "sw_2":
                name = rec.get("name", "")
                symbols = [str(s) for s in rec.get("symbols", [])]
                if name and symbols:
                    _sw2_members_cache[name] = symbols
                    for s in symbols:
                        if s not in _sw2_name_cache:
                            _sw2_name_cache[s] = name
        print(f"[MACD] 加载 {len(_sw2_members_cache)} 个 SW2 行业, {len(_sw2_name_cache)} 只股票映射")
    except Exception as e:
        print(f"[MACD] SW2 加载失败: {e}")


def _get_stock_sw2(code: str) -> str:
    """单只股票的 SW2 行业名"""
    return _sw2_name_cache.get(code, "未知")


# ============================================================
# 主回测
# ============================================================

def run_macd_backtest(
    start_date: str, end_date: str,
    stock_scope: str = "all",
    vol_confirm_mult: float = 1.0,
    stop_loss_pct: float = -8.0,
    take_profit_pct: float = 10.0,
    max_positions: int = 5,
    progress_cb=None,
) -> dict:
    from web.services.screener_service import get_a_share_list
    import numpy as np

    exclude_gem = stock_scope == "exclude_gem_star"
    capital = 1_000_000
    buy_commission = 0.0003
    sell_commission = 0.0013

    # ---- 1. 沪深300 ----
    if progress_cb: progress_cb(0, 5, "Sina 获取沪深300...")
    hs300 = _sina_kline("sh000300", datalen=1500)
    if len(hs300) < 26: return {"error": "沪深300数据不足"}
    hs300_map = {r["date"]: i for i, r in enumerate(hs300)}
    hs300_closes = [r["close"] for r in hs300]
    hs300_ma20 = _ma(hs300_closes, 20)

    # ---- 2. SW2 行业指数（自建，流通市值加权） ----
    if progress_cb: progress_cb(1, 5, "构建 SW2 行业指数...")
    _load_sw2_members()
    industries = _build_sw2_indices(start_date, end_date)

    # ---- 3. 全市场个股数据（行业成分股直接来自 SW2） ----
    if progress_cb: progress_cb(2, 5, "收集候选股票...")
    all_codes = set()
    for ind_data in industries.values():
        all_codes.update(ind_data.get("members", []))
    all_codes = sorted(all_codes)
    if exclude_gem:
        all_codes = [c for c in all_codes if not c.startswith(("300", "301", "688", "689"))]
    print(f"[MACD] 候选股池: {len(all_codes)} 只")

    if progress_cb: progress_cb(3, 5, f"获取 {len(all_codes)} 只个股数据...")
    stock_raw = _batch_kline(all_codes, start_date, end_date)

    # ---- 5. 预计算个股指标 ----
    if progress_cb: progress_cb(4, 5, "计算技术指标...")
    stock_sigs = {}
    for code, records in stock_raw.items():
        if len(records) < 26: continue
        c = [r["close"] for r in records]; v = [r["volume"] for r in records]
        m = _macd(c); rsi_v = _rsi(c); ma20 = _ma(c, 20); vma20 = _ma(v, 20)
        da = []; cnt = 0
        for i in range(len(records)):
            cnt = cnt + 1 if (not math.isnan(ma20[i]) and c[i] > ma20[i]) else 0
            da.append(cnt)
        stock_sigs[code] = {"records": records, "closes": c, "volumes": v,
                            "dif": m["dif"], "dea": m["dea"], "bar": m["bar"],
                            "rsi": rsi_v, "ma20": ma20, "vol_ma20": vma20,
                            "days_above": da, "name": records[0].get("name", code)}

    # ---- 6. 每日回测 ----
    trading_days = sorted({r["date"] for r in hs300
                           if start_date <= r["date"] <= end_date})
    print(f"[MACD] 回测区间: {start_date}~{end_date}, HS300覆盖{len(hs300)}天, "
          f"区间内{len(trading_days)}个交易日 ({trading_days[0] if trading_days else 'N/A'} ~ {trading_days[-1] if trading_days else 'N/A'})")
    if len(trading_days) < 3:
        return {"error": f"交易日不足({len(trading_days)}天, 最少需要3天)"}

    positions = {}  # code → {buy_date, buy_price, shares, cost, peak_price, peak_ret, half_sold, idx}
    trades = []
    suspensions = []  # [{code, name, from_date, to_date, days}]
    suspended_since = {}  # code → first_suspended_date
    equity = []
    cooling = {}  # code → until_day_idx
    cash = capital

    stats = {"days_hs300_ok": 0, "days_ind_ok": 0, "days_stock_ok": 0,
             "total_candidates": 0, "total_bought": 0}
    for di, today in enumerate(trading_days):
        # --- 6a. 卖出检查 ---
        to_close = []  # [(code, reason, sell_price, sell_shares)]
        for code, pos in list(positions.items()):
            sig = stock_sigs.get(code)
            if not sig: continue
            # 停牌处理：取当天或之前最近的记录
            ri = None
            for i in range(len(sig["records"]) - 1, -1, -1):
                if sig["records"][i]["date"] <= today:
                    ri = i; break
            if ri is None: continue
            # 检测停牌：最新数据日期不是今天
            last_date = sig["records"][-1]["date"] if sig["records"] else ""
            is_suspended = (sig["records"][ri]["date"] != today)
            cp = sig["records"][ri]["close"]
            ret = (cp - pos["buy_price"]) / pos["buy_price"]
            held = di - pos["idx"]
            # 更新峰值
            if cp > pos.get("peak_price", 0):
                pos["peak_price"] = cp
            peak_ret = max(pos.get("peak_ret", 0), ret)
            pos["peak_ret"] = peak_ret
            reason = None
            shares_to_sell = pos["shares"]

            # P1: 亏损≥10% 清仓（不受最小持仓限制）
            if ret <= -0.10: reason = "止损-10%"
            # P2: 亏损≥6% 清仓
            elif ret <= -0.06: reason = "止损-6%"
            # P3: 亏损≥3% 减半仓
            elif ret <= -0.03 and not pos.get("half_sold"):
                reason = "止损-3%减半"; shares_to_sell = pos["shares"] // 2
            # P4: 移动止盈（曾盈利≥8%后从高点回撤5%，需持有≥3天）
            elif held >= 3 and peak_ret >= 0.08 and (peak_ret - ret) >= 0.05:
                reason = "移动止盈"
            # P5: 盈利≥10%（趋势完好可持有，需持有≥3天）
            elif held >= 3 and ret >= take_profit_pct / 100:
                above_ma = (not math.isnan(sig["ma20"][ri]) and cp > sig["ma20"][ri])
                macd_ok = (not math.isnan(sig["dif"][ri]) and not math.isnan(sig["dea"][ri])
                           and sig["dif"][ri] > sig["dea"][ri])
                if not (above_ma and macd_ok):  # 趋势不完好才止盈
                    reason = "止盈10%"
            # P6: 盈利≥5% 止盈一半（持有≥3天）
            elif ret >= 0.05 and held >= 3 and not pos.get("half_sold"):
                reason = "止盈5%减半"; shares_to_sell = pos["shares"] // 2
            # P7: MACD死叉（持有≥3天）
            elif (held >= 3 and ri > 0
                  and not math.isnan(sig["dif"][ri]) and not math.isnan(sig["dea"][ri])
                  and sig["dif"][ri-1] >= sig["dea"][ri-1]
                  and sig["dif"][ri] < sig["dea"][ri]):
                reason = "死叉"

            if reason:
                to_close.append((code, reason, cp, shares_to_sell, held))

        for code, reason, price, shares, held in to_close:
            pos = positions[code]
            if shares >= pos["shares"]:
                # 全部清仓
                sell_val = price * pos["shares"] * (1 - sell_commission)
                ret = (price - pos["buy_price"]) / pos["buy_price"]
                trades.append({"code": code, "name": stock_sigs[code]["name"],
                    "industry": _get_stock_sw2(code),
                    "buy_date": pos["buy_date"], "buy_price": pos["buy_price"],
                    "sell_date": today, "sell_price": price,
                    "return_pct": round(ret * 100, 2),
                    "hold_days": held + 1, "exit_reason": reason})
                cash += sell_val
                cooling[code] = di + 5  # 冷却5天
                del positions[code]
            else:
                # 减半
                sell_val = price * shares * (1 - sell_commission)
                ret = (price - pos["buy_price"]) / pos["buy_price"]
                trades.append({"code": code, "name": stock_sigs[code]["name"],
                    "industry": _get_stock_sw2(code),
                    "buy_date": pos["buy_date"], "buy_price": pos["buy_price"],
                    "sell_date": today, "sell_price": price,
                    "return_pct": round(ret * 100, 2),
                    "hold_days": held + 1,
                    "exit_reason": f"{reason}(半仓)"})
                cash += sell_val
                pos["shares"] -= shares
                pos["half_sold"] = True
                pos["peak_price"] = pos["buy_price"]  # 重置峰值为买入价
                pos["peak_ret"] = 0.0

        # --- 6b. 大盘过滤 ---
        hs300_ok = False
        if today in hs300_map:
            hi = hs300_map[today]
            if hi < len(hs300_ma20) and not math.isnan(hs300_ma20[hi]):
                hs300_ok = hs300_closes[hi] > hs300_ma20[hi]
        if hs300_ok: stats["days_hs300_ok"] += 1

        # --- 6c. 行业筛选 ---
        buy_candidates = []
        if hs300_ok and len(positions) < max_positions and di < len(trading_days) - 1:
            scored = []
            for name, ind in industries.items():
                if today in ind["date_idx"]:
                    i = ind["date_idx"][today]
                    dif = ind["dif"][i]; dea = ind["dea"][i]
                    if (not math.isnan(dif) and not math.isnan(dea) and dif > 0 and dif > dea):
                        # 检查是否在金叉日及其后3天内
                        eligible = False
                        for lookback in range(4):  # 当天~3天前
                            ck = trading_days[di - lookback] if di >= lookback else None
                            if ck is None: continue
                            pk = trading_days[di - lookback - 1] if di > lookback else None
                            ci = ind["date_idx"].get(ck)
                            pi = ind["date_idx"].get(pk) if pk else None
                            if ci is None: continue
                            cdif = ind["dif"][ci]; cdea = ind["dea"][ci]
                            if pi is not None:
                                pdif = ind["dif"][pi]; pdea = ind["dea"][pi]
                                if (not math.isnan(pdif) and not math.isnan(pdea)
                                        and pdif <= pdea and cdif > cdea):
                                    eligible = True; break
                            elif lookback == 0:  # 无前日数据，首日保守不算
                                pass
                        if eligible: scored.append((name, dif))
            scored.sort(key=lambda x: x[1], reverse=True)
            if scored: stats["days_ind_ok"] += 1
            top5_names = [n for n, _ in scored[:5]]
            top5_pool = set()
            for n in top5_names:
                top5_pool.update(industries[n].get("members", []))

            # --- 6d. 个股筛选 ---
            next_day = trading_days[di + 1]
            for code in top5_pool:
                if code in positions: continue
                if cooling.get(code, 0) > di: continue
                sig = stock_sigs.get(code)
                if not sig: continue
                try: ri = next(i for i, r in enumerate(sig["records"]) if r["date"] == today)
                except StopIteration: continue
                if sig["records"][ri].get("is_st"): continue
                dif = sig["dif"][ri]; dea = sig["dea"][ri]
                if math.isnan(dif) or math.isnan(dea) or dif <= 0 or dif <= dea: continue
                if ri > 0 and sig["dif"][ri-1] >= sig["dea"][ri-1]: continue  # 非当天金叉
                if not math.isnan(sig["rsi"][ri]) and sig["rsi"][ri] >= 75: continue
                if (not math.isnan(sig["vol_ma20"][ri])
                        and sig["volumes"][ri] < vol_confirm_mult * sig["vol_ma20"][ri]): continue
                pre = sig["records"][ri].get("pre_close", 0)
                op = sig["records"][ri].get("open", 0)
                if pre > 0 and (op - pre) / pre > 0.02: continue
                buy_candidates.append({"code": code, "days_above": sig["days_above"][ri],
                                       "macd_bar": sig["bar"][ri]})

            # --- 6e. 排序 ---
            buy_candidates.sort(key=lambda x: (-x["days_above"], -(x["macd_bar"] or -999)))
            if buy_candidates: stats["days_stock_ok"] += 1
            stats["total_candidates"] += len(buy_candidates)

        # --- 6f. 买入 ---
        budget_per = capital / max_positions
        min_cash = capital * 0.1
        slots = max_positions - len(positions)
        for cand in buy_candidates[:slots]:
            if cash < min_cash + budget_per: break
            code = cand["code"]
            sig = stock_sigs.get(code)
            try: ni = next(i for i, r in enumerate(sig["records"]) if r["date"] == next_day)
            except StopIteration: continue
            ep = sig["records"][ni]["open"]
            if ep <= 0: continue
            shares = int(budget_per / ep)
            cost = shares * ep * (1 + buy_commission)
            if cost > cash - min_cash: continue
            cash -= cost
            positions[code] = {"buy_date": sig["records"][ni]["date"], "buy_price": ep,
                               "shares": shares, "cost": cost, "peak_price": ep,
                               "peak_ret": 0.0, "half_sold": False, "idx": di + 1}
            stats["total_bought"] += 1

        # --- 6g. 记录净值 ---
        pos_val = 0
        for c, p in positions.items():
            sig = stock_sigs.get(c)
            if not sig: continue
            # 停牌处理：取当天或之前最近的收盘价
            idx = len(sig["records"]) - 1
            for i in range(len(sig["records"]) - 1, -1, -1):
                if sig["records"][i]["date"] <= today:
                    idx = i; break
            pos_val += p["shares"] * sig["closes"][idx]
        # 闲置现金计息（按沪深300日收益）
        if len(hs300_closes) >= 2:
            if today in hs300_map and hs300_map[today] > 0:
                daily_r = (hs300_closes[hs300_map[today]] / hs300_closes[hs300_map[today]-1] - 1)
                cash *= (1 + daily_r)
        equity.append({"date": today, "total_value": round(cash + pos_val, 2)})

        # 检测停牌状态变化
        for code in list(positions.keys()):
            sig = stock_sigs.get(code)
            if not sig: continue
            last_data_date = sig["records"][-1]["date"] if sig["records"] else ""
            has_today = any(r["date"] == today for r in sig["records"])
            if has_today:
                # 复牌：记录停牌期间
                if code in suspended_since:
                    suspensions.append({
                        "code": code, "name": sig.get("name", code),
                        "from_date": suspended_since.pop(code),
                        "to_date": today,
                    })
            else:
                # 开始停牌
                if code not in suspended_since and last_data_date < today:
                    suspended_since[code] = today

    # 回测结束：处理仍在停牌的
    for code, since in suspended_since.items():
        sig = stock_sigs.get(code, {})
        suspensions.append({
            "code": code, "name": sig.get("name", code) if isinstance(sig, dict) else code,
            "from_date": since, "to_date": trading_days[-1] + "(仍在停牌)",
        })

    # ---- 7. 汇总 ----
    vals = [e["total_value"] for e in equity]
    final_v = vals[-1] if vals else capital
    total_ret = (final_v - capital) / capital * 100
    d_n = len(trading_days)
    ann = ((final_v / capital) ** (252 / d_n) - 1) * 100 if d_n > 0 else 0
    peak = vals[0] if vals else capital; max_dd = 0
    for v in vals:
        if v > peak: peak = v
        dd = (v - peak) / peak * 100
        if dd < max_dd: max_dd = dd
    dr = [(vals[i] - vals[i-1]) / vals[i-1] for i in range(1, len(vals))]
    sp = (np.mean(dr) / np.std(dr) * np.sqrt(252)) if dr and np.std(dr) > 0 else 0
    wins = [t for t in trades if t["return_pct"] > 0]
    wr = len(wins) / len(trades) * 100 if trades else 0
    avg_ret = sum(t["return_pct"] for t in trades) / len(trades) if trades else 0
    avg_hold = sum(t["hold_days"] for t in trades) / len(trades) if trades else 0

    # 行业统计
    ind_st = {}
    for t in trades:
        ind = t.get("industry", "未知")
        if ind not in ind_st: ind_st[ind] = {"t": 0, "w": 0, "r": []}
        ind_st[ind]["t"] += 1
        if t["return_pct"] > 0: ind_st[ind]["w"] += 1
        ind_st[ind]["r"].append(t["return_pct"])
    ind_rows = []
    for ind, st in sorted(ind_st.items(), key=lambda x: x[1]["w"] / max(x[1]["t"], 1), reverse=True):
        ind_rows.append({"industry": ind, "trades": st["t"], "wins": st["w"],
            "losses": st["t"] - st["w"],
            "win_rate": round(st["w"] / st["t"] * 100, 1) if st["t"] else 0,
            "avg_return": round(sum(st["r"]) / len(st["r"]), 2) if st["r"] else 0})

    if progress_cb: progress_cb(5, 5, "完成!")

    print(f"[MACD] 回测完成: {len(trading_days)}个交易日, "
          f"HS300>MA20:{stats['days_hs300_ok']}天, "
          f"行业金叉:{stats['days_ind_ok']}天, "
          f"个股入选:{stats['days_stock_ok']}天, "
          f"候选人次:{stats['total_candidates']}, "
          f"实际买入:{stats['total_bought']}次, "
          f"总交易:{len(trades)}笔")

    # 计算停牌天数
    for s in suspensions:
        fd = s["from_date"]
        td = s["to_date"]
        if "仍在停牌" in str(td):
            s["days"] = "进行中"
        else:
            try:
                s["days"] = trading_days.index(td) - trading_days.index(fd)
            except ValueError:
                s["days"] = "?"

    return {
        "trades": trades, "equity_curve": equity,
        "suspensions": suspensions,
        "summary": {"initial_capital": capital, "final_value": round(final_v, 2),
            "total_return_pct": round(total_ret, 2),
            "annual_return_pct": round(ann, 2), "max_drawdown_pct": round(max_dd, 2),
            "sharpe_ratio": round(sp, 2), "win_rate_pct": round(wr, 1),
            "total_trades": len(trades), "avg_return_pct": round(avg_ret, 2),
            "avg_hold_days": round(avg_hold, 1)},
        "industry_rows": ind_rows,
    }
