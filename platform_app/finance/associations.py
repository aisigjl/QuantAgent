"""Dated entity graph with ambiguity, revisions and frozen impact reports."""
import re
import json
from datetime import date, datetime
from zoneinfo import ZoneInfo
from fastapi import APIRouter
from pydantic import Field,model_validator
from .rules import StrictModel
from ..store import now

class Entity(StrictModel):
    id: str = Field(pattern=r'^[A-Za-z0-9_.:-]{1,100}$')
    kind: str = Field(pattern='^(company|sector|index|etf)$')
    name: str = Field(min_length=2,max_length=100)
    ticker: str | None = Field(default=None,pattern=r'^\d{6}$')
    aliases: list[str] = Field(default_factory=list,max_length=30)
    valid_from: date
    valid_to: date | None = None
    source_url: str = Field(pattern='^https://')
    note: str = Field(min_length=1,max_length=2000)
    @model_validator(mode='after')
    def valid(self):
        if self.valid_to and self.valid_to<self.valid_from: raise ValueError('生效区间非法')
        if self.kind in ('company','etf') and not self.ticker: raise ValueError('公司及ETF需要证券代码')
        if any(len(x.strip())<2 for x in self.aliases): raise ValueError('名称别名至少两字，避免泛匹配')
        return self

class Mapping(StrictModel):
    id: str | None = Field(default=None,pattern=r'^[A-Za-z0-9_.:-]{1,100}$')
    source_id: str
    target_id: str
    valid_from: date
    valid_to: date | None = None
    source_url: str = Field(pattern='^https://')
    note: str = Field(min_length=1,max_length=2000)
    @model_validator(mode='after')
    def valid(self):
        if self.valid_to and self.valid_to<self.valid_from: raise ValueError('映射生效区间非法')
        if self.source_id==self.target_id: raise ValueError('关系不能指向自身')
        return self


class Impact(StrictModel):
    account_id: str
    event_id: str
    event_version: int | None = Field(default=None,ge=1)
    resolved_entity_ids: list[str] = Field(default_factory=list,max_length=20)
    resolution_note: str = Field(default='',max_length=2000)


def published_day(value):
    if not value: return None
    stamp=datetime.fromisoformat(value.replace('Z','+00:00'))
    if stamp.tzinfo: stamp=stamp.astimezone(ZoneInfo('Asia/Shanghai'))
    return stamp.date().isoformat()


def dated_records(store,kind,day):
    # A later effective version does not rewrite an earlier period. A corrected
    # end date closes the period rather than resurrecting its previous version.
    with store.db() as db:
        rows=db.execute('SELECT body FROM objects WHERE kind=? ORDER BY id,version DESC',(kind,)).fetchall()
    chosen={}
    for row in rows:
        item=json.loads(row[0])
        if item['id'] not in chosen and item['valid_from']<=day: chosen[item['id']]=item
    return [item for item in chosen.values() if active(item,day)]


def active(item,day): return item['valid_from']<=day and (not item.get('valid_to') or day<=item['valid_to'])


def resolve_entities(text,entities,day):
    candidates=[];confirmed=[];ambiguous=[]
    enabled=[e for e in entities if active(e,day)]
    # Codes are bounded; names may overlap, so shared aliases require review.
    codes=set(re.findall(r'(?<!\d)\d{6}(?!\d)',text))
    for code in sorted(codes):
        hits=[e for e in enabled if e.get('ticker')==code]
        if len(hits)==1: confirmed.append(hits[0]['id'])
        elif hits: ambiguous.append({'mention':code,'candidate_ids':[e['id'] for e in hits]})
    names={name for e in enabled for name in [e['name'],*e.get('aliases',[])] if name in text}
    for name in sorted(names):
        hits=[e for e in enabled if name in [e['name'],*e.get('aliases',[])]]
        if len(hits)==1: confirmed.append(hits[0]['id'])
        else:
            coded=[e for e in hits if e.get('ticker') in codes]
            if len(coded)==1: confirmed.append(coded[0]['id'])
            else: ambiguous.append({'mention':name,'candidate_ids':[e['id'] for e in hits]})
    candidates=sorted(set(confirmed))
    return {'resolved_ids':candidates,'ambiguities':ambiguous}


def paths(start,target,edges,max_depth=3):
    # Relationships indicate association, not causal exposure magnitude.
    queue=[(start,[])];found=[]
    while queue:
        current,path=queue.pop(0)
        if len(path)>=max_depth: continue
        visited={start}|{x['to'] for x in path}
        for edge in edges:
            if current not in (edge['source_id'],edge['target_id']): continue
            other=edge['target_id'] if edge['source_id']==current else edge['source_id']
            if other in visited: continue
            next_path=path+[{'mapping_id':edge['id'],'version':edge['version'],'from':current,'to':other}]
            if other==target: found.append(next_path)
            else: queue.append((other,next_path))
    return sorted(found,key=lambda p:(len(p),str(p)))[:3]


def impact(store,body):
    account=store.get('accounts',body['account_id']);event=store.get('financial_events',body['event_id'],body.get('event_version'))
    if event.get('demo'): raise ValueError('真实持仓关联不使用演示事件')
    published=event.get('published_at')
    if not published: raise ValueError('事件缺少发布时间，不能自动选择历史映射；请先核对事件日期')
    try: day=published_day(published)
    except ValueError: raise ValueError('事件日期无法解析') from None
    entities=dated_records(store,'entities',day)
    ids={e['id'] for e in entities};edges=[e for e in dated_records(store,'entity_mappings',day) if e['source_id'] in ids and e['target_id'] in ids]
    materials=[store.get('evidence',eid) for eid in event['evidence_ids']]
    text='\n'.join(e['normalized'].get('text','') for e in materials)
    resolution=resolve_entities(text,entities,day);matches=[]
    explicit=body.get('resolved_entity_ids',[])
    allowed={i for a in resolution['ambiguities'] for i in a['candidate_ids']}
    if explicit:
        if not set(explicit)<=allowed or not str(body.get('resolution_note','')).strip(): raise ValueError('人工消歧必须从候选中选择并填写依据')
        resolution['manual_resolution']={'ids':explicit,'note':body['resolution_note']}
        resolution['resolved_ids']=sorted(set(resolution['resolved_ids']+explicit))
    for position in account['account']['positions']:
        holdings=[e for e in entities if e.get('ticker')==position['ticker']]
        if len(holdings)!=1:
            matches.append({'ticker':position['ticker'],'classification':'needs_review','reason':'持仓实体缺失或不唯一','paths':[]});continue
        target=holdings[0]['id'];direct=target in resolution['resolved_ids']
        related=[{'subject_id':subject,'paths':paths(subject,target,edges)} for subject in resolution['resolved_ids'] if subject!=target]
        related=[r for r in related if r['paths']]
        classification='direct' if direct else 'indirect' if related else 'needs_review' if resolution['ambiguities'] else 'unrelated'
        matches.append({'ticker':position['ticker'],'entity_id':target,'classification':classification,'paths':related,
            'reason':'直接提及持仓实体' if direct else '存在带日期的行业/指数/ETF关联路径' if related else '没有可核对的直接或间接关系'})
    return store.save('holding_impacts',{'event_id':event['id'],'event_version':event['version'],'account_id':account['id'],'account_version':account['version'],
        'as_of':day,'event_snapshot':event,'account_snapshot':account,'entity_snapshots':entities,'mapping_snapshots':edges,
        'resolution':resolution,'matches':matches,'created_at':now(),'evidence_ids':event['evidence_ids'],
        'note':'关联不是因果影响或买入评分；热度与转载量不参与排序。'})


def affected(store,kind,key):
    field='entity_snapshots' if kind=='entities' else 'mapping_snapshots'
    return [r['id'] for r in store.list('holding_impacts') if any(x['id']==key for x in r[field])]


def router(store):
    api=APIRouter(prefix='/api/v1/finance/associations')
    @api.get('')
    def all_records():
        reports=[]
        for r in store.list('holding_impacts'):
            changed=[]
            for kind,field in [('entities','entity_snapshots'),('entity_mappings','mapping_snapshots')]:
                current={x['id']:x['version'] for x in dated_records(store,kind,r['as_of'])}
                previous={x['id']:x['version'] for x in r[field]}
                for key in current.keys()|previous.keys():
                    if current.get(key)!=previous.get(key): changed.append({'kind':kind,'id':key,'old_version':previous.get(key),'new_version':current.get(key)})
            if store.get('financial_events',r['event_id'])['version']!=r['event_version']: changed.append({'kind':'financial_events','id':r['event_id']})
            reports.append({**r,'changed_references':changed,'needs_recompute':bool(changed)})
        return {'entities':store.list('entities'),'mappings':store.list('entity_mappings'),'reports':reports,'corrections':store.list('association_corrections')}
    @api.post('/entities')
    def entity(body:Entity):
        value=store.save('entities',body.model_dump(mode='json'),body.id)
        if value['version']>1: store.save('association_corrections',{'kind':'entities','object_id':body.id,'new_version':value['version'],'note':body.note,'affected_reports':affected(store,'entities',body.id),'created_at':now()})
        return value
    @api.post('/mappings')
    def mapping(body:Mapping):
        source=store.get('entities',body.source_id);target=store.get('entities',body.target_id)
        if (source['kind'],target['kind']) not in {('company','sector'),('company','index'),('sector','index'),('etf','index')}:
            raise ValueError('支持公司→行业/指数、行业→指数及ETF→指数映射')
        value=store.save('entity_mappings',{**body.model_dump(mode='json',exclude={'id'}),'source_version':source['version'],'target_version':target['version']},body.id)
        if value['version']>1: store.save('association_corrections',{'kind':'entity_mappings','object_id':value['id'],'new_version':value['version'],'note':body.note,'affected_reports':affected(store,'entity_mappings',value['id']),'created_at':now()})
        return value
    @api.post('/impacts')
    def analyze(body:Impact): return impact(store,body.model_dump())
    return api
