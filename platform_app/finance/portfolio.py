"""Shared-cash daily portfolio simulation with frozen rule definitions."""

from decimal import ROUND_HALF_UP
from typing import Literal
from pydantic import Field
from . import execution
from .rules import D, RiskPolicy, StrictModel, evaluate, instrument, money


class StrategySpec(StrictModel):
    mode: Literal["timing", "rank", "reversal", "overlay", "equal"]
    factor: str = "tech.return_20d"
    count: int = Field(default=2, ge=1, le=30)
    rebalance: int = Field(default=5, ge=1, le=60)
    negative_threshold: float = Field(default=-0.01, le=0)
    version: int = 1


class PortfolioLimits(StrictModel):
    adverse_event_pct: float = Field(default=40, gt=0, le=100)
    sector_pct: float = Field(default=50, gt=0, le=100)
    participation_pct: float = Field(default=1, gt=0, le=100)
    drawdown_pct: float = Field(default=15, gt=0, le=100)


class RiskDecision(StrictModel):
    status: Literal["blocked", "limited", "eligible", "hold"]
    requested: int
    quantity: int
    reasons: list[str]
    calculation: dict
    version: int = 1


def risk_decision(account, proposal, quotes, day):
    calc = evaluate(account, proposal, quotes, day)
    quantity, requested = calc["quantity"], proposal["quantity"]
    status = "eligible" if quantity else "blocked"
    if 0 < quantity < requested:
        status = "limited"
    if proposal["action"] == "hold":
        status = "hold"
    return RiskDecision(
        status=status,
        requested=requested,
        quantity=quantity,
        reasons=calc["reasons"],
        calculation=calc,
    ).model_dump()


def portfolio_risk(
    account, proposal, quotes, day, limits, sectors, prior_volume, last_drawdown, news
):
    """Apply portfolio constraints to the single-account decision, then reprice its size."""
    initial = risk_decision(account, proposal, quotes, day)
    if initial["status"] in ("blocked", "hold"):
        return initial
    ticker = proposal["ticker"]
    size = initial["quantity"]
    cap = int(prior_volume * limits.participation_pct / 100 / 100) * 100
    caps = [(cap, "前一交易日成交量参与率")]
    if proposal["action"] == "buy":
        price = D(quotes[ticker]["price"])
        equity = D(initial["calculation"]["valuation"]["equity"])
        sector = sectors.get(ticker)
        affected = {t for t, row in news.items() if row["news.event_impact"] < 0}
        for enabled, tickers, pct, reason in [
            (
                True,
                {t for t, s in sectors.items() if s == sector},
                limits.sector_pct,
                "行业集中度",
            ),
            (
                ticker in affected,
                affected,
                limits.adverse_event_pct,
                "负面事件证券总敞口",
            ),
        ]:
            if enabled:
                used = sum(
                    D(quotes[p["ticker"]]["price"]) * p["quantity"]
                    for p in account["positions"]
                    if p["ticker"] in tickers
                )
                capacity = max(
                    0, int((equity * D(pct) / 100 - used) / price / 100) * 100
                )
                caps.append((capacity, reason))
        if last_drawdown >= limits.drawdown_pct:
            caps.append((0, "策略回撤"))
    allowed = min([size, *(value for value, _ in caps)])
    if allowed == size:
        return initial
    resized = risk_decision(account, {**proposal, "quantity": allowed}, quotes, day)
    resized.update(
        requested=proposal["quantity"],
        status="limited" if resized["quantity"] else "blocked",
    )
    resized["reasons"] = [
        reason + "上限 " + str(value) + " 股" for value, reason in caps if value < size
    ] + resized["reasons"]
    return resized


def selection(spec, values, news):
    ranked = sorted(
        (t for t, v in values.items() if v is not None),
        key=lambda t: (-values[t] if spec.mode != "reversal" else values[t], t),
    )
    if spec.mode == "equal":
        return sorted(values)
    if spec.mode == "timing":
        return [t for t in ranked if values[t] > 0]
    if spec.mode == "overlay":
        ranked = [
            t
            for t in ranked
            if t not in news or news[t]["news.event_impact"] >= spec.negative_threshold
        ]
    return ranked[: spec.count]


def ex_reference(previous_close, distribution):
    if not distribution:
        return previous_close
    return float(
        (D(previous_close) - D(distribution["cash_per_share"]))
        / D(distribution["share_multiplier"])
    )


def quote(ticker, bar, prior_close, price, evidence):
    rule = instrument(ticker)
    tick = D(rule["tick"])

    def tick_price(value):
        return float(value.quantize(tick, rounding=ROUND_HALF_UP))

    return {
        "ticker": ticker,
        "price": float(price),
        "prev_close": prior_close,
        "market_date": bar["date"],
        "limit_up": tick_price(D(prior_close) * (1 + D(rule["limit_pct"]) / 100)),
        "limit_down": tick_price(D(prior_close) * (1 - D(rule["limit_pct"]) / 100)),
        "quality": "verified",
        "volume": bar["volume"],
        "suspended": bar["volume"] == 0,
        "evidence_id": evidence,
    }


def backtest(
    bundle, panel, news, spec, window, initial_cash=100000, limits=None, stress=False
):
    options = execution.Options(**bundle.get("execution_options", {}))
    constraints = options.execution_constraints
    limits = limits or PortfolioLimits()
    policy = RiskPolicy().model_dump()
    if stress:
        policy.update(
            commission_rate=policy["commission_rate"] * 1.5,
            minimum_commission=policy["minimum_commission"] * 1.5,
        )
    dates, markets = bundle["calendar"], bundle["markets"]
    cash, peak, drawdown = D(initial_cash), D(initial_cash), 0.0
    shares = {t: 0 for t in markets}
    sectors = {t: m["sector"] for t, m in markets.items()}
    history = {t: {b["date"]: b for b in m["bars"]} for t, m in markets.items()}
    if constraints:
        for ticker, rows in history.items():
            last = None
            for day in dates:
                if day in rows:
                    last = rows[day]["close"]
                elif last is not None:
                    rows[day] = dict(date=day,open=last,close=last,volume=0,missing=True)
                else:
                    rows[day] = dict(date=day,open=0,close=0,volume=0,missing=True)
    ledger, curve, signals, action_ledger, receivables = [], [], [], [], []
    stops = {}
    actions = {}
    for action in bundle.get("actions", []):
        if action["ticker"] in markets and action["kind"] == "distribution":
            actions.setdefault(action["effective_date"], []).append(action)
    first = next(i for i, d in enumerate(dates) if d >= window[0])
    if first == 0:
        raise ValueError("交易窗口缺少信号日和昨收")
    for i in range(first, len(dates)):
        day, prior = dates[i], dates[i - 1]
        if day > window[1]:
            break
        bars = {t: history[t][day] for t in markets}
        prev = {t: history[t][prior]["close"] for t in markets}
        stopped = {t for t, p in stops.items() if shares[t] and D(prev[t]) <= p}
        for a in actions.get(day, []):
            t = a["ticker"]
            dividend, multiplier = D(a["cash_per_share"]), D(a["share_multiplier"])
            after = shares[t] * multiplier
            if after != after.to_integral_value():
                raise ValueError("公司行动产生尚未适配的零碎股")
            payment = shares[t] * dividend
            if payment:
                receivables.append((a["pay_date"], payment))
            shares[t] = int(after)
            prev[t] = ex_reference(prev[t], a)
            if t in stops:
                stops[t] = (stops[t] - dividend) / multiplier
            action_ledger.append(
                {
                    "date": day,
                    "ticker": t,
                    "shares_after": shares[t],
                    "dividend_receivable": float(payment),
                    "source": a["source_url"],
                }
            )
        due = sum(amount for pay_day, amount in receivables if pay_day <= day)
        cash += due
        receivables = [
            (pay_day, amount) for pay_day, amount in receivables if pay_day > day
        ]
        unpaid = sum(amount for _, amount in receivables)
        opening = {
            t: ({"price":b["open"]} if constraints else quote(t, b, prev[t], b["open"], markets[t]["source"]))
            for t, b in bars.items()
        }
        equity_open = (
            cash + unpaid + sum(D(bars[t]["open"]) * q for t, q in shares.items())
        )
        scheduled = (i - first) % spec.rebalance == 0
        if options.strategy_template=="drawdown_guard_defensive" and len(curve)>=2:
            threshold=options.drawdown_threshold*100
            scheduled |= (curve[-1]["drawdown_pct"]>=threshold)!=(curve[-2]["drawdown_pct"]>=threshold)
        if scheduled or stopped:
            picks = (
                selection(spec, panel[prior], news[prior]["values"])
                if scheduled
                else []
            )
            signals.append(
                {
                    "signal_date": prior,
                    "trade_date": day,
                    "selected": picks,
                    "values": panel[prior],
                }
            )
            targets = {
                t: (0 if scheduled or t in stopped else shares[t]) for t in shares
            }
            custom_weights=execution.weights(picks,panel[prior],history,prior,curve[-1]["drawdown_pct"] if curve else 0,options) if options.strategy_template else {}
            for t in picks:
                if t in stopped:
                    continue
                weight = (
                    min(
                        policy["max_position_pct"],
                        policy["max_exposure_pct"] / len(picks),
                    )
                    / 100
                )
                weight=custom_weights.get(t,weight)
                if not opening[t]["price"]:continue
                targets[t] = (
                    int(equity_open * D(weight) / D(opening[t]["price"]) / 100) * 100
                )
            # Liquidate reductions before buys. All sizing uses one shared cash book.
            for t in sorted(shares, key=lambda t: (targets[t] > shares[t], t)):
                delta = targets[t] - shares[t]
                if not delta:
                    continue
                side = "buy" if delta > 0 else "sell"
                q = opening[t].copy()
                friction={}
                if constraints:
                    px,risk,friction=execution.match(t,markets[t].get("name",t),delta,bars[t],prev[t],cash,constraints,stress)
                else:
                    slip = D("0.002" if stress else "0.001")
                    px = D(q["price"]) * (1 + slip if delta > 0 else 1 - slip)
                    px = min(D(q["limit_up"]), max(D(q["limit_down"]), px)).quantize(
                        D(instrument(t)["tick"]), rounding=ROUND_HALF_UP
                    )
                    q["price"] = float(px)
                    acct = {
                        "cash": float(cash),
                        "positions": [
                            {"ticker": k, "quantity": v, "sellable": v, "cost": 0}
                            for k, v in shares.items()
                            if v
                        ],
                        "policy": policy,
                    }
                    proposal = {
                        "ticker": t,
                        "action": side,
                        "quantity": abs(delta),
                        "stop_price": float(px * D(".92")) if delta > 0 else None,
                    }
                    risk = portfolio_risk(
                        acct,
                        proposal,
                        {**opening, t: q},
                        day,
                        limits,
                        sectors,
                        history[t][prior]["volume"],
                        curve[-1]["drawdown_pct"] if curve else 0,
                        news[prior]["values"],
                    )
                reasons = list(risk["reasons"])
                qty = risk["quantity"]
                if delta > 0 and qty:
                    stops[t] = max(stops.get(t, D(0)), px * D(".92"))
                if t in stopped:
                    reasons.append("前收盘触及止损条件")
                fee = D(risk["calculation"].get("estimated_fees", 0))
                cash += (-(px * qty) if delta > 0 else px * qty) - fee
                shares[t] += qty if delta > 0 else -qty
                if not shares[t]:
                    stops.pop(t, None)
                ledger.append(
                    {
                        "date": day,
                        "signal_date": prior,
                        "ticker": t,
                        "side": side,
                        "target_change": abs(delta),
                        "quantity": qty,
                        "price": float(px),
                        "fee": float(fee),
                        "cash_after": float(cash),
                        **friction,
                        "constraints": reasons,
                        "risk": risk,
                    }
                )
        value = cash + unpaid + sum(D(bars[t]["close"]) * n for t, n in shares.items())
        peak = max(peak, value)
        dd = float((1 - value / peak) * 100)
        drawdown = max(drawdown, dd)
        curve.append(
            {
                "date": day,
                "equity": money(value),
                "cash": money(cash),
                "receivables": money(unpaid),
                "positions": shares.copy(),
                "drawdown_pct": dd,
            }
        )
    diagnostics={}
    if constraints:
        costs={k:round(sum(r[k] for r in ledger),2) for k in ("commission","stamp_duty","slippage_cost")}
        total=sum(costs.values())
        net=curve[-1]["equity"]/initial_cash
        diagnostics=dict(gross_annual_return=(net+total/initial_cash)**(252/len(curve))-1,
                         net_annual_return=net**(252/len(curve))-1,total_transaction_cost=total,cost_ratio=total/initial_cash,
                         cost_breakdown=costs,blocked_orders_summary={reason:sum(r["blocked_reason"]==reason for r in ledger) for reason in ("blocked_limit_up","blocked_limit_down","blocked_suspended")})
    return {
        **diagnostics,
        "spec": spec.model_dump(),
        "window": window,
        "initial_cash": initial_cash,
        "signals": signals,
        "ledger": ledger,
        "equity": curve,
        "corporate_actions": action_ledger,
        "return_pct": (curve[-1]["equity"] / initial_cash - 1) * 100,
        "max_drawdown_pct": drawdown,
        "fees": money(sum(D(row["fee"]) for row in ledger)),
    }
