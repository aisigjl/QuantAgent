"""Reviewed strategy descriptions and next-session simulation using shared cash rules."""
import math
import re
from decimal import ROUND_HALF_UP
from pydantic import Field, model_validator

from .rules import StrictModel, RiskPolicy, instrument, fees, evaluate, money, D, RULE_VERSION
from .evidence import validate_bars


class Strategy(StrictModel):
    kind: str = Field(pattern=r'^(ma_cross|breakout)$')
    fast: int = Field(default=5, ge=2, le=120)
    slow: int = Field(default=20, ge=3, le=250)
    stop_pct: float = Field(default=8, gt=0, le=30)
    initial_cash: float = Field(default=100000, gt=0, le=100000000)
    slippage: float = Field(default=.001, ge=0, le=.02)
    policy: RiskPolicy = Field(default_factory=RiskPolicy)

    @model_validator(mode='after')
    def windows(self):
        if self.fast >= self.slow:
            raise ValueError('短窗口必须小于长窗口')
        return self


def parse_description(text):
    text = re.sub(r'\s+', '', text).rstrip('。')
    ma = re.fullmatch(r'(\d+)日均线上穿(\d+)日均线买入[，,]下穿卖出', text)
    breakout = re.fullmatch(r'突破(\d+)日最高收盘价买入[，,]跌破(\d+)日最低收盘价卖出', text)
    if ma:
        return Strategy(kind='ma_cross', fast=int(ma[1]), slow=int(ma[2])).model_dump()
    if breakout:
        return Strategy(kind='breakout', slow=int(breakout[1]), fast=int(breakout[2])).model_dump()
    raise ValueError('当前支持“5日均线上穿20日均线买入，下穿卖出”或“突破20日最高收盘价买入，跌破10日最低收盘价卖出”；其他描述需先明确为受限规则')


def signals_for(bars, strategy):
    # Mirrors the existing SimpleMACrossoverStrategy's crossing semantics without importing optional legacy UI dependencies.
    closes, signals = [D(b['close']) for b in bars], [0] * len(bars)
    fast, slow = strategy['fast'], strategy['slow']
    for i in range(slow, len(bars)):
        if strategy['kind'] == 'ma_cross':
            short = sum(closes[i-fast+1:i+1]) / fast
            long = sum(closes[i-slow+1:i+1]) / slow
            prev_short = sum(closes[i-fast:i]) / fast
            prev_long = sum(closes[i-slow:i]) / slow
            signals[i] = 1 if short > long and prev_short <= prev_long else -1 if short < long and prev_short >= prev_long else 0
        else:
            signals[i] = 1 if closes[i] > max(closes[i-slow:i]) else -1 if closes[i] < min(closes[i-fast:i]) else 0
    return signals


def simulate(ticker, bars, configuration, evidence_id, stress=False, baseline=False):
    strategy = Strategy.model_validate(configuration).model_dump()
    validate_bars(bars)
    if len(bars) < strategy['slow'] + 5:
        raise ValueError('历史长度不足策略预热窗口及有效交易区间')
    rule = instrument(ticker)
    signals = signals_for(bars, strategy)
    if baseline:
        signals = [0] * len(bars)
        signals[strategy['slow']] = 1
    policy = dict(strategy['policy'])
    commission_multiplier = 1.5 if stress else 1
    slip = D(strategy['slippage']) * (2 if stress else 1)
    cash, quantity, entry = D(strategy['initial_cash']), 0, D(0)
    trades, rejected, equity, losses = [], [], [], []
    peak, max_drawdown = cash, D(0)
    planned_stop = None
    for index, bar in enumerate(bars):
        close = D(bar['close'])
        signal = signals[index-1] if index > 0 else 0
        # A close-based stop also executes at the next session's open; no same-bar hindsight fills.
        if quantity and planned_stop is not None and index and D(bars[index-1]['close']) <= planned_stop and not baseline:
            signal = -1
        action = 'buy' if signal == 1 and quantity == 0 else 'sell' if signal == -1 and quantity else None
        if action:
            opening = D(bar['open'])
            prior = D(bars[index-1]['close'])
            cap = D(rule['limit_pct']) / 100
            upper = (prior * (1 + cap)).quantize(D(rule['tick']), rounding=ROUND_HALF_UP)
            lower = (prior * (1 - cap)).quantize(D(rule['tick']), rounding=ROUND_HALF_UP)
            fill = (opening * (1 + slip if action == 'buy' else 1 - slip)).quantize(D(rule['tick']), rounding=ROUND_HALF_UP)
            quote = {'ticker': ticker, 'name': '', 'price': float(fill), 'prev_close': float(prior), 'limit_up': float(upper),
                     'limit_down': float(lower), 'volume': bar['volume'], 'quality': 'verified', 'market_date': bar['date'], 'evidence_id': evidence_id}
            account = {'cash': float(cash), 'positions': [{'ticker': ticker, 'quantity': quantity, 'sellable': quantity, 'cost': float(entry)}], 'policy': policy}
            stop = fill * (1 - D(strategy['stop_pct']) / 100)
            proposal = {'ticker': ticker, 'action': action, 'quantity': int(cash / fill) if action == 'buy' else quantity,
                        'stop_price': float(stop) if action == 'buy' else None}
            decision = evaluate(account, proposal, {ticker: quote}, bar['date'], commission_multiplier=commission_multiplier)
            if fill < D(bar['low']) or fill > D(bar['high']):
                decision.update(status='no_trade', quantity=0, reasons=['含滑点成交价超出当日真实高低价，保守拒单'])
            if decision['status'] == 'eligible':
                filled = decision['quantity']
                charge = fees(fill * filled, action, rule, policy, commission_multiplier)
                if action == 'buy':
                    cash -= fill * filled + charge
                    quantity += filled
                    entry = fill + charge / filled
                    planned_stop = stop
                else:
                    cash += fill * filled - charge
                    losses.append(float((fill-entry)*filled-charge))
                    quantity -= filled
                trades.append({'date': bar['date'], 'signal_date': bars[index-1]['date'], 'action': action, 'quantity': filled,
                               'price': float(fill), 'fees': money(charge), 'cash_after': money(cash), 'position_after': quantity})
            else:
                rejected.append({'date': bar['date'], 'action': action, 'reasons': decision['reasons']})
        value = cash + quantity * close
        peak = max(peak, value)
        max_drawdown = max(max_drawdown, (peak-value)/peak)
        equity.append({'date': bar['date'], 'equity': money(value), 'cash': money(cash), 'quantity': quantity})
    final = D(equity[-1]['equity'])
    returns = [equity[i]['equity']/equity[i-1]['equity']-1 for i in range(1, len(equity))]
    mean = sum(returns)/len(returns)
    variance = sum((r-mean)**2 for r in returns)/max(1, len(returns)-1)
    sharpe = mean / math.sqrt(variance) * math.sqrt(252) if variance > 1e-15 else None
    return {'initial_cash': strategy['initial_cash'], 'final_equity': money(final), 'cash': money(cash), 'open_quantity': quantity,
            'return_pct': float((final/D(strategy['initial_cash'])-1)*100), 'max_drawdown_pct': float(max_drawdown*100),
            'sharpe': sharpe, 'win_rate': sum(x>0 for x in losses)/len(losses) if losses else None,
            'trades': trades, 'rejected': rejected, 'equity': equity, 'signals': signals,
            'rule_version': RULE_VERSION, 'stress': stress, 'baseline': baseline,
            'limitations': ['日线研究模拟，历史 ST、停复牌状态及退市样本未完整覆盖。',
                '使用未复权价格，不计分红和公司行动；结果不是投资总回报。',
                '涨跌停、零成交量及超出高低价的滑点成交均保守拒绝；不保证真实成交。',
                '期末持仓按收盘估值，不虚构强制平仓；持仓未实现收益包含在权益中。',
                '未完成样本外和前向验证，不能标为已验证策略。']}


def experiment_results(ticker, bars, strategy, evidence_id):
    return {'base': simulate(ticker, bars, strategy, evidence_id),
            'stress': simulate(ticker, bars, strategy, evidence_id, stress=True),
            'buy_hold_with_same_constraints': simulate(ticker, bars, strategy, evidence_id, baseline=True),
            'cash_baseline': {'return_pct': 0}, 'validation_status': 'research_only', 'evidence_ids': [evidence_id]}
