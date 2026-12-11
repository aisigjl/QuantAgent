import base64
import io
import json
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import pytest
from fastapi.testclient import TestClient
from platform_app.api import create_app
from platform_app.runtime import process
from platform_app.capabilities import import_skill


@pytest.fixture
def service():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_GET(self):
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({'data': [{'ticker': '600000', 'query': self.path}], 'token': 'hidden'}).encode())
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            method = payload['method']
            if method == 'notifications/initialized':
                self.send_response(202)
                self.end_headers()
                return
            if method == 'initialize':
                result = {'protocolVersion': '2025-03-26', 'capabilities': {'tools': {}}}
            elif method == 'tools/list':
                result = {'tools': [{'name': 'search', 'inputSchema': {'type': 'object'}}]}
            else:
                assert self.headers.get('Mcp-Session-Id') == 'session'
                result = {'content': [{'type': 'text', 'text': '真实模拟服务调用结果'}]}
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Mcp-Session-Id', 'session')
            self.end_headers()
            self.wfile.write(json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode())
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f'http://127.0.0.1:{server.server_port}'
    server.shutdown()
    server.server_close()
    thread.join()


def test_http_full_import_test_enable_and_frozen_connection(tmp_path, service):
    app = create_app(tmp_path/'db')
    c = TestClient(app)
    conn = c.post('/api/v1/connections', json={'kind': 'http', 'name': '模拟选股', 'base_url': service}).json()
    doc = {'openapi': '3.0.3', 'paths': {'/search': {'get': {'operationId': 'guoxin.search', 'parameters': [{'in': 'query', 'name': 'q', 'required': True, 'schema': {'type': 'string'}}]}}}}
    t = c.post('/api/v1/tools/openapi', json={'connection_id': conn['id'], 'content': json.dumps(doc)}).json()[0]
    assert not t['enabled']
    assert c.post('/api/v1/tools/'+t['id']+'/enable', json={}).status_code == 422
    c.post('/api/v1/tools/'+t['id']+'/confirm', json={})
    test = c.post('/api/v1/tools/'+t['id']+'/test', json={'q': '银行'}).json()
    assert test['result']['success']
    assert test['result']['data']['token'] == '[REDACTED]'
    assert c.post('/api/v1/tools/'+t['id']+'/enable', json={}).json()['enabled']
    run = c.post('/api/v1/runs', json={'tool_id': t['id'], 'input': {'q': 'ETF'}}).json()
    c.post('/api/v1/connections', json={**conn, 'base_url': 'http://127.0.0.1:1'})
    process(app.state.store, app.state.store.claim())
    assert app.state.store.run(run['id'])['status'] == 'succeeded'
    assert c.post('/api/v1/runs', json={'tool_id': t['id']}).status_code == 422
    assert c.post('/api/v1/tools/openapi', json={'connection_id': conn['id'], 'content': json.dumps(doc)}).status_code == 422


def test_mcp_is_protocol_not_path(tmp_path, service):
    c = TestClient(create_app(tmp_path/'db'))
    conn = c.post('/api/v1/connections', json={'kind': 'mcp', 'name': 'MCP', 'base_url': service}).json()
    t = c.post('/api/v1/connections/'+conn['id']+'/discover', json={}).json()[0]
    assert not t['enabled']
    c.post('/api/v1/tools/'+t['id']+'/confirm', json={})
    result = c.post('/api/v1/tools/'+t['id']+'/test', json={}).json()
    assert result['result']['success']
    assert result['result']['data']['content'][0]['text'] == '真实模拟服务调用结果'


def test_skill_permissions_and_zip_escape(tmp_path):
    app = create_app(tmp_path/'db')
    c = TestClient(app)
    s = c.post('/api/v1/skills/import', json={'name':'选股','content':'---\nname: guoxin\ntools: [missing]\n---\n资料中的脚本不应执行'}).json()
    assert s['status'] == 'draft'
    assert s['missing_tools'] == ['missing']
    assert c.post('/api/v1/skills/'+s['id']+'/enable',json={}).status_code == 422
    c.post('/api/v1/skills/'+s['id']+'/confirm',json={'required_tools':['builtin.echo']})
    assert c.post('/api/v1/skills/'+s['id']+'/test',json={}).status_code == 200
    assert c.post('/api/v1/skills/'+s['id']+'/enable',json={}).json()['status'] == 'enabled'
    raw=io.BytesIO()
    with zipfile.ZipFile(raw,'w') as archive:
        archive.writestr('../SKILL.md','unsafe')
    with pytest.raises(ValueError, match='路径'):
        import_skill(app.state.store,'bad',base64.b64encode(raw.getvalue()).decode(),'base64zip')


def test_mcp_stream_returns_matching_multiline_event_without_waiting_for_close():
    from platform_app.capabilities import MCPClient
    release=threading.Event()
    class Handler(BaseHTTPRequestHandler):
        protocol_version='HTTP/1.1'
        def log_message(self,*args):pass
        def do_POST(self):
            payload=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            method=payload['method']
            if method=='notifications/initialized':
                self.send_response(204);self.end_headers();return
            if method=='initialize':
                data=json.dumps({'jsonrpc':'2.0','id':payload['id'],'result':{'protocolVersion':'2025-03-26','capabilities':{'tools':{}}}}).encode()
                self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data);return
            result={'tools':[{'name':'streamed','inputSchema':{'type':'object'}}]} if method=='tools/list' else {'content':[{'type':'text','text':'流式结果'}]}
            event=json.dumps({'jsonrpc':'2.0','id':payload['id'],'result':result},ensure_ascii=False,indent=2)
            data=(': heartbeat\n\n'+'\n'.join('data: '+line for line in event.splitlines())+'\n\n').encode()
            self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Transfer-Encoding','chunked');self.end_headers()
            self.wfile.write(f'{len(data):x}\r\n'.encode()+data+b'\r\n');self.wfile.flush()
            release.wait(3) # Caller must finish without this connection closing.
            try:self.wfile.write(b'0\r\n\r\n')
            except (BrokenPipeError,ConnectionResetError):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        with MCPClient({'base_url':f'http://127.0.0.1:{server.server_port}','timeout':1}) as client:
            assert client.discover()[0]['name']=='streamed'
            assert client.rpc('tools/call',{'name':'streamed','arguments':{}})['content'][0]['text']=='流式结果'
    finally:
        release.set();server.shutdown();server.server_close();thread.join()
