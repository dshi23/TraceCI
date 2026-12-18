import base64
import httpx
from fastapi.testclient import TestClient
import pytest
from backend.app.config import Settings
from backend.app.main import create_app

REPO = 'me/widget'
SHA = 'a' * 40
RUN = dict(id=73, name='Tests', head_branch='main', head_sha=SHA, repository=dict(full_name=REPO),
           conclusion='failure', run_attempt=2, created_at='2026-01-02T12:00:00Z')


def fake_github(req):
    if req.url.host == 'logs.blob.core.windows.net':
        assert 'authorization' not in req.headers
        return httpx.Response(200, text='token=secret-value\nAssertion failed')
    path = req.url.path.removeprefix('/repos/me/widget')
    if path == '/actions/jobs/33/logs':
        return httpx.Response(302, headers={'location':'https://logs.blob.core.windows.net/log'})
    if path.startswith('/git/blobs/'):
        key = path.split('/')[-1]
        raw = 'def add(a, b):\n    return a - b\n' if key[0] == 'b' else (
            'import unittest\nfrom calc import add\nclass Test(unittest.TestCase):\n'
            '    def test_sum(self):\n        self.assertEqual(add(2,3), 5)\n')
        return httpx.Response(200, json={'sha':key, 'content':base64.b64encode(raw.encode()).decode(), 'encoding':'base64'})
    data = {
        '': dict(private=False, full_name=REPO),
        '/actions/runs': {'workflow_runs':[RUN]},
        '/actions/runs/73': RUN,
        '/actions/runs/73/attempts/2/jobs': {'jobs':[dict(id=33, head_sha=SHA, name='Python',
            conclusion='failure', steps=[dict(name='Unit tests',conclusion='failure')])]},
        '/git/commits/'+SHA: dict(sha=SHA,tree=dict(sha='d'*40)),
        '/git/trees/'+'d'*40: {'tree':[
            dict(path='lib/calc.py', sha='b'*40, type='blob',mode='100644'),
            dict(path='tests/test_calc.py', sha='c'*40, type='blob',mode='100644'),
            dict(path='alias.py', sha='e'*40, type='blob',mode='120000')]},
    }
    return httpx.Response(200,json=data[path])


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    app.state.github_transport = httpx.MockTransport(fake_github)
    with TestClient(app) as client:
        yield client


def test_workflow_run_and_redacted_log(client):
    assert client.get('/api/github/runs?repo=me/widget').json()[0]['id'] == 73
    result = client.get('/api/github/runs/73?repo=me/widget').json()
    assert result['files'] == ['lib/calc.py', 'tests/test_calc.py']
    assert 'secret-value' not in result['log'] and 'Assertion failed' in result['log']
    assert result['jobs'][0]['steps'] == ['Unit tests']


@pytest.mark.parametrize('name', ['me/..','../repo','me/repo/extra','https://example.net'])
def test_invalid_repo(client, name):
    assert client.get('/api/github/runs',params={'repo':name}).status_code == 422


def test_log_credential_boundary():
    from backend.app.github import Repository
    repo = Repository(REPO, 'example', httpx.MockTransport(fake_github))
    assert 'Assertion' in repo.log(33)
    repo.client.close()

PICK = dict(repo=REPO, run_id=73, sha=SHA, source='lib/calc.py', tests='tests/test_calc.py')


def test_preview_pins_files_and_requires_consent(client):
    result = client.post('/api/github/preview', json=PICK)
    assert 'return a - b' in result.json()['code']
    for selection, status in [({'sha':'0'*40}, 409), ({'source':'alias.py'},422),
                              ({'source':'../unsafe.py'},422), ({'source':'tests/test_calc.py'},422)]:
        assert client.post('/api/github/preview',json={**PICK, **selection}).status_code == status
    assert client.post('/api/github/repair', json=PICK).status_code == 422
    assert client.post('/api/github/repair', json=dict(PICK, consent=True)).status_code == 403


def test_approved_repair_roundtrip(tmp_path, monkeypatch):
    from backend.app import main, agent
    from backend.tests.test_api import wait_for
    import os
    real_docker = os.environ.get('TRACE_TEST_DOCKER') == '1'
    if not real_docker:
        monkeypatch.setattr(main, 'docker_available', lambda _: (True, 'ready'))
        monkeypatch.setattr(agent, 'docker_available', lambda _: (True, 'ready'))

        def fake_test(directory, **kwargs):
            assert kwargs['docker_image'] == 'python:3.12-slim'
            if 'a - b' in (directory/'calc.py').read_text():
                return 1, 'Ran 1 test in 0.001s\nFAILED (failures=1)\n'
            return 0, 'Ran 1 test in 0.001s\n\nOK\n'
        monkeypatch.setattr(agent, 'run_tests', fake_test)

    def scripted_model(self, scenario, directory, identifier, before, check, test):
        assert 'FAILED' in before
        self.model_tool('replace_text', {'old':'a - b', 'new':'a + b'}, scenario, directory, test)
        return 'Use addition', 1

    monkeypatch.setattr(agent.Worker, 'model_investigation', scripted_model)
    settings = Settings(data_dir=tmp_path, model='fake', api_key='fake', step_delay=0, repair_repos=(REPO,))
    app = create_app(settings)
    app.state.github_transport = httpx.MockTransport(fake_github)
    with TestClient(app) as client:
        result = client.post('/api/github/repair', json=dict(PICK, consent=True))
        assert result.status_code == 201, result.text
        item = wait_for(client, result.json()['id'], {'failed', 'succeeded'},timeout=30)
        assert item['status'] == 'succeeded',item['diagnosis']
        assert '--- a/lib/calc.py' in item['patch']
        assert 'FAILED' in item['tests_before'] and 'OK' in item['tests_after']
        assert client.post('/api/investigations/'+item['id']+'/retry').status_code == 409


def test_inspection_preserves_failed_steps_if_logs_or_tree_are_unavailable():
    from backend.app.github import Repository

    def unavailable(request):
        if request.url.path.endswith('/logs'):
            return httpx.Response(403)
        if '/git/trees/' in request.url.path:
            return httpx.Response(404)
        return fake_github(request)

    github = Repository(REPO, transport=httpx.MockTransport(unavailable))
    result = github.inspect(73)
    github.client.close()
    assert result['jobs'][0]['steps'] == ['Unit tests']
    assert result['files'] == [] and not result['log']
    assert 'anonymous' in result['warning'] and 'Commit tree unavailable' in result['warning']
