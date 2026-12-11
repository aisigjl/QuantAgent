"""Predeclared windows, complete parameter trials and untouched final holdout."""
from datetime import date
from itertools import product
from fastapi import APIRouter
from pydantic import Field, model_validator
from .rules import StrictModel, instrument
from .strategy import Strategy, simulate
from .evidence import validate_bars
from .quality import fingerprint
from ..store import now

class Study(StrictModel):
    name: str = Field(min_length=1,max_length=200)
    history_id: str
    configuration: Strategy
    train_start: date
    train_end: date
    validation_start: date
    validation_end: date
    test_start: date
    test_end: date
    fast_values: list[int] = Field(min_length=1,max_length=5)
    slow_values: list[int] = Field(min_length=1,max_length=5)
    walk_train_sessions: int = Field(default=60,ge=20,le=500)
    walk_test_sessions: int = Field(default=20,ge=5,le=120)
    parent_id: str | None = None
    @model_validator(mode='after')
    def windows(self):
        if not self.train_start<=self.train_end<self.validation_start<=self.validation_end<self.test_start<=self.test_end:
            raise ValueError('训练、验证和测试窗口必须按时间严格分离')
        if len(set(self.fast_values))!=len(self.fast_values) or len(set(self.slow_values))!=len(self.slow_values):
            raise ValueError('参数邻域不能包含重复值')
        for fast,slow in product(self.fast_values,self.slow_values):
            Strategy.model_validate({**self.configuration.model_dump(),'fast':fast,'slow':slow})
        return self



def prior_exposures(store, study):
    spec = study['spec']
    ticker = study['history_snapshot']['normalized']['ticker']
    studies = {record['id']: record for record in store.list('research_studies')}
    return [item for item in store.list('research_exposures')
            if (previous := studies.get(item['study_id'])) is not None
            and previous['history_snapshot']['normalized']['ticker'] == ticker
            and previous['spec']['test_start'] <= spec['test_end']
            and spec['test_start'] <= previous['spec']['test_end']]

def prepare(store, body):
    spec=body.model_dump(mode='json');history=store.get('evidence',body.history_id)
    if history['kind']!='history' or history['quality']!='verified':
        raise ValueError('样本外研究需要真实、校验通过的历史证据，演示证据不能使用')
    bars=validate_bars(history['normalized']['bars']);instrument(history['normalized']['ticker'])
    max_window=max(body.slow_values)
    for prefix in ('train','validation','test'):
        start,end=spec[prefix+'_start'],spec[prefix+'_end']
        if not bars[0]['date']<=start<=end<=bars[-1]['date']:
            raise ValueError('历史证据未完整覆盖 '+prefix+' 窗口')
        if len([b for b in bars if b['date']<start])<max_window:
            raise ValueError('每个窗口需要此前至少 '+str(max_window)+' 条预热日线')
        if len([b for b in bars if start<=b['date']<=end])<5:
            raise ValueError('每个评估窗口至少需要5条日线')
    development=[b for b in bars if spec['train_start']<=b['date']<=spec['validation_end']]
    folds=(len(development)-body.walk_train_sessions)//body.walk_test_sessions
    if not 1<=folds<=12: raise ValueError('开发区间和走步长度应产生1—12个完整折次')
    parent=store.get('research_studies',body.parent_id) if body.parent_id else None
    return store.save('research_studies',{'spec':spec,'history_snapshot':history,
        'fingerprint':fingerprint([spec,history]),'created_at':now(),'status':'frozen',
        'parent_id':body.parent_id,'parent_fingerprint':parent['fingerprint'] if parent else None,
        'protocol':'训练记录全部候选，按验证期收益最高选择；收益相同时取回撤较小、窗口较小者。最终测试集只评价已选参数。走步在开发区间内进行，各折独立本金。',
        'limitations':['原始行情可能已被研究者查看；系统冻结窗口不能消除先验人工选择偏差。','修改必须新建实验，关联父实验并保留全部结果。']})


def measure(study, config, start, end, stress=False, baseline=False):
    history=study['history_snapshot'];bars=[b for b in history['normalized']['bars'] if b['date']<=end]
    result=simulate(history['normalized']['ticker'],bars,config,history['id'],stress=stress,baseline=baseline,
        corporate_actions=history['normalized'].get('corporate_actions',[]),trade_start=start)
    return result


def compact(result):
    return {key:result[key] for key in ('return_pct','max_drawdown_pct','sharpe','final_equity','open_quantity')} | {'trades':len(result['trades']),'rejected':len(result['rejected'])}


def execute(store,run,args):
    study=store.get('research_studies',args['study_id'],args['version']);s=study['spec']
    configurations=[{**s['configuration'],'fast':f,'slow':l} for f,l in product(s['fast_values'],s['slow_values'])]
    def check():
        if store.run(run['id'])['status']=='cancelled':
            from ..agents import RunCancelled
            raise RunCancelled('研究已取消；已完成尝试保留')
    def trial(config,phase,start,end):
        check();key=run['id']+':'+fingerprint([phase,config,start,end])
        try:
            saved=store.get('research_trials',key)
            if saved['status'] in ('completed','failed'): return saved
        except KeyError: pass
        value={'study_id':study['id'],'run_id':run['id'],'phase':phase,'configuration':config,'start':start,'end':end,'status':'running','started_at':now()}
        store.save('research_trials',value,key)
        try: value.update(status='completed',metrics=compact(measure(study,config,start,end)))
        except ValueError as exc: value.update(status='failed',error=str(exc))
        saved=store.save('research_trials',{**value,'finished_at':now()},key)
        store.event(run['id'],'research_trial',phase=phase,status=saved['status'])
        return saved
    attempts=[]
    for config in configurations:
        train=trial(config,'train',s['train_start'],s['train_end'])
        validation=trial(config,'validation',s['validation_start'],s['validation_end'])
        attempts.append({'configuration':config,'train':train,'validation':validation})
    eligible=[a for a in attempts if a['train']['status']==a['validation']['status']=='completed']
    if not eligible: raise ValueError('全部参数尝试失败，请查看尝试账本；不会选择失败或缺失结果')
    def rank(value):
        m=value['metrics'];c=value['configuration']
        return (-m['return_pct'],m['max_drawdown_pct'],c['fast'],c['slow'])
    selected=min(eligible,key=lambda a:rank(a['validation']))['configuration']
    # Rolling evaluation is confined to development data, never the final holdout.
    development=[b for b in study['history_snapshot']['normalized']['bars'] if s['train_start']<=b['date']<=s['validation_end']]
    folds=[];offset=s['walk_train_sessions']
    while offset+s['walk_test_sessions']<=len(development):
        if len(folds)>=12: raise ValueError('走步折数超过12，请增大每折测试长度并新建实验')
        first=development[offset-s['walk_train_sessions']]['date'];last=development[offset-1]['date']
        choices=[trial(c,'walk_train_'+str(len(folds)),first,last) for c in configurations]
        choices=[x for x in choices if x['status']=='completed']
        if not choices: raise ValueError('走步训练窗口没有有效参数')
        winner=min(choices,key=rank)['configuration']
        start=development[offset]['date'];end=development[offset+s['walk_test_sessions']-1]['date']
        test=trial(winner,'walk_test_'+str(len(folds)),start,end)
        folds.append({'train_start':first,'train_end':last,'test_start':start,'test_end':end,'selected':winner,'result':test})
        offset+=s['walk_test_sessions']
    if not folds: raise ValueError('开发区间不足一个完整走步窗口，请调整预设窗口并新建实验')
    check()
    # Once evaluated, the holdout is conservatively considered exposed even if the client disconnects.
    exposure=store.save('research_exposures',{'study_id':study['id'],'run_id':run['id'],'selected':selected,'at':now(),'note':'测试结果即将生成，此窗口不得继续调参后冒充未见测试集'},run['id'])
    test=measure(study,selected,s['test_start'],s['test_end'])
    stress=measure(study,selected,s['test_start'],s['test_end'],stress=True)
    baseline=measure(study,selected,s['test_start'],s['test_end'],baseline=True)
    metrics=[x['validation']['metrics']['return_pct'] for x in eligible]
    result={'study_id':study['id'],'study_version':study['version'],'run_id':run['id'],'fingerprint':study['fingerprint'],
        'selected':selected,'attempts':attempts,'walk_forward':folds,'test':test,'stress':stress,'buy_hold':baseline,'cash_return_pct':0,
        'stability':{'valid_candidates':len(eligible),'all_candidates':len(configurations),'validation_return_min':min(metrics),'validation_return_max':max(metrics),'positive_fraction':sum(m>0 for m in metrics)/len(metrics)},
        'exposure_id':exposure['id'],'validation_status':'research_only','limitations':study['limitations']+test['limitations'],
        'previously_exposed':any(item['run_id']!=run['id'] for item in prior_exposures(store,study)),
        'summary':'完成预设参数邻域、开发区走步和冻结测试窗口评价；不是策略获利证明。'}
    return store.save('research_results',result,run['id'])


def router(store):
    api=APIRouter(prefix='/api/v1/finance/research')
    @api.get('')
    def studies():
        return [{**study,'previously_exposed':bool(prior_exposures(store,study))} for study in store.list('research_studies')]
    @api.post('')
    def create(body:Study): return prepare(store,body)
    @api.get('/{study_id}')
    def frozen_study(study_id: str):
        return store.get('research_studies', study_id)

    @api.get('/{study_id}/results')
    def results(study_id:str):
        store.get('research_studies',study_id)
        return {'results':[r for r in store.list('research_results') if r['study_id']==study_id],
                'trials':[r for r in store.list('research_trials') if r['study_id']==study_id],
                'exposures':[r for r in store.list('research_exposures') if r['study_id']==study_id]}
    @api.post('/{study_id}/runs')
    def launch(study_id:str,body:dict):
        from ..runtime import snapshot
        study=store.get('research_studies',study_id)
        return store.new_run({'title':'样本外研究 · '+study['spec']['name'],'tool_id':'research.oos','input':{'study_id':study_id,'version':study['version']},'snapshot':snapshot(store,'research.oos')},'research-study:'+study_id)
    return api
