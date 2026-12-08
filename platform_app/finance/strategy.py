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


def action_adjusted_signals(bars, strategy, actions):
    # Adjust only the history known at each signal date. Earlier emitted signals
    # are immutable; no future corporate action changes them.
    closes, result = [], []
    fast, slow = strategy['fast'], strategy['slow']
    by_date = {}
    for action in actions:
        if action['kind'] == 'distribution':
            by_date.setdefault(action['effective_date'], []).append(action)
    for index, bar in enumerate(bars):
        for action in by_date.get(bar['date'], []):
            closes = [(price-D(action['cash_per_share']))/D(action['share_multiplier']) for price in closes]
            if any(price<=0 for price in closes):
                raise ValueError('公司行动调整后价格无效，请核对来源')
        closes.append(D(bar['close']))
        signal = 0
        if index>=slow:
            if strategy['kind']=='ma_cross':
                short, long = sum(closes[-fast:])/fast, sum(closes[-slow:])/slow
                previous_short, previous_long = sum(closes[-fast-1:-1])/fast, sum(closes[-slow-1:-1])/slow
                signal = 1 if short>long and previous_short<=previous_long else -1 if short<long and previous_short>=previous_long else 0
            else:
                signal = 1 if closes[-1]>max(closes[-slow-1:-1]) else -1 if closes[-1]<min(closes[-fast-1:-1]) else 0
        result.append(signal)
    return result


def simulate(ticker, bars, configuration, evidence_id, stress=False, baseline=False, corporate_actions=None, trade_start=None):
    strategy = Strategy.model_validate(configuration).model_dump()
    validate_bars(bars)
    if len(bars) < strategy['slow'] + 5:
        raise ValueError('历史长度不足策略预热窗口及有效交易区间')
    rule = instrument(ticker)
    from .quality import Action
    actions=[Action.model_validate(a).model_dump(mode='json') for a in (corporate_actions or []) if a.get('ticker')==ticker]
    for action in actions:
        if action['kind']=='listing' and bars[0]['date']<action['effective_date']:
            raise ValueError('行情早于已记录上市日期')
        if action['kind']=='delisting' and bars[-1]['date']>=action['effective_date']:
            raise ValueError('退市后的估值及清算未适配，停止回测')
        if action['kind']=='distribution' and bars[0]['date']<=action['effective_date']<=bars[-1]['date'] and action['effective_date'] not in {b['date'] for b in bars}:
            raise ValueError('公司行动生效日缺少行情，不能静默跳过')
    signals = action_adjusted_signals(bars,strategy,actions) if actions else signals_for(bars, strategy)
    if baseline:
        signals = [0] * len(bars)
        entry_index = max(strategy['slow'], next((i-1 for i,b in enumerate(bars) if trade_start and b['date']>=trade_start), strategy['slow']))
        signals[entry_index] = 1
    policy = dict(strategy['policy'])
    commission_multiplier = 1.5 if stress else 1
    slip = D(strategy['slippage']) * (2 if stress else 1)
    cash, quantity, entry = D(strategy['initial_cash']), 0, D(0)
    trades, rejected, equity, losses = [], [], [], []
    peak, max_drawdown = cash, D(0)
    planned_stop = None
    action_ledger, receivables = [], []
    for index, bar in enumerate(bars):
        close = D(bar['close'])
        prior_stop_hit=bool(quantity and planned_stop is not None and index and D(bars[index-1]['close'])<=planned_stop and not baseline)
        today_actions=[a for a in actions if a['kind']=='distribution' and a['effective_date']==bar['date']]
        for action in today_actions:
            old_quantity=quantity
            distribution=D(old_quantity)*D(action['cash_per_share'])
            adjusted=D(old_quantity)*D(action['share_multiplier'])
            if adjusted!=adjusted.to_integral_value():
                raise ValueError('公司行动产生零碎股，当前未适配零碎股结算')
            quantity=int(adjusted)
            if old_quantity:
                entry=(entry-D(action['cash_per_share']))/D(action['share_multiplier'])
                if planned_stop is not None:
                    planned_stop=(planned_stop-D(action['cash_per_share']))/D(action['share_multiplier'])
            if distribution:
                receivables.append({'amount':distribution,'pay_date':action['pay_date']})
            action_ledger.append({'date':bar['date'],'kind':'distribution','quantity_before':old_quantity,'quantity_after':quantity,'dividend_receivable':money(distribution),'source':action['source'],'source_url':action['source_url']})
        unpaid=[]
        for payment in receivables:
            if payment['pay_date']<=bar['date']:
                cash+=payment['amount']
                action_ledger.append({'date':bar['date'],'kind':'dividend_payment','amount':money(payment['amount'])})
            else: unpaid.append(payment)
        receivables=unpaid
        signal = signals[index-1] if index > 0 else 0
        # A close-based stop also executes at the next session's open; no same-bar hindsight fills.
        if prior_stop_hit:
            signal = -1
        action = 'buy' if signal == 1 and quantity == 0 else 'sell' if signal == -1 and quantity else None
        if trade_start and bar['date']<trade_start:
            action=None
        if action:
            opening = D(bar['open'])
            prior = D(bars[index-1]['close'])
            for action_item in today_actions:
                prior=(prior-D(action_item['cash_per_share']))/D(action_item['share_multiplier'])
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
        pending=sum((p['amount'] for p in receivables),D(0))
        value = cash + quantity * close + pending
        peak = max(peak, value)
        max_drawdown = max(max_drawdown, (peak-value)/peak)
        equity.append({'date': bar['date'], 'equity': money(value), 'cash': money(cash), 'quantity': quantity, 'dividend_receivable':money(pending)})
    if trade_start:
        equity=[row for row in equity if row['date']>=trade_start]
        if not equity: raise ValueError('评估窗口内没有行情')
    final = D(equity[-1]['equity'])
    returns = [equity[i]['equity']/equity[i-1]['equity']-1 for i in range(1, len(equity))]
    mean = sum(returns)/len(returns) if returns else 0
    variance = sum((r-mean)**2 for r in returns)/max(1, len(returns)-1)
    sharpe = mean / math.sqrt(variance) * math.sqrt(252) if variance > 1e-15 else None
    return {'initial_cash': strategy['initial_cash'], 'final_equity': money(final), 'cash': money(cash), 'open_quantity': quantity,
            'return_pct': float((final/D(strategy['initial_cash'])-1)*100), 'max_drawdown_pct': float(max_drawdown*100),
            'sharpe': sharpe, 'win_rate': sum(x>0 for x in losses)/len(losses) if losses else None,
            'corporate_action_ledger':action_ledger, 'corporate_actions':actions, 'trades': trades, 'rejected': rejected, 'equity': equity, 'signals': signals,
            'rule_version': RULE_VERSION, 'stress': stress, 'baseline': baseline,
            'limitations': ['日线研究模拟，历史 ST、停复牌状态及退市样本未完整覆盖。',
                ('成交使用原始价格；已记录公司行动按生效日调整信号与股数，现金按到账日入账；未覆盖差异税、零碎股和延迟股份到账。' if actions else '使用未复权价格，未导入公司行动；结果不是投资总回报。'),
                '公司行动仅覆盖已导入记录，不保证完整；不得据此标为全市场总回报。',
                '涨跌停、零成交量及超出高低价的滑点成交均保守拒绝；不保证真实成交。',
                '期末持仓按收盘估值，不虚构强制平仓；持仓未实现收益包含在权益中。',
                '未完成样本外和前向验证，不能标为已验证策略。']}


def experiment_results(ticker, bars, strategy, evidence_id, corporate_actions=None):
    return {'base': simulate(ticker, bars, strategy, evidence_id, corporate_actions=corporate_actions),
            'stress': simulate(ticker, bars, strategy, evidence_id, stress=True, corporate_actions=corporate_actions),
            'buy_hold_with_same_constraints': simulate(ticker, bars, strategy, evidence_id, baseline=True, corporate_actions=corporate_actions),
            'cash_baseline': {'return_pct': 0}, 'validation_status': 'research_only', 'evidence_ids': [evidence_id]}
