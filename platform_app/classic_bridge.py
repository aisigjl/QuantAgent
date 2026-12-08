"""Opt-in legacy bindings. Never rewrites legacy JSON settings or credentials."""
import time
import os
from fastapi import APIRouter
from .store import Store
from .agents import agent_snapshot


def binding(store=None):
    store=store or Store()
    try: return store.get('classic_bindings','default')
    except KeyError: return {'connection_id':'','agent_id':''}


def model_settings():
    if not os.getenv('TRADEAI_DB'): return None
    store=Store();bound=binding(store)
    if not bound.get('connection_id'): return None
    connection=store.get('connections',bound['connection_id'])
    from .security import get_secret
    return {'llm_base_url':connection['base_url'],'llm_model':connection['model'],
            'llm_api_key':get_secret(connection.get('credential_ref')) or '', 'platform_binding':True}


class QueuedChat:
    def __init__(self, store, agent, history):
        self.store,self.agent,self.history=store,agent,history
    def chat_stream(self,message):
        run=self.store.new_run({'kind':'agent','title':message[:100],'agent_id':self.agent['id'],
            'input':{'question':message,'conversation':self.history[-20:]},'origin':'classic_chat',
            'snapshot':agent_snapshot(self.store,self.agent)})
        yield {'type':'tool_call','tool_name':'统一任务后台 · '+run['id']}
        cursor=0
        queued_at=time.monotonic()
        while True:
            current=self.store.run(run['id'])
            for event in self.store.events(run['id'],cursor):
                cursor=event['seq']
                if event['type'] in ('tool_started','model_started'):
                    yield {'type':'tool_call','tool_name':event.get('tool_id','模型研究')}
            if current['status']=='succeeded':
                data=self.store.read_artifact(current['artifact_id'])['data']
                yield {'type':'final','content':data.get('answer','任务已完成')+'\n\n[查看调用与成果](/studio/?page=任务与成果&run='+run['id']+')','stats':{'tool_calls':current['usage'].get('tool_calls',0),'total_tokens':current['usage'].get('prompt_tokens',0)+current['usage'].get('completion_tokens',0)}}
                return
            if current['status']=='queued' and time.monotonic()-queued_at>30:
                yield {'type':'final','content':'任务仍在排队，请检查工作进程。[查看任务](/studio/?page=任务与成果&run='+run['id']+')','stats':{}}
                return
            if current['status'] not in ('queued','running'):
                yield {'type':'final','content':'任务状态：'+current['status']+'。'+current.get('error','')+'\n[查看任务](/studio/?page=任务与成果&run='+run['id']+')','stats':{}}
                return
            time.sleep(.4)


def chat_adapter(history):
    if not os.getenv('TRADEAI_DB'): return None
    store=Store();bound=binding(store)
    if not bound.get('agent_id'): return None
    # Worker availability is reported in the platform; the queue remains durable.
    return QueuedChat(store,store.get('agents',bound['agent_id']),history)


def router(store):
    api=APIRouter(prefix='/api/v1/classic-bindings')
    @api.get('')
    def get():
        from web.utils.persistence import load_settings
        old=load_settings()
        return {**binding(store),'legacy':{'model':old.get('llm_model'),'base_url':old.get('llm_base_url')},
                'note':'市场分析使用绑定模型；对话使用绑定研究员和统一后台；未绑定时保留原配置。经典多Agent继续使用原配置，可在案例库运行统一后台的多Agent流程。'}
    @api.post('')
    def save(body:dict):
        connection_id=body.get('connection_id','');agent_id=body.get('agent_id','')
        if connection_id:
            c=store.get('connections',connection_id)
            if c['kind']!='model' or not c.get('model'): raise ValueError('需要已配置模型的连接')
        if agent_id: agent_snapshot(store,store.get('agents',agent_id))
        return store.save('classic_bindings',{'connection_id':connection_id,'agent_id':agent_id},'default')
    return api
