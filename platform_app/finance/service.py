"""Audited financial tools and application routes, backed by versioned objects."""
import csv
import io
import json

from fastapi import APIRouter
from pydantic import BaseModel, Field

from . import evidence
from .rules import Account, Proposal, evaluate, instrument, RULE_VERSION
from .strategy import Strategy, parse_description, experiment_results
from ..store import now


def schema(properties, required=()):
    return {'type': 'object', 'properties': properties, 'required': list(required), 'additionalProperties': False}


STRING = {'type': 'string'}
IDS = {'type': 'array', 'items': STRING, 'minItems': 1, 'maxItems': 100}
TOOLS = [
    ('event_review', '事件研究报告', '从冻结事件核对事实与引用。', {'type':'object'}),
    ('extract', '事实摘录与事件归并', '从原始证据提取带字符位置的原文陈述，归并完全相同的正文；事件关系仅生成待确认候选。', schema({'articles': {'type':'array'}}, ['articles'])),
    ('technical', '历史技术分析', '复用已有技术指标与价格行为模块，读取真实历史证据；不足窗口不输出虚构指标。', schema({'evidence_id': STRING}, ['evidence_id'])),
    ('quotes', '盘后行情证据', '读取免费公开行情并保存原始快照，过期或不支持品种明确返回缺失。', schema({'tickers': IDS}, ['tickers'])),
    ('history', '历史日线证据', '获取过去两年内未复权日线，缺失时不返回演示数据。', schema({'ticker': STRING, 'start': STRING, 'end': STRING}, ['ticker','start','end'])),
    ('news', '公开事件采集', '复用公开财经来源检索，保存原文、来源、发布时间和抓取时间。', schema({'query': STRING, 'tickers': {'type': 'array', 'items': STRING}}, ['query'])),
    ('report', '引用式事件日报', '从保存的来源生成持仓相关资料清单，可附研究员解读。', schema({'articles': {'type': 'array'}, 'account_id': STRING, 'account_version': {'type':'integer'}, 'analysis': {}, 'extraction': {'type':'object'}}, ['articles'])),
    ('risk', '确定性持仓风控', '读取冻结账户与行情证据，限制可买可卖数量，保存条件方案供人工选择。', schema({'account_id': STRING, 'account_version': {'type':'integer'}, 'evidence_ids': IDS, 'proposals': {}, 'analysis': {}}, ['account_id','account_version','evidence_ids','proposals'])),
    ('strategy_draft', '中文策略草案', '把明确的均线或突破描述转换为受限规则，保存后由用户审阅。', schema({'description': STRING, 'ticker': STRING, 'history_id': STRING, 'configuration': {'type':'object'}}, ['description','ticker','history_id'])),
    ('backtest', '策略回测与压力测试', '人工确认后按次日开盘及市场规则回测，复用现金、费用和风险计算。', schema({'experiment_id': STRING}, ['experiment_id'])),
]
BUILTINS = [{'id':'finance.'+key,'name':name,'description':description,'input_schema':inputs,'kind':'financial','enabled':True}
            for key,name,description,inputs in TOOLS]


def extract_json(value):
    if isinstance(value, dict) and 'answer' in value:
        value = value['answer']
    if isinstance(value, str):
        text = value.strip()
        if text.startswith('```'):
            text = text.split('\n', 1)[-1].rsplit('```', 1)[0]
        try:
            value = json.loads(text)
        except ValueError:
            raise ValueError('研究员未返回可校验的 JSON 方案；未生成可执行数量') from None
    return value


def contains_experiment(value, experiment_id):
    if isinstance(value, dict):
        return value.get('experiment_id') == experiment_id or any(contains_experiment(v, experiment_id) for v in value.values())
    if isinstance(value, list):
        return any(contains_experiment(v, experiment_id) for v in value)
    return False


def execute_financial(store, run, tool_id, args):
    from .quality import REFERENCE_DATA
    token=REFERENCE_DATA.set(run.get('snapshot',{}).get('reference_data'))
    try:
        return _execute_financial(store, run, tool_id, args)
    finally:
        REFERENCE_DATA.reset(token)


def _execute_financial(store, run, tool_id, args):
    operation = tool_id.split('.', 1)[1]
    demo = run.get('snapshot',{}).get('demo')
    if demo and operation in ('history','quotes','news'):
        from ..cases import demo_data
        return demo_data(store, run, operation, args)
    if operation == 'event_review':
        from .product import execute_event_review
        return execute_event_review(store, run, args)
    if operation == 'extract':
        from .events import extract_materials
        return extract_materials(store, args['articles'], demo=bool(demo))
    if operation == 'technical':
        from skills.indicators import calculate_technical_indicators
        from skills.analyzer import analyze_price_action
        history = store.get('evidence', args['evidence_id'])
        if history['kind'] != 'history' or history['quality'] != ('demo' if demo else 'verified'):
            raise ValueError('技术分析需要通过校验的真实历史证据')
        data = history['normalized']
        bars = evidence.validate_bars(data['bars'])
        if len(bars) < 60:
            raise ValueError('技术分析至少需要 60 条日线，避免用未预热指标作结论')
        indicators = calculate_technical_indicators(data['ticker'], bars)
        action = analyze_price_action(data['ticker'], bars)
        import re
        action['summary'] = re.sub(r'\$(\d+(?:\.\d+)?)', r'\1 元', action.get('summary', '')).replace('当前价格', '历史收盘价')
        if not indicators['success'] or not action['success']:
            raise ValueError('技术指标或价格行为计算失败')
        for name in indicators.get('indicators', {}).get('ma', {}):
            if int(name.split('_')[-1]) > len(bars):
                indicators['indicators']['ma'][name] = None
        return store.save('technical_reports', {'ticker': data['ticker'], 'currency':'CNY', 'market_date': bars[-1]['date'],
            'indicators': indicators['indicators'], 'price_action': action, 'evidence_ids': [history['id']],
            'run_id': run['id'], 'demo': bool(demo), 'note': '历史技术描述，不是当前交易指令；不足窗口的均线为 null。', 'created_at': now()})
    if operation == 'quotes':
        return evidence.collect_quotes(store, args['tickers'])
    if operation == 'history':
        return evidence.collect_history(store, args['ticker'], args['start'], args['end'])
    if operation == 'news':
        return evidence.collect_news(store, args['query'], args.get('tickers', []))
    if operation == 'risk':
        stored = demo['account'] if demo else store.get('accounts', args['account_id'], args['account_version'])
        account = stored['account']
        proposals = extract_json(args['proposals'])
        if isinstance(proposals, dict):
            proposals = proposals.get('proposals', [proposals])
        if not isinstance(proposals, list) or not 1 <= len(proposals) <= 20:
            raise ValueError('需要 1—20 个结构化方案')
        proposals = [Proposal.model_validate(p).model_dump() for p in proposals]
        quotes = evidence.get_quotes(store, args['evidence_ids'])
        # Each is an alternative, not a basket of jointly executable orders.
        if demo:
            quotes = {k:{**v, 'quality':'verified'} for k,v in quotes.items()}
        decisions = [evaluate(account, p, quotes, demo['market_date'] if demo else evidence.expected_market_date(store=store)) for p in proposals]
        value = store.save('decisions', {'account_id': stored['id'], 'account_version': stored['version'], 'account_snapshot': account,
            'proposals': decisions, 'analysis': args.get('analysis'), 'run_id': run['id'], 'demo': bool(demo), 'evidence_ids': args['evidence_ids'],
            'rule_version': RULE_VERSION, 'status': 'awaiting_user_choice', 'created_at': now(),
            'scope': '互斥备选方案；不是可同时执行的订单组合'})
        return {'decision_id': value['id'], 'alternatives': decisions, 'scope': value['scope']}
    if operation == 'report':
        from .events import extract_materials
        extracted = extract_materials(store, args['articles'], demo=bool(demo))
        if args.get('extraction'):
            frozen_events=[]
            for item in args['extraction'].get('events', []):
                if type(item.get('version')) is not int:
                    raise ValueError('事件引用需要明确版本')
                event=store.get('financial_events',item['id'],item['version'])
                if not set(event['evidence_ids']) & set(extracted['evidence_ids']):
                    raise ValueError('事件引用不属于本次采集证据')
                frozen_events.append(event)
            extracted['events']=frozen_events
        positions = []
        if args.get('account_id'):
            positions = (demo['account'] if demo else store.get('accounts', args['account_id'], args.get('account_version')))['account']['positions']
        materials, ids = [], set()
        for item in args['articles']:
            source = store.get('evidence', item['evidence_id'])
            if source['kind'] != 'news' or source['id'] in ids:
                continue
            ids.add(source['id'])
            material = source['normalized']
            related = [p['ticker'] for p in positions if p['ticker'] in material['text'] or (p['name'] and p['name'] in material['text'])]
            materials.append({'title': material['title'], 'excerpt': material['text'][:1800], 'url': source['url'],
                'source': source['source'], 'published_at': source['published_at'], 'fetched_at': source['fetched_at'],
                'related_holdings': related, 'evidence_id': source['id'], 'facts':[f for f in extracted['facts'] if f['evidence_id']==source['id']]})
        report = store.save('financial_reports', {'materials': materials, 'events':extracted['events'], 'analysis': args.get('analysis'), 'run_id': run['id'], 'demo': bool(demo),
            'created_at': now(), 'evidence_ids': sorted(ids), 'status': 'ready' if materials else 'insufficient_evidence',
            'notes': ['来源摘录与模型解读分别展示。', '缺少发布时间的资料不视为今日事件；关键词相关性不代表实质影响。']})
        return report
    if operation == 'strategy_draft':
        config = parse_description(args['description'])
        overrides = args.get('configuration', {})
        if any(k not in ('stop_pct','initial_cash','slippage','policy') for k in overrides):
            raise ValueError('策略类型与窗口来自中文描述，不能在参数中覆盖')
        config = Strategy.model_validate({**config, **overrides}).model_dump()
        history = store.get('evidence', args['history_id'])
        if history['kind'] != 'history' or history['quality'] != 'verified' or history['normalized']['ticker'] != args['ticker']:
            raise ValueError('策略需要同一标的、通过校验的历史行情证据')
        instrument(args['ticker'])
        experiment = store.save('experiments', {'description': args['description'], 'ticker': args['ticker'], 'configuration': config,
            'history_id': history['id'], 'run_id': run['id'], 'demo': bool(demo), 'status': 'draft', 'created_at': now(), 'rule_version': RULE_VERSION})
        return {'experiment_id': experiment['id'], **experiment}
    if operation == 'backtest':
        experiment = store.get('experiments', args['experiment_id'])
        parent = store.run(run['id'])
        if not any(decision['approved'] and contains_experiment(parent.get('nodes', {}).get(key, {}).get('input'), experiment['id'])
                   for key, decision in parent.get('approvals', {}).items()):
            raise ValueError('该策略草案必须在本次流程中经人工审阅确认后才能执行回测')
        history = store.get('evidence', experiment['history_id'])
        results = experiment_results(experiment['ticker'], history['normalized']['bars'], experiment['configuration'], history['id'], corporate_actions=history['normalized'].get('corporate_actions',[]))
        completed = store.save('experiment_results', {'experiment_id': experiment['id'], 'configuration': experiment['configuration'],
            'run_id': run['id'], 'demo': bool(demo), 'results': results, 'created_at': now()})
        return completed
    raise ValueError('未知金融工具')


class FinancialRun(BaseModel):
    title: str = Field(default='金融研究', max_length=200)
    kind: str = Field(pattern=r'^(daily|portfolio|strategy|technical)$')
    account_id: str | None = None
    agent_id: str | None = None
    tickers: list[str] = Field(default_factory=list, max_length=50)
    query: str = Field(default='A股 财经', max_length=200)
    description: str = Field(default='', max_length=2000)
    start: str = ''
    end: str = ''
    configuration: dict = Field(default_factory=dict)
    request_key: str | None = Field(default=None, max_length=100)


def make_workflow(store, body):
    from ..workflows import WorkflowDraft, validate_graph
    nodes, edges = [], []
    def node(key, kind, parents=(), **config):
        nodes.append({'id': key, 'type': kind, 'config': config})
        edges.extend({'source': p, 'target': key} for p in parents)
    def ref(path):
        return {'$ref': 'nodes.' + path}
    account = store.get('accounts', body.account_id) if body.account_id else None
    tickers = list(dict.fromkeys(body.tickers + ([p['ticker'] for p in account['account']['positions']] if account else [])))
    node('input', 'input')
    if body.kind == 'daily':
        node('news', 'tool', ['input'], tool_id='finance.news', arguments={'query': body.query, 'tickers': tickers})
        node('extract', 'tool', ['news'], tool_id='finance.extract', arguments={'articles':ref('news.data.articles')})
        parents, analysis = ['extract'], None
        if body.agent_id:
            node('analyst', 'agent', ['extract'], agent_id=body.agent_id, arguments={
                'task': '仅基于所给资料解释与持仓的关系，引用 evidence_id，区分事实与判断；缺少发布时间时不得称为今日消息。',
                'source_claims':ref('extract.data.analyst_brief'), 'positions': account['account']['positions'] if account else []})
            parents, analysis = ['analyst'], ref('analyst')
        args = {'articles': ref('news.data.articles'), 'extraction':ref('extract.data')}
        if account:
            args.update(account_id=account['id'], account_version=account['version'])
        if analysis:
            args['analysis'] = analysis
        node('report', 'tool', parents, tool_id='finance.report', arguments=args)
        node('output', 'output', ['report'], value=ref('report.data'))
    elif body.kind == 'portfolio':
        if not account or not body.agent_id or not tickers:
            raise ValueError('持仓决策需要账户、研究员及至少一个标的')
        node('market', 'tool', ['input'], tool_id='finance.quotes', arguments={'tickers': tickers})
        node('analyst', 'agent', ['market'], agent_id=body.agent_id, arguments={
            'task': '分析账户与行情，输出 JSON 对象 {"proposals":[{"ticker":"六位代码","action":"buy或sell或hold","quantity":整数,"stop_price":买入止损价或null,"reason":"引用 evidence_id 的理由"}]}。必须包含维持现状备选项，数据不足只能 hold；不要输出 Markdown 或其他字段。各方案互斥，不是同时下单。',
            'account': account['account'], 'market': ref('market.data')})
        node('risk', 'tool', ['analyst'], tool_id='finance.risk', arguments={'account_id': account['id'], 'account_version': account['version'],
             'evidence_ids': ref('market.data.evidence_ids'), 'proposals': ref('analyst'), 'analysis': ref('analyst')})
        node('review', 'approval', ['risk'], prompt='核对程序风控结果；继续仅保存方案，不执行交易。具体选择可在金融应用记录。')
        node('output', 'output', ['review'], value=ref('risk.data'))
    elif body.kind == 'technical':
        if len(body.tickers) != 1:
            raise ValueError('技术分析每次选择一个标的')
        node('history', 'tool', ['input'], tool_id='finance.history', arguments={'ticker':body.tickers[0], 'start':body.start, 'end':body.end})
        node('technical', 'tool', ['history'], tool_id='finance.technical', arguments={'evidence_id':ref('history.data.evidence_id')})
        node('output', 'output', ['technical'], value=ref('technical.data'))
    else:
        if len(body.tickers) != 1:
            raise ValueError('策略实验每次选择一个标的')
        parse_description(body.description)
        node('history', 'tool', ['input'], tool_id='finance.history', arguments={'ticker': body.tickers[0], 'start': body.start, 'end': body.end})
        node('draft', 'tool', ['history'], tool_id='finance.strategy_draft', arguments={'ticker': body.tickers[0], 'description': body.description,
             'history_id': ref('history.data.evidence_id'), 'configuration': body.configuration})
        node('review', 'approval', ['draft'], prompt='请审阅策略规则、资金、风险预算及费用后继续；这会执行研究回测，不会实盘交易。')
        node('backtest', 'tool', ['review'], tool_id='finance.backtest', arguments={'experiment_id': ref('draft.data.experiment_id')})
        node('output', 'output', ['backtest'], value=ref('backtest.data'))
    graph = WorkflowDraft(name=body.title, nodes=nodes, edges=edges, timeout_seconds=600).model_dump(exclude={'id'})
    frozen = validate_graph(store, graph)
    from .quality import reference_snapshot
    frozen['reference_data']=reference_snapshot(store)
    return {'kind': 'workflow', 'title': body.title, 'input': {}, 'financial_kind': body.kind, 'snapshot': {**frozen, 'workflow': graph}}


def router(store):
    api = APIRouter(prefix='/api/v1/finance')

    from . import research_accounts as ra
    ra.init(store)

    @api.get('/accounts')
    def accounts():
        return ra.accounts(store)

    @api.post('/accounts')
    def save_account(body: dict):
        if 'account' not in body:
            return ra.save(store,body)
        account = Account.model_validate(body.get('account', {})).model_dump()
        return store.save('accounts', {'account': account}, body.get('id'))

    @api.put('/accounts/{ident}')
    def edit(ident:str,body:dict):
        return ra.save(store,body,ident)

    @api.delete('/accounts/{ident}')
    def remove(ident:str):
        if ra.describe(store,ident)["account_type"]!="custom":
            raise ValueError("系统账户不可删除")
        with store.db() as db:
            db.execute("INSERT INTO research_accounts(id,deleted) VALUES(?,1) ON CONFLICT(id) DO UPDATE SET deleted=1",(ident,))
        return {"deleted":ident}

    @api.post('/accounts/import-csv')
    def import_account(body: dict):
        text = body.get('csv', '')
        if not isinstance(text, str) or len(text) > 100000:
            raise ValueError('CSV 内容超限')
        rows = list(csv.DictReader(io.StringIO(text)))
        positions = []
        for row in rows:
            try:
                positions.append({'ticker': row['ticker'].strip(), 'quantity': int(row['quantity']), 'sellable': int(row['sellable']),
                                  'cost': float(row['cost']), 'name': row.get('name', ''), 'sector': row.get('sector', '未分类')})
            except (KeyError, ValueError):
                raise ValueError('CSV 需要 ticker,quantity,sellable,cost，可选 name,sector') from None
        account = Account.model_validate({'name': body.get('name', '导入账户'), 'cash': body.get('cash', 0), 'positions': positions,
                                         'policy': body.get('policy', {})}).model_dump()
        return store.save('accounts', {'account': account})

    @api.get('/legacy-watchlist')
    def watchlist():
        return [item for item in store.list('watchlist') if not item.get('removed')]

    @api.post('/legacy-watchlist')
    def save_watchlist(body: dict):
        ticker = body.get('ticker', '')
        instrument(ticker, body.get('name', ''))
        return store.save('watchlist', {'ticker': ticker, 'name': str(body.get('name',''))[:100]}, ticker)

    @api.patch('/legacy-watchlist/{ticker}')
    def update_watch(ticker: str, body: dict):
        current = store.get('watchlist', ticker)
        return store.save('watchlist', {**current, 'paused':body.get('paused',current.get('paused',False)),
                                       'removed':body.get('removed',current.get('removed',False))}, ticker)

    @api.post('/runs', status_code=201)
    def start(body: FinancialRun):
        return store.new_run(make_workflow(store, body), body.request_key)

    @api.get('/evidence')
    def evidence_list(run_id: str | None = None):
        ids=set()
        def collect(value):
            if isinstance(value,dict):
                for key,child in value.items():
                    if key in ('evidence_id','history_id') and isinstance(child,str): ids.add(child)
                    elif key=='evidence_ids' and isinstance(child,list): ids.update(x for x in child if isinstance(x,str))
                    else: collect(child)
            elif isinstance(value,list):
                for child in value: collect(child)
        if run_id:
            collect(store.run(run_id))
        return [{k: v for k, v in item.items() if k not in ('raw','normalized')} for item in store.list('evidence') if not run_id or item['id'] in ids]

    @api.get('/evidence/{evidence_id}')
    def evidence_detail(evidence_id: str):
        return store.get('evidence', evidence_id)

    @api.get('/records/{kind}')
    def records(kind: str):
        if kind not in ('financial_events','financial_reports','decisions','experiments','experiment_results','decision_reviews','technical_reports','event_relations','news_extractions'):
            raise ValueError('未知金融记录类型')
        return store.list(kind)

    @api.post('/events/relations')
    def event_relation(body: dict):
        from .events import confirm_relation
        return confirm_relation(store, body)

    @api.post('/decisions/{decision_id}/choice')
    def choose(decision_id: str, body: dict):
        decision = store.get('decisions', decision_id)
        index = body.get('alternative')
        if type(index) is not int or not 0 <= index < len(decision['proposals']):
            raise ValueError('请选择存在的备选方案')
        proposal = decision['proposals'][index]
        if proposal['proposal']['action'] != 'hold' and proposal['status'] != 'eligible':
            raise ValueError('该方案没有通过风控，不能记录为采纳')
        return store.save('decision_reviews', {'decision_id': decision_id, 'alternative': index,
            'choice': 'adopted_for_review', 'note': str(body.get('note', ''))[:4000], 'created_at': now(),
            'not_an_execution': True})

    @api.post('/decisions/{decision_id}/review')
    def review(decision_id: str, body: dict):
        store.get('decisions', decision_id)
        note = body.get('note', '')
        if not isinstance(note, str) or not note.strip() or len(note) > 10000:
            raise ValueError('复盘说明需要 1—10000 字')
        return store.save('decision_reviews', {'decision_id': decision_id, 'note': note, 'choice': 'review_note', 'created_at': now()})

    return api
