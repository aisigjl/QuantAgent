"""Extractive, source-bound claims and auditable relationships between news records."""
import hashlib
import re

from ..store import now


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def normalized(value):
    return re.sub(r'\s+', '', value)


def extract_claims(source):
    text = source['normalized']['text']
    claims = []
    # Quotes preserve exact character offsets; no model-generated sentence is a fact source.
    for match in re.finditer(r'[^。！？!?\n]+[。！？!?]?|[^\n]+$', text):
        start, end = match.span()
        while start < end and text[start].isspace():start += 1
        while end > start and text[end-1].isspace():end -= 1
        quote = text[start:end]
        if not 8 <= len(quote) <= 600:
            continue
        claims.append({'id':'claim_'+digest(source['id']+':'+str(start)+':'+str(end))[:24],
            'document_title':source['normalized']['title'], 'quote':quote,'start':start,'end':end,'evidence_id':source['id'],
            'quote_hash':digest(normalized(quote)), 'source':source['source'],'url':source['url'],
            'published_at':source.get('published_at'),'status':'reported_claim_not_independently_verified'})
        if len(claims) >= 20:break
    return claims


def extract_materials(store, articles, demo=False):
    facts, selected_events, seen, brief = [], {}, set(), []
    for article in articles:
        evidence_id=article['evidence_id']
        if evidence_id in seen:continue
        seen.add(evidence_id)
        source=store.get('evidence',evidence_id)
        if source['kind']!='news' or source['quality']!=('demo' if demo else 'collected'):
            raise ValueError('事实摘录只能来自已采集的新闻原文')
        extraction_id='extract_'+evidence_id
        try:
            extraction=store.get('news_extractions',extraction_id)
        except KeyError:
            claims=extract_claims(source)
            extraction=store.save('news_extractions',{'evidence_id':evidence_id,'claims':claims,
                'demo':demo, 'method':'exact_source_spans_v1','created_at':now(),
                'note':'来源陈述摘录，保留原文字句，不代表事实已经独立核实。最多选取20句，不能替代阅读全文。'},extraction_id)
        facts.extend(extraction['claims'])
        brief.extend(extraction['claims'][:2])
        body=source['normalized']['text']
        event_id=('demo_news_' if demo else 'news_')+digest(normalized(body) if source['normalized'].get('text_complete') else evidence_id)[:24]
        all_events=store.list('financial_events')
        previous=next((e for e in all_events if e['id']==event_id),None)
        records=list((previous or {}).get('source_records',[]))
        if evidence_id not in {r['evidence_id'] for r in records}:
            records.append({'evidence_id':evidence_id,'source':source['source'],'url':source['url'],
                'title':source['normalized']['title'],'published_at':source.get('published_at'),'fetched_at':source['fetched_at']})
            quote_hashes=sorted({c['quote_hash'] for c in extraction['claims'] if len(c['quote'])>=40})
            event=store.save('financial_events',{'demo':demo,'title':source['normalized']['title'],'excerpt':body[:2500],
                'evidence_ids':[r['evidence_id'] for r in records],'source_records':records,
                'tickers':source['normalized'].get('tickers',[]),'quote_hashes':quote_hashes,
                'published_at':source.get('published_at'),'fetched_at':source['fetched_at'],
                'dedup_method':'exact_full_normalized_body' if source['normalized'].get('text_complete') else 'incomplete_text_not_auto_merged','status':'source_material',
                'copy_status':'same_text_multiple_urls' if len({r['url'] for r in records})>1 else 'single_document'},event_id)
            # Similarity is only a review candidate. It never silently merges events.
            for other in all_events:
                if other.get('demo',False)!=demo or other['id']==event_id or not other.get('source_records'):continue
                same_url=any(r['url']==source['url'] for r in other['source_records'])
                common=set(quote_hashes)&set(other.get('quote_hashes',[]))
                if not same_url and not common:continue
                candidate_id='relation_'+digest(other['id']+':'+event_id)[:24]
                try:
                    store.get('event_relations',candidate_id)
                    continue
                except KeyError:pass
                store.save('event_relations',{'from_event_id':other['id'],'to_event_id':event_id,
                    'from_version':other['version'],'to_version':event['version'],
                    'kind':'followup_candidate' if same_url else 'same_fact_candidate','status':'pending_review',
                    'reason':'同一来源页面正文发生变化，可能为修订或进展。' if same_url else '存在相同原文句子，需要核对主体与时间。',
                    'shared_quote_hashes':sorted(common),'created_at':now()},candidate_id)
        else:
            event=previous
        selected_events[event_id]=event
    return {'facts':facts,'analyst_brief':{'claims':brief,'coverage':'每篇最多两条原文陈述，仅供摘要分析，不能冒充全文核实'},'events':list(selected_events.values()),'evidence_ids':list(seen),
            'note':'同文资料不计为独立事实确认；关系候选需人工核对。'}


def confirm_relation(store, body):
    source_id,target_id=body.get('from_event_id'),body.get('to_event_id')
    if not isinstance(source_id,str) or not isinstance(target_id,str) or source_id==target_id:
        raise ValueError('请选择两个不同事件')
    if body.get('kind') not in ('reprint','same_fact','followup','contradiction','unrelated'):
        raise ValueError('请选择转载、同一事实、后续进展、冲突或无关')
    note=body.get('note','')
    if not isinstance(note,str) or not 1<=len(note.strip())<=4000:
        raise ValueError('请填写核对依据，最长4000字')
    first=store.get('financial_events',source_id)
    second=store.get('financial_events',target_id)
    if body.get('from_version') != first['version'] or body.get('to_version') != second['version']:
        raise ValueError('事件版本已变化，请刷新并核对后再确认')
    relation_id='relation_'+digest(source_id+':'+target_id)[:24]
    return store.save('event_relations',{'from_event_id':source_id,'to_event_id':target_id,
        'from_version':first['version'],'to_version':second['version'], 'kind':body['kind'],
        'status':'user_confirmed','note':note.strip(),'confirmed_at':now(),
        'evidence_ids':sorted(set(first['evidence_ids']+second['evidence_ids']))},relation_id)
