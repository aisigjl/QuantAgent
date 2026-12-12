"""Prepare exactly the requested experiment and its causal warmup history."""
import ast
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from . import corporate_actions, deep_market
from .workshop import Selection, resolve, bundle_for
from .factors import FACTORS


def warmup(parts):
    known = {f.id: f.warmup for f in FACTORS}

    def depth(node):
        if isinstance(node, ast.Call):
            name = node.func.id
            if name in ('delta','ts_rank','ts_corr','decay_linear'):
                return max(depth(a) for a in node.args[:-1])+node.args[-1].value
            if name in ('ts_mean','ts_std','ts_min','ts_max','ts_return','delay'):
                return depth(node.args[0]) + node.args[1].value - (name not in ('ts_return','delay'))
            return max((depth(arg) for arg in node.args), default=0)
        return max((depth(child) for child in ast.iter_child_nodes(node)), default=0)

    return max(21, *(depth(ast.parse(p['expression'], mode='eval').body) if p['expression']
                      else known.get(p['id'], 60) for p in parts))


def prepare(store, body):
    parts = resolve(store, Selection(factor_id=body.idea, dsl_expression=body.dsl_expression))
    lookback = warmup(parts)
    if bool(body.start_date) != bool(body.end_date) or (
            body.start_date and body.start_date > body.end_date):
        raise ValueError('请提供有效的起止日期')
    if body.end_date and body.end_date > date.today():
        raise ValueError('回测结束日期不能晚于今天，请选择已有历史行情的区间')
    symbols = list(dict.fromkeys(body.symbols))
    end = body.end_date or date.today()
    start = (body.start_date-timedelta(days=lookback*2+30)) if body.start_date else end-timedelta(days=max(1250,(body.sessions+lookback)*2))

    def load(symbol):
        for adj in ('raw','hfq'):
            deep_market.adjusted(store, symbol, adj, start_date=start, end_date=end)
        return corporate_actions.sync(store, symbol)

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(load, symbols))
    data = bundle_for(store, 'selected', symbols=symbols)
    available = [d for d in data['calendar'] if start.isoformat() <= d <= end.isoformat()]
    if body.start_date:
        test_days = [d for d in available if d >= body.start_date.isoformat()]
    else:
        test_days = available[-body.sessions:]
        if len(test_days) < body.sessions:
            raise ValueError(f'所选标的仅覆盖 {len(test_days)} 个交易日，不足 {body.sessions} 日；请缩短回测区间或等待历史行情同步后重试')
    if not 20 <= len(test_days) <= 750:
        raise ValueError(f'所选日期内有 {len(test_days)} 个交易日；回测需20至750日，请调整区间')
    first = available.index(test_days[0])
    if first < lookback:
        raise ValueError(f'回测起点前仅有 {first} 日行情，当前策略需要 {lookback} 日预热；请将开始日期后移，或改用更短周期的策略')
    calendar = available[first-lookback:available.index(test_days[-1])+1]
    window = [test_days[0],test_days[-1]]
    # Do not let unused old cache rows trigger checks or change rolling signals.
    data['calendar'] = calendar
    for symbol, market in data['markets'].items():
        market['bars'] = [b for b in market['bars'] if calendar[0] <= b['date'] <= calendar[-1]]
        if not market['bars'] or market['bars'][0]['date'] > window[0]:
            raise ValueError(f'{symbol} 在回测起点尚无行情；请将起点移至该标的上市及预热完成之后')
        market['adjustment_breaks'] = [b for b in market.get('adjustment_breaks',[]) if calendar[0]<b['date']<=calendar[-1]]
    data['actions'] = [a for a in data['actions'] if calendar[0]<a['effective_date']<=calendar[-1]]
    # A primary feed can omit special dividends. Cross-check only unresolved
    # dates; never invent distributions from the price adjustment itself.
    for symbol, market in data['markets'].items():
        covered = {a['effective_date'] for a in data['actions'] if a['ticker']==symbol}
        if any(not any(b['previous_date'] < day <= b['date'] for day in covered)
               for b in market.get('adjustment_breaks', [])):
            corporate_actions.supplement(store, symbol)
    data['actions'] = [a for a in corporate_actions.records(store, symbols)
                       if calendar[0]<a['effective_date']<=calendar[-1]]
    data['windows'] = {'test': window}
    warnings = [r['warning'] for r in statuses if r.get('warning')]
    unpaid = [a for a in data['actions'] if a['kind']=='distribution' and a['cash_per_share'] and not a.get('pay_date') and a['effective_date']>=window[0]]
    if unpaid:
        warnings.append('部分公开分红记录没有到账日：相关分红计入应收股利和总权益，未确认前不作为可再投资现金；分红按税前金额计算。')
    data['data_contract'].update(warmup_sessions=lookback,requested_start=str(body.start_date) if body.start_date else None,
        requested_end=str(body.end_date) if body.end_date else None, actual_window=window,
        corporate_actions='自动同步已实施记录；人工核验记录优先',
        warnings=warnings, unknown_payment_dates=len(unpaid))
    return data, len(test_days)
