"""Deterministic cash, settlement and position checks shared by decisions and simulation."""
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
import re
from pydantic import BaseModel, ConfigDict, Field, model_validator

RULE_VERSION = 'cn-cash-equity-2026.11-v1'
D = lambda value: Decimal(str(value))


def money(value):
    return float(D(value).quantize(Decimal('.01'), rounding=ROUND_HALF_UP))


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class Position(StrictModel):
    ticker: str = Field(pattern=r'^\d{6}$')
    quantity: int = Field(ge=0, le=1000000000, strict=True)
    sellable: int = Field(ge=0, le=1000000000, strict=True)
    cost: float = Field(ge=0, le=1000000000)
    name: str = Field(default='', max_length=100)
    sector: str = Field(default='未分类', max_length=100)

    @model_validator(mode='after')
    def valid_sellable(self):
        if self.sellable > self.quantity:
            raise ValueError('可卖数量不能超过总持仓')
        return self


class RiskPolicy(StrictModel):
    max_position_pct: float = Field(default=25, gt=0, le=100)
    max_exposure_pct: float = Field(default=80, gt=0, le=100)
    risk_per_trade_pct: float = Field(default=1, gt=0, le=10)
    commission_rate: float = Field(default=.0003, ge=0, le=.02)
    minimum_commission: float = Field(default=5, ge=0, le=100)


class Account(StrictModel):
    name: str = Field(default='个人研究账户', min_length=1, max_length=200)
    cash: float = Field(ge=0, le=1000000000000)
    positions: list[Position] = Field(default_factory=list, max_length=100)
    policy: RiskPolicy = Field(default_factory=RiskPolicy)

    @model_validator(mode='after')
    def unique(self):
        if len({p.ticker for p in self.positions}) != len(self.positions):
            raise ValueError('同一标的不能重复录入，请合并持仓')
        return self


class Proposal(StrictModel):
    ticker: str = Field(pattern=r'^\d{6}$')
    action: str = Field(pattern=r'^(buy|sell|hold)$')
    quantity: int = Field(default=0, ge=0, le=1000000000, strict=True)
    stop_price: float | None = Field(default=None, gt=0)
    reason: str = Field(default='', max_length=2000)


# Only verified ordinary domestic equity ETF categories, never infer T+0 from an ETF prefix.
ETF_RULES = {
    '510300': ('沪深300ETF', 10), '510500': ('中证500ETF', 10),
    '510050': ('上证50ETF', 10), '159919': ('沪深300ETF', 10),
    '159915': ('创业板ETF', 20), '588000': ('科创50ETF', 20),
}


def instrument(ticker, name=''):
    if not re.fullmatch(r'\d{6}', ticker):
        raise ValueError('需要六位 A 股或场内 ETF 代码')
    if ticker in ETF_RULES:
        return {'ticker': ticker, 'kind': 'equity_etf', 'lot': 100, 'settlement': 'T+1',
                'tick': '.001', 'limit_pct': ETF_RULES[ticker][1], 'rule_version': RULE_VERSION}
    if re.search(r'ST|退', name, re.I):
        raise ValueError('暂不支持风险警示或退市整理股票')
    if not ticker.startswith(('600', '601', '603', '605', '000', '001', '002', '003', '300', '301')):
        raise ValueError('该品种交易规则尚未适配（含特殊 ETF、科创板和北交所股票）')
    return {'ticker': ticker, 'kind': 'stock', 'lot': 100, 'settlement': 'T+1',
            'tick': '.01', 'limit_pct': 20 if ticker.startswith(('300', '301')) else 10, 'rule_version': RULE_VERSION}


def fees(notional, action, rule, policy, commission_multiplier=1):
    amount = D(notional)
    if amount <= 0:
        return Decimal('0')
    commission = max(D(policy['minimum_commission']), amount * D(policy['commission_rate'])) * D(commission_multiplier)
    stamp = amount * D('.0005') if action == 'sell' and rule['kind'] == 'stock' else D(0)
    transfer = amount * D('.00001') if rule['kind'] == 'stock' else D(0)
    return (commission + stamp + transfer).quantize(D('.01'), rounding=ROUND_HALF_UP)


def validate_quote(quote, expected_date=None):
    if not isinstance(quote, dict) or quote.get('quality') != 'verified':
        raise ValueError('行情未通过真实性与完整性检查')
    if expected_date and quote.get('market_date') != expected_date:
        raise ValueError('行情过期或不属于本次分析交易日')
    for field in ('price', 'prev_close', 'limit_up', 'limit_down'):
        try:
            value = D(quote[field])
        except Exception:
            raise ValueError('行情缺少有效价格或涨跌停信息') from None
        if not value.is_finite() or value <= 0:
            raise ValueError('行情价格必须为正有限数')
    if not D(quote['limit_down']) < D(quote['limit_up']) or not D(quote['limit_down']) <= D(quote['price']) <= D(quote['limit_up']):
        raise ValueError('行情与涨跌停价格不一致')
    if quote.get('suspended') or quote.get('volume', 0) <= 0:
        raise ValueError('标的停牌或缺少有效成交量')
    if not quote.get('evidence_id'):
        raise ValueError('行情缺少可追溯证据')
    return instrument(quote['ticker'], quote.get('name', ''))


def evaluate(account, proposal, quotes, expected_date, *, commission_multiplier=1):
    """No executable size can be emitted unless every valuation input is verified."""
    account = Account.model_validate(account).model_dump()
    proposal = Proposal.model_validate(proposal).model_dump()
    base = {'proposal': proposal, 'rule_version': RULE_VERSION, 'market_date': expected_date,
            'quantity': 0, 'status': 'no_trade', 'reasons': [], 'evidence_ids': [],
            'limitations': ['止损仅为条件计划；跳空、跌停或流动性不足时不保证成交。',
                            '这是辅助决策方案，不会发送券商订单。']}
    if proposal['action'] == 'hold':
        base['reasons'] = ['维持现状，不产生交易数量']
        return base
    try:
        tickers = {p['ticker'] for p in account['positions'] if p['quantity']} | {proposal['ticker']}
        rules = {t: validate_quote(quotes.get(t), expected_date) for t in tickers}
        if any(quotes[t]['ticker'] != t for t in tickers):
            raise ValueError('行情标的与持仓标的不一致')
        base['evidence_ids'] = sorted({quotes[t]['evidence_id'] for t in tickers})
        quote, rule, policy = quotes[proposal['ticker']], rules[proposal['ticker']], account['policy']
        cash, price = D(account['cash']), D(quote['price'])
        positions = {p['ticker']: p for p in account['positions']}
        position = positions.get(proposal['ticker'], {'quantity': 0, 'sellable': 0})
        invested = sum((D(p['quantity']) * D(quotes[p['ticker']]['price']) for p in account['positions'] if p['quantity']), D(0))
        equity = cash + invested
        base['valuation'] = {'cash': money(cash), 'invested': money(invested), 'equity': money(equity),
                             'target_value': money(price * position['quantity'])}
        if equity <= 0:
            raise ValueError('账户权益不足')
        if proposal['action'] == 'sell':
            if price <= D(quote['limit_down']):
                raise ValueError('跌停时不假设能够卖出')
            quantity = min(proposal['quantity'], position['sellable'])
            # Ordinary lot sales, except liquidation of the entire sellable residual.
            if quantity != position['sellable']:
                quantity = quantity // rule['lot'] * rule['lot']
            if quantity <= 0:
                raise ValueError('没有可卖数量，或不满足卖出交易单位（含 T+1 限制）')
            charge = fees(price * quantity, 'sell', rule, policy, commission_multiplier)
            proceeds = price * quantity - charge
            if proceeds <= 0:
                raise ValueError('卖出金额不足以覆盖费用')
            base.update(status='eligible', quantity=quantity, estimated_fees=money(charge),
                        cash_change=money(proceeds), reasons=['已按可卖数量及交易单位限制卖出数量'])
            return base
        if price >= D(quote['limit_up']):
            raise ValueError('涨停时不假设能够买入')
        stop = proposal['stop_price']
        if stop is None or D(stop) >= price:
            raise ValueError('买入方案必须提供低于现价的止损条件')
        remaining_target = equity * D(policy['max_position_pct']) / 100 - price * position['quantity']
        remaining_exposure = equity * D(policy['max_exposure_pct']) / 100 - invested
        limit_value = min(cash, remaining_target, remaining_exposure)
        risk_budget = equity * D(policy['risk_per_trade_pct']) / 100
        per_share_risk = price - D(stop)
        max_size = min(proposal['quantity'], max(0, int(limit_value / price)), int(risk_budget / per_share_risk))
        low, high = 0, max_size // rule['lot']
        while low < high:
            lots = (low + high + 1) // 2
            quantity = lots * rule['lot']
            charge = fees(price * quantity, 'buy', rule, policy, commission_multiplier)
            exit_charge = fees(D(stop) * quantity, 'sell', rule, policy, commission_multiplier)
            post_equity = equity - charge
            feasible = (price * quantity + charge <= cash
                and per_share_risk * quantity + charge + exit_charge <= risk_budget
                and price * (position['quantity'] + quantity) <= post_equity * D(policy['max_position_pct']) / 100
                and invested + price * quantity <= post_equity * D(policy['max_exposure_pct']) / 100)
            if feasible:
                low = lots
            else:
                high = lots - 1
        quantity = low * rule['lot']
        if quantity <= 0:
            raise ValueError('现金、仓位上限或风险预算不足一个交易单位')
        charge = fees(price * quantity, 'buy', rule, policy, commission_multiplier)
        exit_charge = fees(D(stop) * quantity, 'sell', rule, policy, commission_multiplier)
        base.update(status='eligible', quantity=quantity, estimated_fees=money(charge),
                    cash_change=-money(price * quantity + charge), planned_loss=money(per_share_risk * quantity + charge + exit_charge),
                    risk_budget=money(risk_budget), reasons=['数量已受现金、单标的仓位、总仓位和含费用止损风险约束'])
        return base
    except (ValueError, KeyError, TypeError) as exc:
        base['reasons'] = [str(exc)]
        return base
