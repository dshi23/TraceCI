import json
import os
from types import SimpleNamespace
import httpx
import pytest

from backend.app import agent
from backend.app.config import Settings
from backend.app.db import Store
from backend.app.evaluation import score
from backend.app.providers import openai_turn
from backend.app.scenarios import SCENARIOS


def test_key_selection(monkeypatch):
    for name in ('TRACE_PROVIDER', 'OPENAI_MODEL', 'ANTHROPIC_API_KEY'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('OPENAI_API_KEY', 'test-value')
    settings = Settings.from_env()
    assert settings.provider == 'openai' and settings.api_key == 'test-value'
    assert settings.model == 'gpt-5.4-mini'
    monkeypatch.setenv('ANTHROPIC_API_KEY','other')
    with pytest.raises(ValueError):
        Settings.from_env()
    monkeypatch.setenv('TRACE_PROVIDER','anthropic')
    assert Settings.from_env().api_key == 'other'


def test_openai_tool_loop_with_holdout(tmp_path, monkeypatch):
    case = SCENARIOS['shipping']
    store = Store(tmp_path/'evaluation.db')
    settings = Settings(data_dir=tmp_path, provider='openai', model='example', api_key='test-value', step_delay=0)
    batch = store.start_batch([case], 'model', settings.model)
    seen = []
    if os.getenv('TRACE_TEST_DOCKER') != '1':
        monkeypatch.setattr(agent, 'docker_available', lambda _: (True, 'ready'))

        def runner(directory, **kwargs):
            assert kwargs['docker_image']
            if case.new not in (directory/case.filename).read_text():
                return 1, 'FAILED (failures=1)'
            return 0, 'test_holdout.Holdout\nRan 6 tests\nOK\n'
        monkeypatch.setattr(agent, 'run_tests', runner)

    def respond(req):
        assert str(req.url) == 'https://api.openai.com/v1/responses'
        assert req.headers['authorization'] == 'Bearer test-value'
        body = json.loads(req.content)
        assert body['store'] is False
        assert all(t['strict'] and t['type']=='function' for t in body['tools'])
        assert 'test_holdout' not in str(body)
        seen.append(body)
        if len(seen) == 1:
            output = [{'type':'function_call', 'call_id':'a1', 'name':'read_file',
                       'arguments':json.dumps({'path':case.filename})}]
        elif len(seen) == 2:
            result = body['input'][-1]
            assert result['type'] == 'function_call_output' and result['call_id'] == 'a1'
            assert case.old in result['output']
            output = [{'type':'function_call', 'call_id':'a2', 'name':'replace_text',
                       'arguments':json.dumps({'old':case.old,'new':case.new})},
                      {'type':'function_call', 'call_id':'a3', 'name':'run_tests','arguments':'{}'}]
        else:
            assert [i['call_id'] for i in body['input'][-2:]] == ['a2','a3']
            assert 'Exit code: 0' in body['input'][-1]['output']
            output = [{'type':'message','content':[{'type':'output_text','text':'Include the exact threshold.'}]}]
        return httpx.Response(200,json={'status':'completed','output':output,
                                       'usage':{'input_tokens':150,'output_tokens':20}})

    client = httpx.Client
    monkeypatch.setattr(agent.httpx, 'Client', lambda **kw: client(transport=httpx.MockTransport(respond), **kw))
    agent.Worker(store, settings).investigate(store.claim())
    report = score(store.trials(batch))
    assert len(seen) == 3 and report['verified'] == 1
    assert report['input_tokens'] == 450 and report['output_tokens'] == 60


@pytest.mark.parametrize('reply', [
    {'status':'incomplete','output':[]},
    {'status':'completed','output':[{'type':'function_call','arguments':'-'}]},
])
def test_bad_response_rejected(reply,tmp_path):
    client = SimpleNamespace(post=lambda *a,**kw: httpx.Response(200,json=reply))
    with pytest.raises(ValueError):
        openai_turn(client,Settings(data_dir=tmp_path),[],agent.TOOLS)
