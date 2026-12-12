"""Opt-in A-share matching and portfolio construction on the signal-day cross section."""

from decimal import Decimal, ROUND_HALF_UP
from statistics import pstdev
from typing import Literal
from pydantic import Field
from .rules import StrictModel, D, ETF_RULES

TEMPLATES = {
    "top_k_equal_weight": "Top-K 等权",
    "score_weighted_long_only": "得分加权多头",
    "inv_vol_weighting": "波动率倒数加权",
    "drawdown_guard_defensive": "回撤防御",
}


class Constraints(StrictModel):
    enforce_price_limits: bool = True
    enforce_suspension_guard: bool = True
    buy_commission_rate: float = Field(0.00025, ge=0, le=0.05)
    sell_commission_rate: float = Field(0.00025, ge=0, le=0.05)
    min_commission: float = Field(5, ge=0, le=100)
    stamp_duty_rate: float = Field(0.0005, ge=0, le=0.02)
    transfer_fee_rate: float = Field(.00001, ge=0, le=.01)
    slippage_bps: float = Field(10, ge=0, le=50)


class Options(StrictModel):
    execution_constraints: Constraints | None = None
    strategy_template: (
        Literal[
            "top_k_equal_weight",
            "score_weighted_long_only",
            "inv_vol_weighting",
            "drawdown_guard_defensive",
        ]
        | None
    ) = None
    stop_pct: float = Field(0.08,gt=0,lt=1)
    max_weight: float = Field(0.25, gt=0, le=1)
    drawdown_threshold: float = Field(0.08, gt=0, le=1)
    defensive_exposure: float = Field(0.5, ge=0, le=1)


def freeze(data, settings):
    fields = {k: settings[k] for k in Options.model_fields if k in settings}
    config = Options.model_validate(fields)
    if config.execution_constraints is not None or config.strategy_template:
        data["execution_options"] = config.model_dump()


def weights(picks, scores, history, prior, dd, opt):
    raw = {s: 1.0 for s in picks}
    if opt.strategy_template == "score_weighted_long_only" and picks:
        low = min(scores[s] for s in picks)
        raw = {s: scores[s] - low for s in picks}
        if not sum(raw.values()):
            raw = dict.fromkeys(picks, 1.0)
    elif opt.strategy_template == "inv_vol_weighting":
        for s in picks:
            prices = [history[s][d]["close"] for d in sorted(history[s]) if d <= prior][
                -21:
            ]
            vol = (
                pstdev([b / a - 1 for a, b in zip(prices, prices[1:])])
                if len(prices) == 21
                else None
            )
            raw[s] = 1 / max(vol, 0.0001) if vol is not None else 0.0
    total = sum(raw.values())
    scale = (
        opt.defensive_exposure
        if opt.strategy_template == "drawdown_guard_defensive"
        and dd >= opt.drawdown_threshold * 100
        else 1
    )
    return {
        s: min(opt.max_weight, v / total) * scale if total else 0
        for s, v in raw.items()
    }


def bands(symbol, name, previous):
    pct = (
        0.05
        if "ST" in name.upper()
        else 0.2 if symbol.startswith(("300", "301", "688")) else 0.1
    )
    tick = D(".001" if symbol in ETF_RULES else ".01")
    return tuple(
        (D(previous) * (1 + sign * D(pct))).quantize(tick, rounding=ROUND_HALF_UP)
        for sign in (-1, 1)
    )


def match(symbol, name, delta, bar, previous, cash, cfg, stress):
    buy = delta > 0
    ref = D(bar["open"])
    down, up = bands(symbol, name, previous)
    reason = None
    if bar.get("missing") or cfg.enforce_suspension_guard and bar["volume"] <= 0:
        reason = "blocked_suspended"
    elif cfg.enforce_price_limits and buy and ref >= up:
        reason = "blocked_limit_up"
    elif cfg.enforce_price_limits and not buy and ref <= down:
        reason = "blocked_limit_down"
    slip = D(cfg.slippage_bps) * (2 if stress else 1) / 10000
    px = ref * (1 + slip if buy else 1 - slip)
    if cfg.enforce_price_limits:
        px = max(down, min(up, px))
    px = px.quantize(
        D(".001" if symbol in ETF_RULES else ".01"), rounding=ROUND_HALF_UP
    )
    qty = 0 if reason else abs(delta)
    multiplier = D("1.5") if stress else D(1)
    while qty > 0:
        amount = px * qty
        commission = max(
            D(cfg.min_commission) * multiplier,
            amount * D(cfg.buy_commission_rate if buy else cfg.sell_commission_rate) * multiplier,
        ).quantize(D(".01"), rounding=ROUND_HALF_UP)
        stamp = (
            (amount * D(cfg.stamp_duty_rate)).quantize(D(".01"), rounding=ROUND_HALF_UP)
            if not buy and symbol not in ETF_RULES
            else D(0)
        )
        transfer = (amount * D(cfg.transfer_fee_rate)).quantize(D(".01"), rounding=ROUND_HALF_UP) if symbol not in ETF_RULES else D(0)
        if not buy or amount + commission + stamp + transfer <= cash:
            break
        qty = max(0, qty - 100)
    if not qty:
        commission = stamp = transfer = D(0)
    fees = commission + stamp + transfer
    return (
        px,
        dict(
            quantity=qty,
            status="eligible" if qty == abs(delta) else "limited" if qty else "blocked",
            reasons=[reason] if reason else [] if qty == abs(delta) else ["可用资金"],
            calculation={"estimated_fees": float(fees)},
        ),
        dict(
            commission=float(commission),
            stamp_duty=float(stamp),
            transfer_fee=float(transfer),
            slippage_cost=float(abs(px - ref) * qty),
            blocked_reason=reason,
        ),
    )


def target_weights(picks, scores, history, prior, drawdown, options):
    """Single allocation contract for research, paper trading and order drafts.

    Caps deliberately leave residual cash; no hidden redistribution or leverage.
    """
    from .rules import RiskPolicy
    policy = RiskPolicy()
    if not picks:
        return {}
    if options.strategy_template:
        return weights(picks, scores, history, prior, drawdown, options)
    return dict.fromkeys(picks, min(policy.max_position_pct,
                                   policy.max_exposure_pct / len(picks)) / 100)


def signal_history(bundle, prior):
    """Price history on the signal-day basis, never used as executable quotes."""
    history = {s: {b["date"]: dict(b) for b in m["bars"] if b["date"] <= prior}
               for s,m in bundle["markets"].items()}
    for action in sorted(bundle.get("actions", []), key=lambda a: a["effective_date"]):
        if action["kind"] != "distribution" or action["effective_date"] > prior:
            continue
        for day, bar in history.get(action["ticker"], {}).items():
            if day < action["effective_date"]:
                for field in ("open", "high", "low", "close"):
                    if field in bar:
                        bar[field] = (bar[field] - action["cash_per_share"]) / action["share_multiplier"]
    return history


def fee_policy(cfg, stress=False):
    """Fee assumptions shared by budget checks and the matcher."""
    from .rules import RiskPolicy
    multiplier = 1.5 if stress else 1
    return RiskPolicy(commission_rate=cfg.buy_commission_rate * multiplier,
                      sell_commission_rate=cfg.sell_commission_rate * multiplier,
                      minimum_commission=cfg.min_commission * multiplier,
                      stamp_duty_rate=cfg.stamp_duty_rate,
                      transfer_fee_rate=cfg.transfer_fee_rate).model_dump()
