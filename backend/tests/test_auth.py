import base64
import hashlib
from urllib.parse import urlsplit, parse_qs, urlencode

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.config import Settings


def test_half_configured_login_fails_closed(tmp_path):
    with pytest.raises(ValueError):
        create_app(Settings(data_dir=tmp_path, client_secret='incomplete'))


@pytest.mark.parametrize('owner', ['42', '7'])
def test_login_and_owner_boundary(owner, tmp_path, monkeypatch):
    origin = 'http://127.0.0.1:8000'
    settings = Settings(data_dir=tmp_path, client_id='public-id', client_secret='private',
                        owner_id=owner, origin=origin)
    with TestClient(create_app(settings), base_url=origin, follow_redirects=False) as client:
        assert client.get('/api/investigations').status_code == 401
        assert client.get('/api/auth/session').json()['login'] is None
        assert client.get('/api/auth/callback?code=x&state=no').headers['location'] == '/?auth=expired'
        result = client.get('/api/auth/login')
        query = parse_qs(urlsplit(result.headers['location']).query)
        assert query['redirect_uri'] == [origin + '/api/auth/callback']
        assert 'private' not in result.text and query['code_challenge_method'] == ['S256']

        def provider(req):
            if req.url.host == 'github.com':
                fields = parse_qs(req.content.decode())
                verifier = fields['code_verifier'][0]
                expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
                assert expected.decode().rstrip('=') == query['code_challenge'][0]
                return httpx.Response(200, json={'access_token': 'test-oauth-token'})
            assert req.headers['Authorization'] == 'Bearer test-oauth-token'
            return httpx.Response(200, json={'id': 42, 'login': 'example'})

        from backend.app import auth
        real_client = httpx.Client
        monkeypatch.setattr(auth.httpx, 'Client', lambda **kw: real_client(transport=httpx.MockTransport(provider), **kw))
        url = '/api/auth/callback?' + urlencode({'state':query['state'][0], 'code':'one-use-code'})
        res = client.get(url)
        if owner != '42':
            assert res.headers['location'] == '/?auth=denied'
            assert client.get('/api/investigations').status_code == 401
            return
        assert res.headers['location'] == '/'
        assert 'httponly' in res.headers['set-cookie'].lower()
        assert 'test-oauth-token' not in res.headers['set-cookie']
        assert client.get(url).headers['location'] == '/?auth=expired'
        assert client.get('/api/auth/session').json() == dict(enabled=True, login='example')
        assert client.get('/api/investigations').status_code == 200
        store = client.app.state.store
        run = store.create('discount', 'demo', 'owner/test', 'sha', 'main', 'Reviewed',
                           status='succeeded')
        store.update(run['id'], patch='example patch')
        path = '/api/investigations/' + run['id']
        sha = client.get(path).json()['patch_sha256']
        body = {'decision': 'approved', 'sha256': sha}
        assert client.post(path + '/review', json=body).status_code == 403
        reviewed = client.post(path + '/review', json=body, headers={'Origin': origin})
        assert reviewed.json()['review']['reviewer'] == 'example'
        assert 'test-oauth-token' not in reviewed.text
        assert client.post('/api/auth/logout', headers={'Origin':'https://other.example'}).status_code == 403
        assert client.post('/api/auth/logout', headers={'Origin':origin}).status_code == 200
        assert client.get('/api/investigations').status_code == 401
