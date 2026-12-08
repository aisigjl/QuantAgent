"""Keep main's seven-page shell while adding the unified platform under /studio/."""
import json
import os
import subprocess
import sys
from pathlib import Path


def test_classic_root_preserves_all_pages_and_embeds_extensions(tmp_path):
    script='''
from fastapi.testclient import TestClient
from platform_app.api import create_app
app=create_app(classic=True)
with TestClient(app) as client:
    root=client.get('/')
    assert root.status_code==200 and 'QuantAgent' in root.text
    config=client.get('/config').json()
    tabs=[c['props'].get('label') for c in config['components'] if c['type'] in ('tab','tabitem')]
    assert set(['总览','行情与研究','策略实验','账户与复盘','Agent 工作室','任务与成果','设置','市场仪表盘','K线与经典分析','对话','经典多Agent研判','原功能模型配置']).issubset(tabs),tabs
    assert '首页与快讯' not in tabs and '任务摘要与快捷研究' not in tabs
    assert any(c['props'].get('value')=='分析所选快讯' for c in config['components'] if c['type']=='button')
    assert '经典回测' not in tabs and '可追溯实验' not in tabs
    assert '平台扩展' not in tabs
    assert '#0D1117' in config['css'] and '#39D353' in config['css']
    frames=[c['props'].get('value','') for c in config['components'] if c['type']=='html']
    assert any('/studio/?embedded=1' in value and '<iframe' in value for value in frames)
    studio=client.get('/studio/')
    assert studio.status_code==200 and '/studio/assets/' in studio.text
    asset=studio.text.split('src="')[1].split('"')[0]
    assert client.get(asset).status_code==200
    assert client.get('/api/v1/health').json()['status']=='ok'
    run=client.post('/api/v1/runs',json={'input':{'text':'integration'}}).json()
    from platform_app.runtime import process
    process(app.state.store,app.state.store.claim())
    assert client.get('/api/v1/runs/'+run['id']).json()['status']=='succeeded'
print('classic and extensions verified')
'''
    result=subprocess.run([sys.executable,'-c',script],cwd=Path(__file__).resolve().parents[1],
        env={**os.environ,'TRADEAI_DB':str(tmp_path/'db'),'QUANTAGENT_DATA_DIR':str(tmp_path/'classic'),
             'LLM_API_KEY':'','GRADIO_ANALYTICS_ENABLED':'False','PYTHONDONTWRITEBYTECODE':'1'},
        capture_output=True,text=True,timeout=45)
    assert result.returncode==0,result.stderr[-2500:]
    assert 'classic and extensions verified' in result.stdout


def test_original_dashboard_page_load_only_reads_cache(tmp_path,monkeypatch):
    from web.services import market_service
    monkeypatch.setattr(market_service,'CACHE_FILE',tmp_path/'cache.json')
    monkeypatch.setattr(market_service,'_ensure_data_dir',lambda:None)
    def forbid(*args,**kwargs):raise AssertionError('page load must not call a provider')
    monkeypatch.setattr(market_service,'fetch_market_data',forbid)
    monkeypatch.setattr(market_service,'generate_ai_analysis',forbid)
    assert market_service.get_cached_market_analysis(cache_only=True)['cache_missing']
    (tmp_path/'cache.json').write_text(json.dumps({'cached_at':'2020-01-01T00:00:00','market_data':{},'ai_analysis':{'market_summary':'old'}}))
    cached=market_service.get_cached_market_analysis(cache_only=True)
    assert cached['is_stale'] and cached['ai_analysis']['market_summary']=='old'


def test_original_dashboard_explicit_refresh_still_generates_analysis(tmp_path,monkeypatch):
    from web.services import market_service
    calls=[]
    monkeypatch.setattr(market_service,'CACHE_FILE',tmp_path/'cache.json')
    monkeypatch.setattr(market_service,'_ensure_data_dir',lambda:None)
    monkeypatch.setattr(market_service,'fetch_market_data',lambda:calls.append('fetch') or {'indices':[]})
    monkeypatch.setattr(market_service,'generate_ai_analysis',lambda data:calls.append('analyze') or {'market_summary':'test'})
    monkeypatch.setattr(market_service,'_atomic_write',lambda path,value:path.write_text(json.dumps(value)))
    value=market_service.get_cached_market_analysis(force_refresh=True)
    assert calls==['fetch','analyze']
    assert value['ai_analysis']['market_summary']=='test'
    assert json.loads((tmp_path/'cache.json').read_text())['market_data']=={'indices':[]}


def test_original_dashboard_uses_saved_model_configuration(monkeypatch):
    from types import SimpleNamespace
    from web.services import market_service
    seen={}
    monkeypatch.setattr(market_service,'load_settings',lambda:{'llm_base_url':'http://localhost:1234/v1','llm_api_key':'test-key','llm_model':'saved-model'})
    def create(**kwargs):
        seen.update(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"market_summary":"ok"}'))])
    def client(**kwargs):
        seen.update(kwargs)
        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(market_service,'OpenAI',client)
    assert market_service.generate_ai_analysis({})['market_summary']=='ok'
    assert seen['model']=='saved-model'
    assert seen['base_url']=='http://localhost:1234/v1'
    assert seen['api_key']=='test-key'
