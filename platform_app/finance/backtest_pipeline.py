"""Server-owned strategy definitions and evidence from actual backtest stages."""
from .execution import TEMPLATES

STRATEGIES = [
    dict(id='crossover', name='均线趋势', idea='draft', expression='ts_mean(close,5)/ts_mean(close,20)-1', weighting='top_k_equal_weight', mode='timing', description='5日均线高于20日均线时持有，转弱退出；每5个交易日检查。'),
    dict(id='momentum', name='20日动量', idea='mom_nd', expression=None, weighting='top_k_equal_weight', mode='timing', description='选择20日收益为正的标的，等权配置；负动量时保持现金。'),
    dict(id='reversal', name='短期反转', idea='rev_short_nd', expression=None, weighting='top_k_equal_weight', mode='timing', description='偏好过去5日下跌的标的，捕捉反弹；每5个交易日检查。'),
    dict(id='low_vol', name='低波动配置', idea='draft', expression='-ts_std(ts_return(close,1),20)', weighting='inv_vol_weighting', mode='rank', description='优先选择低波动标的，再按波动率倒数分配资金；不以得分正负决定是否买入。'),
    dict(id='defensive', name='回撤防御', idea='draft', expression='-ts_std(ts_return(close,1),20)', weighting='drawdown_guard_defensive', mode='rank', description='低波动排序、等权配置；组合回撤达到8%时将目标仓位减半，低于阈值时恢复。'),
    dict(id='dividend', name='低估高股息', idea='draft', expression='cs_rank(dividend_yield)+cs_rank(1/pe_ttm)', weighting='score_weighted_long_only', mode='rank', min_symbols=5, description='按股息率和低市盈率综合排序并配权；至少5只标的，必须有回测当时已披露的财务数据。'),
]
STAGES = [('configuration','确定策略与范围'), ('data','同步行情与核验分红'),
          ('simulation','计算信号、配权与撮合'), ('evaluation','评估收益并冻结实验')]


def normalize(body):
    if not body.strategy_id:
        return body
    strategy = next((r for r in STRATEGIES if r['id']==body.strategy_id), None)
    if strategy is None:
        raise ValueError('未知策略，请从策略列表重新选择')
    if len(set(body.symbols)) < strategy.get('min_symbols',1):
        raise ValueError(f"{strategy['name']}至少需要{strategy['min_symbols']}只标的，请扩大股票池")
    return body.model_copy(update=dict(idea=strategy['idea'],dsl_expression=strategy['expression'],
        strategy_template=strategy['weighting'],selection_mode=strategy['mode']))


def failed(stage, message):
    index = [k for k,_ in STAGES].index(stage)
    return [dict(id=k,title=n,status='complete' if i<index else 'failed' if i==index else 'pending',
                 details=[message] if i==index else []) for i,(k,n) in enumerate(STAGES)]


def completed(body, data, study):
    bt = study['backtest']
    strategy = next((r for r in STRATEGIES if r['id']==body.strategy_id), None)
    contract = data['data_contract']
    signals = bt['signals']
    details = [
        [strategy['name'] if strategy else '自定义因子回测', f"{len(data['markets'])}只标的 · 本金{body.capital:,.0f}元",
         f"实际区间：{bt['window'][0]} → {bt['window'][1]}", '当前所选样本，非历史指数成分股'],
        [f"{len(bt['equity'])}个回测交易日 + {contract['warmup_sessions']}个预热交易日",
         f"{len(data['actions'])}条区间内公司行动 · 支付日未知{contract['unknown_payment_dates']}条",
         '原始价格撮合；公司行动按生效日调整信号，未知支付日只计应收股利'],
        [f"公式：{study['formula']}", f"选股方式：{'正分择时' if bt['spec']['mode']=='timing' else '截面排名'} · 每{bt['spec']['rebalance']}日调仓",
         f"配权：{TEMPLATES.get(bt['execution_options'].get('strategy_template'), '默认配权')} · 单标的目标上限{body.max_weight:.1%}（风控可能进一步缩减）",
         f"{len(signals)}次信号检查 · 成交{bt['filled_orders']}笔 · 零成交委托{bt['blocked_orders']}笔",
         '前一交易日信号 → 下一交易日开盘；叠加止损、资金及交易约束',
         (f'佣金{body.commission:.3%}、最低5元；卖出印花税万分之5（ETF免）；过户费万分之0.1（ETF免）；滑点{body.slippage_bps:g}bps。固定费率假设，未按历史日期切换。' if body.real else '使用基础撮合费率与滑点假设'),
         (f"最近信号：{signals[-1]['signal_date']} → {signals[-1]['trade_date']}，入选：" + ('、'.join(signals[-1]['selected']) or '无，保持/转为现金') if signals else '无信号记录'),
         bt.get('no_trade_reason') or f"累计交易费用{bt['fees']:.2f}元（滑点已体现在成交价中）"],
        [f"最终权益{bt['equity'][-1]['equity']:,.2f}元 · 最大回撤{bt['max_drawdown_pct']:.2f}%",
         f"实验编号：{bt['experiment_id']}", '冻结输入、策略参数和成交账本；历史表现不代表未来收益'],
    ]
    return [dict(id=k,title=n,status='complete',details=details[i]) for i,(k,n) in enumerate(STAGES)]
