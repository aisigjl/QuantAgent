"""Versioned scenario drafts using the existing DAG, Agent and audit runtime."""
import copy
import json
from datetime import date, timedelta
from fastapi import APIRouter
from pydantic import BaseModel, Field
from .agents import AgentDefinition
from .finance.service import FinancialRun, make_workflow
from .workflows import WorkflowDraft, validate_graph

CATALOG = [
    {'id':'stock','name':'单股研究','kind':'technical','roles':['技术研究员'],'steps':['历史行情','技术指标','研究员解读'],'tools':['finance.history','finance.technical'],'result':'带日期和证据引用的研究报告'},
    {'id':'portfolio','name':'持仓复核','kind':'portfolio','roles':['持仓研究员'],'steps':['账户快照','行情证据','备选方案','程序风控','人工确认'],'tools':['finance.quotes','finance.risk'],'result':'互斥备选方案、拒单原因和选择记录'},
    {'id':'daily','name':'事件日报','kind':'daily','roles':['情报研究员'],'steps':['新闻原文','事实摘录','归并','引用日报'],'tools':['finance.news','finance.extract','finance.report'],'result':'区分原文与解读的事件日报'},
    {'id':'team','name':'多Agent协作','kind':'portfolio','roles':['情报分析师','技术分析师','风控研究员','首席策略师'],'steps':['情报研究','技术研究','风险复核','首席汇总','程序风控','人工确认'],'tools':['finance.news','finance.extract','finance.history','finance.technical','finance.quotes','finance.risk'],'result':'角色意见、证据、分歧与最终风控方案'},
]

class Draft(BaseModel):
    mode: str = Field(default='demo', pattern='^(demo|live)$')
    connection_id: str = ''
    account_id: str = ''
    ticker: str = Field(default='600000', pattern=r'^\d{6}$')
    query: str = Field(default='公司公告与经营风险', max_length=200)
    start: str = '2026-06-01'
    end: str = '2026-11-25'
    instructions: str = Field(default='引用证据，区分事实与判断，说明缺失项和限制。', max_length=5000)
    authorized_tools: list[str] = Field(default_factory=list, max_length=20)
    max_model_calls: int = Field(default=3, ge=1, le=10)
    max_tool_calls: int = Field(default=6, ge=0, le=20)

class VirtualStore:
    def __init__(self, store, objects): self.store, self.objects = store, objects
    def list(self, kind): return self.store.list(kind)
    def get(self, kind, key, version=None):
        return copy.deepcopy(self.objects[(kind,key)]) if (kind,key) in self.objects else self.store.get(kind,key,version)


def compile_case(store, draft):
    template, cfg = draft['template'], Draft.model_validate(draft['configuration'])
    demo = cfg.mode == 'demo'
    if not demo and not set(template['tools']).issubset(cfg.authorized_tools):
        raise ValueError('请在案例中明确授权所需工具；保存草案不会自动授权')
    if date.fromisoformat(cfg.start) >= date.fromisoformat(cfg.end):
        raise ValueError('历史起点必须早于终点')
    from .finance.rules import instrument, Account
    instrument(cfg.ticker)
    if not demo and template['kind']=='portfolio':
        from .quality import market_date, latest_calendar
        market_date(latest_calendar(store))
    objects = {}
    connection_id = cfg.connection_id
    if demo:
        connection_id = 'case-demo-model'
        objects[('connections',connection_id)] = {'id':connection_id,'version':1,'kind':'model','model':'offline-fixture-v1','base_url':'https://offline.invalid','timeout':10}
    elif not connection_id:
        raise ValueError('请先在设置中配置模型连接，然后在案例中选择')
    account_id = cfg.account_id
    if demo:
        account_id = 'case-demo-account'
        objects[('accounts',account_id)] = {'id':account_id,'version':1,'account':Account(name='离线演示账户',cash=100000).model_dump()}
    elif template['kind']=='portfolio' and not account_id:
        raise ValueError('请先在账户与复盘保存账户，再选择该账户')
    for index, role in enumerate(template['roles']):
        key = 'case-role-'+str(index)
        agent = AgentDefinition(name=role, connection_id=connection_id, instructions=role+'。'+cfg.instructions,
            tool_ids=[], max_model_calls=cfg.max_model_calls, max_tool_calls=cfg.max_tool_calls).model_dump(exclude={'id'})
        objects[('agents',key)] = {**agent,'id':key,'version':1}
    proxy = VirtualStore(store, objects)
    body = FinancialRun(kind=template['kind'], title=template['name'], account_id=account_id or None,
        agent_id='case-role-0', tickers=[cfg.ticker],query=cfg.query,start=cfg.start,end=cfg.end)
    run = make_workflow(proxy, body)
    graph = run['snapshot']['workflow']
    ref = lambda path: {'$ref':'nodes.'+path}
    if template['id']=='stock':
        graph['nodes'] = [n for n in graph['nodes'] if n['id']!='output'] + [
            {'id':'analyst','type':'agent','config':{'agent_id':'case-role-0','arguments':{'task':cfg.instructions,'technical':ref('technical.data')}}},
            {'id':'output','type':'output','config':{'value':ref('analyst')}}]
        graph['edges'] = [e for e in graph['edges'] if e['target']!='output'] + [{'source':'technical','target':'analyst'},{'source':'analyst','target':'output'}]
    if template['id']=='team':
        graph['nodes'] = [n for n in graph['nodes'] if n['id']!='analyst']
        graph['edges'] = [e for e in graph['edges'] if 'analyst' not in (e['source'],e['target'])]
        def add(key, kind, parents, **config):
            graph['nodes'].append({'id':key,'type':kind,'config':config})
            graph['edges'].extend({'source':p,'target':key} for p in parents)
        add('news','tool',['market'],tool_id='finance.news',arguments={'query':cfg.query,'tickers':[cfg.ticker]})
        add('extract','tool',['news'],tool_id='finance.extract',arguments={'articles':ref('news.data.articles')})
        add('history','tool',['market'],tool_id='finance.history',arguments={'ticker':cfg.ticker,'start':cfg.start,'end':cfg.end})
        add('technical','tool',['history'],tool_id='finance.technical',arguments={'evidence_id':ref('history.data.evidence_id')})
        add('news_role','agent',['extract'],agent_id='case-role-0',arguments={'task':'情报研究：区分事实与推测，列出引用及缺失。','evidence':ref('extract.data')})
        add('tech_role','agent',['technical'],agent_id='case-role-1',arguments={'task':'技术研究：描述历史指标与局限。','evidence':ref('technical.data')})
        add('risk_role','agent',['news_role','tech_role'],agent_id='case-role-2',arguments={'task':'审查证据缺失、不同意见与风险；不替代程序数量校验。','news':ref('news_role'),'technical':ref('tech_role'),'market':ref('market.data')})
        add('analyst','agent',['risk_role'],agent_id='case-role-3',arguments={'task':'汇总分歧。只返回 JSON {"proposals":[{"ticker":"'+cfg.ticker+'","action":"hold","quantity":0,"reason":"引用证据并解释"}]}，可增加 buy/sell 互斥备选，买入必须有 stop_price。','review':ref('risk_role'),'market':ref('market.data'),'account':proxy.get('accounts',account_id)['account']})
        graph['edges'].append({'source':'analyst','target':'risk'})
    graph = WorkflowDraft.model_validate(graph).model_dump(exclude={'id'})
    frozen = validate_graph(proxy, graph)
    frozen['reference_data']=run['snapshot']['reference_data']
    if demo: frozen['demo'] = {'version':1,'ticker':cfg.ticker,'market_date':'2026-11-25','account':objects[('accounts',account_id)]}
    return {**run,'title':('【离线演示】' if demo else '')+template['name'], 'snapshot':{**frozen,'workflow':graph},
        'case_id':draft['id'],'case_version':draft['version'],'case_template':template,'demo':demo,
        'context':{'ticker':cfg.ticker,'account_id':None if demo else account_id}}


def demo_complete(run, messages):
    """Deterministic simulated responses, never sent to a provider."""
    inputs=json.loads(messages[-1]['content'])['input']
    if 'market' in inputs and ('account' in inputs or 'review' in inputs):
        answer=json.dumps({'proposals':[{'ticker':run['snapshot']['demo']['ticker'],'action':'hold','quantity':0,'reason':'离线演示：维持现状；证据仅用于验证流程。'}]},ensure_ascii=False)
    else:
        answer='【离线模拟模型】已检查所提供的样例证据。结论：只演示研究流程，不构成真实市场判断。依据：'+json.dumps(inputs,ensure_ascii=False)[:3500]+'\n缺失：真实行情、独立核验与实际模型判断。'
    return {'content':answer}, {'prompt_tokens':0,'completion_tokens':0}


def demo_data(store, run, operation, args):
    from .finance.evidence import save_evidence
    demo=run['snapshot']['demo'];ticker=demo['ticker']
    if operation=='history':
        bars=[];day=date(2026,6,1)
        while day<=date(2026,11,25):
            if day.weekday()<5:
                price=round(10+len(bars)*.01,2)
                bars.append({'date':day.isoformat(),'open':price,'close':price,'high':round(price+.1,2),'low':round(price-.1,2),'volume':100000})
            day+=timedelta(days=1)
        normalized={'ticker':ticker,'bars':bars}
    elif operation=='quotes':
        normalized={ticker:{'ticker':ticker,'name':'演示证券','price':10.,'prev_close':10.,'limit_up':11.,'limit_down':9.,'volume':100000,'quality':'demo','market_date':demo['market_date']}}
    elif operation=='news':
        normalized={'title':'离线样例公告','text':ticker+' 演示公司发布经营公告。本材料仅用于测试，不是真实新闻。','published_at':'2026-11-25T10:00:00+08:00','parse_complete':True}
    else: return None
    kind={'history':'history','quotes':'quotes','news':'news'}[operation]
    item=save_evidence(store,kind,'离线演示','https://offline.invalid/sample',normalized,normalized,'demo',market_date=demo['market_date'],published_at='2026-11-25T10:00:00+08:00')
    if operation=='history': return {'evidence_id':item['id'],'demo':True}
    if operation=='quotes': return {'quotes':normalized,'evidence_ids':[item['id']],'demo':True}
    return {'articles':[{'evidence_id':item['id']}],'demo':True}


def router(store):
    api=APIRouter(prefix='/api/v1/cases')
    @api.get('')
    def catalog(): return [{**t,'version':1,'budget':'每角色默认3次模型调用；工作流总计最多50次调用','failure':'缺少连接、权限、账户或合格数据时阻断；结果不明不自动重发。'} for t in CATALOG]
    @api.get('/drafts')
    def drafts(): return store.list('case_drafts')
    @api.post('/{case_id}/instantiate')
    def instantiate(case_id:str, body:Draft):
        template=next((t for t in CATALOG if t['id']==case_id),None)
        if not template: raise ValueError('未知案例')
        return store.save('case_drafts',{'template':{**template,'version':1},'configuration':body.model_dump()})
    @api.put('/drafts/{draft_id}')
    def update(draft_id:str, body:Draft):
        draft=store.get('case_drafts',draft_id)
        return store.save('case_drafts',{'template':draft['template'],'configuration':body.model_dump()},draft_id)
    @api.post('/drafts/{draft_id}/runs')
    def launch(draft_id:str, body:dict):
        version=body.get('version')
        if type(version) is not int: raise ValueError('运行必须指定已保存草案版本')
        draft=store.get('case_drafts',draft_id,version)
        return store.new_run(compile_case(store,draft),body.get('request_key'))
    return api
