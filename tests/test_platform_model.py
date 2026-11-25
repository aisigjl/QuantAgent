from platform_app.tools import test_model as check_model
import httpx


def test_model_compatible_response(monkeypatch):
    monkeypatch.setattr(httpx, 'get', lambda *a, **kw: httpx.Response(200, json={'data': [{'id': 'local'}]}, request=httpx.Request('GET', a[0])))
    assert check_model({'base_url': 'http://localhost/v1'}) == {'success': True, 'models': ['local']}


def test_model_never_returns_provider_secret(monkeypatch):
    def fail(*args, **kwargs):
        raise httpx.ConnectError('SECRET')
    monkeypatch.setattr(httpx, 'get', fail)
    result = check_model({'base_url': 'http://localhost/v1'})
    assert not result['success']
    assert 'SECRET' not in str(result)
