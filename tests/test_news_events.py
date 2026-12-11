import pytest
from fastapi.testclient import TestClient
from platform_app.api import create_app
from platform_app.store import Store
from platform_app.finance.evidence import save_evidence
from platform_app.finance.events import extract_materials, confirm_relation


def article(store,text,url='https://www.cls.cn/detail/1',title='新闻标题'):
    return save_evidence(store,'news','测试来源',url,'<original>'+text+'</original>',
        {'text':text,'text_complete':True,'title':title,'tickers':['600000']},'collected',published_at='2026-11-25T18:00:00+08:00')


def test_quotes_are_exact_spans_and_copies_not_independent_confirmation(tmp_path):
    store=Store(tmp_path/'db')
    body='600000公司公告，2026年前三季度营业收入同比增长10%，公司提醒投资者关注现金流变化与后续项目投产情况。另据公告，公司将于下月召开股东大会。'
    first=article(store,body)
    second=article(store,body,url='https://finance.sina.com.cn/story',title='转载的新标题')
    result=extract_materials(store,[{'evidence_id':first['id'],'excerpt':'伪造的结果'},{'evidence_id':second['id']}])
    assert len(result['events'])==1
    event=result['events'][0]
    assert event['copy_status']=='same_text_multiple_urls'
    assert len(event['source_records'])==2
    assert len(store.list('news_extractions'))==2
    for fact in result['facts']:
        original=store.get('evidence',fact['evidence_id'])['normalized']['text']
        assert original[fact['start']:fact['end']]==fact['quote']
        assert '伪造' not in fact['quote']
        assert fact['status']=='reported_claim_not_independently_verified'
    again=extract_materials(store,[{'evidence_id':first['id']}])
    assert len(store.list('news_extractions'))==2
    assert again['events'][0]['version']==event['version']


def test_updates_and_shared_quotes_are_candidates_until_review(tmp_path):
    store=Store(tmp_path/'db')
    common='600000公司公告，2026年前三季度营业收入同比增长10%，公司提醒投资者关注现金流变化与后续项目投产情况。'
    original=article(store,common+'原计划下月召开股东大会。')
    first=extract_materials(store,[{'evidence_id':original['id']}])['events'][0]
    update=article(store,common+'最新进展：股东大会延期至次月。')
    second=extract_materials(store,[{'evidence_id':update['id']}])['events'][0]
    assert first['id']!=second['id']
    candidate=store.list('event_relations')[0]
    assert candidate['kind']=='followup_candidate' and candidate['status']=='pending_review'
    body={'from_event_id':first['id'],'to_event_id':second['id'],'from_version':first['version'],
          'to_version':second['version'],'kind':'followup','note':'原公告与更新公告中的会议时间发生变化，已核对原文。'}
    confirmed=confirm_relation(store,body)
    assert confirmed['status']=='user_confirmed'
    assert len(confirmed['evidence_ids'])==2
    assert confirmed['from_version']==first['version']
    with pytest.raises(ValueError):confirm_relation(store,{**body,'from_version':999})
    # A different source sharing a sentence is not silently grouped as the same fact/event.
    other=article(store,common+'分析师认为后续业绩仍存在不确定性。',url='https://finance.sina.com.cn/new')
    third=extract_materials(store,[{'evidence_id':other['id']}])['events'][0]
    assert third['id'] not in (first['id'],second['id'])
    assert any(r['kind']=='same_fact_candidate' and r['status']=='pending_review' for r in store.list('event_relations'))
    assert store.get('event_relations',confirmed['id'])['status']=='user_confirmed'


def test_different_number_is_not_deduplicated_and_relations_require_evidence(tmp_path):
    app=create_app(tmp_path/'db');c=TestClient(app);store=app.state.store
    first=article(store,'公司公告报告期营收同比增长10%，后续将继续推进项目建设。')
    second=article(store,'公司公告报告期营收同比增长20%，后续将继续推进项目建设。',url='https://www.cls.cn/detail/2')
    values=extract_materials(store,[{'evidence_id':first['id']},{'evidence_id':second['id']}])
    assert len(values['events'])==2
    a,b=values['events']
    response=c.post('/api/v1/finance/events/relations',json={'from_event_id':a['id'],'to_event_id':b['id'],
        'from_version':a['version'],'to_version':b['version'],'kind':'contradiction','note':'数字冲突，尚未确认哪一条正确。'})
    assert response.status_code==200
    assert response.json()['kind']=='contradiction'
    assert c.post('/api/v1/finance/events/relations',json={'from_event_id':a['id'],'to_event_id':a['id'],'kind':'same_fact','note':'重复'}).status_code==422


def test_report_binds_extracted_event_versions(tmp_path):
    from platform_app.finance.service import execute_financial
    store=Store(tmp_path/'db')
    first=article(store,'公司公告报告期营业收入同比增长10%，公司将继续推进项目建设。')
    extracted=extract_materials(store,[{'evidence_id':first['id']}])
    frozen=extracted['events'][0]
    second=article(store,first['normalized']['text'],url='https://www.cls.cn/detail/copy')
    extract_materials(store,[{'evidence_id':second['id']}])
    run=store.new_run({})
    report=execute_financial(store,run,'finance.report',{'articles':[{'evidence_id':first['id']}],'extraction':extracted})
    assert report['events'][0]['version']==frozen['version']
    assert report['events'][0]['evidence_ids']==[first['id']]
    assert report['materials'][0]['facts'][0]['evidence_id']==first['id']
