"""Versioned daily factors and point-in-time cross-sectional evaluations."""

from statistics import mean, stdev
import numpy as np
import pandas as pd
from .rules import StrictModel


class FactorSpec(StrictModel):
    id: str
    name: str
    formula: str
    warmup: int
    version: int = 1
    parameters: dict[str, int] = {}
    inputs: tuple[str, ...] = ()
    direction: str = "双向"
    normalization: str = "原始因子值，加权组合使用截面百分位排名"
    frequency: str = "交易日收盘"
    missing: str = "预热不足、输入缺失或分母为零时剔除，保留缺失标记"


# The same parameters define the displayed formula, warmup and numerical operation.
DEFINITIONS = {
    "return_5d": (
        "收益率",
        "return",
        {"window": 5},
        "C / C[-{window}] - 1",
        ("close",),
        "正",
    ),
    "return_20d": (
        "动量",
        "return",
        {"window": 20},
        "C / C[-{window}] - 1",
        ("close",),
        "正",
    ),
    "ma_gap_5_20": (
        "均线偏离",
        "ma_gap",
        {"fast": 5, "slow": 20},
        "MA(C,{fast}) / MA(C,{slow}) - 1",
        ("close",),
        "正",
    ),
    "volume_ratio_5_20": (
        "量比",
        "volume_ratio",
        {"fast": 5, "slow": 20},
        "MA(V,{fast}) / MA(V,{slow})",
        ("volume",),
        "正",
    ),
    "volatility_20d": (
        "日收益波动率",
        "volatility",
        {"window": 20},
        "STD(C / C[-1] - 1,{window},ddof=1)",
        ("close",),
        "风险项",
    ),
    "atr_pct_14d": (
        "真实波幅占比",
        "atr_pct",
        {"window": 14},
        "MA(max(H-L,abs(H-PC),abs(L-PC)),{window}) / C",
        ("high", "low", "close"),
        "风险项",
    ),
    "rsi_14d": (
        "相对强弱",
        "rsi",
        {"window": 14},
        "100 × SUM(gain,{window}) / SUM(abs(change),{window})",
        ("close",),
        "中性",
    ),
    "macd_hist": (
        "MACD柱",
        "macd",
        {"fast": 12, "slow": 26, "signal": 9},
        "DIF - EMA(DIF,{signal}), DIF=EMA(C,{fast})-EMA(C,{slow}), adjust=False",
        ("close",),
        "双向",
    ),
    "bollinger_position": (
        "布林位置",
        "bollinger",
        {"window": 20, "width": 2},
        "(C - MA{window} + {width}σ) / (2 × {width}σ), σ=STD(C,{window},ddof=0)",
        ("close",),
        "双向",
    ),
}


def factor_spec(key, parameters=None):
    name, operation, defaults, formula, inputs, direction = DEFINITIONS[key]
    params = {**defaults, **(parameters or {})}
    if params.keys() != defaults.keys() or any(
        type(v) is not int or not 1 <= v <= 252 for v in params.values()
    ):
        raise ValueError("因子参数必须是目录中定义的参数，取值为1到252的整数")
    if "fast" in params and params["fast"] >= params["slow"]:
        raise ValueError("短窗口须小于长窗口")
    if operation == "volatility" and params["window"] < 2:
        raise ValueError("样本标准差至少需要两个日收益")
    warmup = params.get("window") or params["slow"]
    if operation in ("return", "volatility", "atr_pct", "rsi"):
        warmup += 1
    if operation == "macd":
        warmup += params["signal"] - 1
    ident = "tech." + key
    if params != defaults:
        ident = (
            "tech.custom."
            + operation
            + "."
            + ".".join(f"{k}{v}" for k, v in params.items())
        )
    if "window" in params:
        name = str(params["window"]) + "日" + name
    return FactorSpec(
        id=ident,
        name=name,
        parameters=params,
        formula=formula.format(**params),
        warmup=warmup,
        inputs=inputs,
        direction=direction,
    )


FACTORS = [factor_spec(key) for key in DEFINITIONS]


def factor_series(frame, operation, params):
    close = frame.close
    change = close.diff()
    window = params.get("window")
    if operation == "return":
        return close.pct_change(window)
    if operation in ("ma_gap", "volume_ratio"):
        series = close if operation == "ma_gap" else frame.volume
        ratio = (
            series.rolling(params["fast"]).mean()
            / series.rolling(params["slow"]).mean()
        )
        return ratio - 1 if operation == "ma_gap" else ratio
    if operation == "volatility":
        return close.pct_change().rolling(window).std()
    if operation == "atr_pct":
        ranges = pd.concat(
            [
                frame.high - frame.low,
                (frame.high - close.shift()).abs(),
                (frame.low - close.shift()).abs(),
            ],
            axis=1,
        ).max(axis=1)
        ranges.iloc[0] = np.nan
        return ranges.rolling(window).mean() / close
    if operation == "rsi":
        return (
            100
            * change.clip(lower=0).rolling(window).sum()
            / change.abs().rolling(window).sum()
        )
    if operation == "macd":
        fast, slow, signal = params["fast"], params["slow"], params["signal"]
        dif = (
            close.ewm(span=fast, adjust=False, min_periods=fast).mean()
            - close.ewm(span=slow, adjust=False, min_periods=slow).mean()
        )
        return dif - dif.ewm(span=signal, adjust=False, min_periods=signal).mean()
    if operation == "bollinger":
        mid = close.rolling(window).mean()
        band = close.rolling(window).std(ddof=0) * params["width"]
        return (close - mid + band) / (2 * band)
    raise ValueError("未知因子计算规则")


def technical(bars, custom=None):
    frame = pd.DataFrame(bars).set_index("date")
    values = {
        spec.id: factor_series(
            frame, DEFINITIONS[spec.id.removeprefix("tech.")][1], spec.parameters
        )
        for spec in FACTORS
    }
    if custom:
        key, params = custom
        spec = factor_spec(key, params)
        values[spec.id] = factor_series(frame, DEFINITIONS[key][1], spec.parameters)
    panel = pd.DataFrame(values).replace([np.inf, -np.inf], np.nan)
    return panel.astype(object).where(panel.notna(), None).to_dict("index")


def combine_factors(rows, weights):
    """Cross-sectional percentile ranks centred on zero, signed weighted average."""
    if not weights:
        return {}
    values = (
        pd.DataFrame.from_dict(rows, orient="index")
        .reindex(columns=list(weights))
        .dropna()
    )
    if len(values) < 2:
        return {ticker: None for ticker in rows}
    ranked = (values.rank(method="average") - 1) / (len(values) - 1) - 0.5
    scores = ranked.mul(pd.Series(weights)).sum(axis=1) / sum(
        abs(w) for w in weights.values()
    )
    return {
        ticker: (float(scores[ticker]) if ticker in scores else None) for ticker in rows
    }


def correlation(x, y):
    if len(x) < 3 or len(set(x)) < 2 or len(set(y)) < 2:
        return None
    return float(np.corrcoef(x, y)[0, 1])


def point_in_time_technicals(bars, actions, custom=None):
    """Transform past bars to the ex-date price basis only when the action takes effect."""
    changes = {a["effective_date"]: a for a in actions if a["kind"] == "distribution"}
    adjusted, result, segment = [], {}, []
    for bar in bars:
        day = bar["date"]
        if day in changes:
            if segment:
                values = technical(adjusted, custom)
                result.update({d: values[d] for d in segment})
                segment = []
            a = changes[day]
            for old in adjusted:
                for key in ("open", "high", "low", "close"):
                    old[key] = (old[key] - a["cash_per_share"]) / a["share_multiplier"]
                    if old[key] <= 0:
                        raise ValueError("公司行动产生无效的调整价格")
                old["volume"] *= a["share_multiplier"]
        adjusted.append(dict(bar))
        segment.append(day)
    values = technical(adjusted, custom)
    result.update({d: values[d] for d in segment})
    return result


def holding_return(entry, exit_bar, actions):
    shares, dividend = 1.0, 0.0
    for action in actions:
        if (
            action["kind"] == "distribution"
            and entry["date"] < action["effective_date"] <= exit_bar["date"]
        ):
            dividend += shares * action["cash_per_share"]
            shares *= action["share_multiplier"]
    return (shares * exit_bar["close"] + dividend) / entry["open"] - 1


def evaluate_factor(panel, markets, dates, window, horizon, actions=()):
    prices = {t: {b["date"]: b for b in m["bars"]} for t, m in markets.items()}
    by_ticker = {
        t: sorted(
            (a for a in actions if a["ticker"] == t), key=lambda a: a["effective_date"]
        )
        for t in markets
    }
    rows, valid, last_top = [], [], None
    for i, day in enumerate(dates):
        if not window[0] <= day <= window[1]:
            continue
        row = {"date": day, "count": 0, "coverage": 0, "ic": None, "rank_ic": None}
        rows.append(row)
        if i + horizon >= len(dates) or dates[i + horizon] > window[1]:
            row["reason"] = "收益标签跨越窗口"
            continue
        pairs = []
        for t, by_day in prices.items():
            entry, exit_bar = by_day.get(dates[i + 1]), by_day.get(dates[i + horizon])
            value = panel[day].get(t)
            if (
                value is not None
                and entry
                and exit_bar
                and entry["volume"]
                and exit_bar["volume"]
            ):
                pairs.append((value, t, holding_return(entry, exit_bar, by_ticker[t])))
        pairs.sort()
        row.update(count=len(pairs), coverage=len(pairs) / len(markets))
        x, y = [p[0] for p in pairs], [p[2] for p in pairs]
        row["ic"] = correlation(x, y)
        if row["ic"] is None:
            row["reason"] = "有效证券不足三个或截面为常量"
            continue
        row["rank_ic"] = correlation(pd.Series(x).rank(), pd.Series(y).rank())
        valid.append(row["rank_ic"])
        n = max(1, len(pairs) // 3)
        top = {p[1] for p in pairs[-n:]}
        row.update(
            top_return=mean(y[-n:]),
            bottom_return=mean(y[:n]),
            top_turnover=None if last_top is None else 1 - len(top & last_top) / n,
        )
        if len(pairs) >= 5:
            fifth = max(1, len(pairs) // 5)
            row.update(top20_return=mean(y[-fifth:]), bottom20_return=mean(y[:fifth]), quintile_count=fifth)
        last_top = top
    pearson = [row["ic"] for row in rows if row["ic"] is not None]
    ic_sd = stdev(pearson) if len(pearson) > 1 else 0
    deviation = stdev(valid) if len(valid) > 1 else 0
    return {
        "horizon": horizon,
        "window": window,
        "daily": rows,
        "valid_dates": len(valid),
        "rank_ic_mean": mean(valid) if valid else None,
        "rank_ic_sd": deviation or None,
        "ic_mean": mean(pearson) if pearson else None,
        "ic_sd": ic_sd or None,
        "icir": mean(pearson) / ic_sd if ic_sd else None,
        "rank_icir": mean(valid) / deviation if deviation else None,
        "reason": None if ic_sd else "有效日期不足或 IC 标准差为零",
        "rank_reason": None if deviation else "有效日期不足或 Rank IC 标准差为零",
    }
