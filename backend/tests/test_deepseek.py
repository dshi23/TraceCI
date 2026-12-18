import json
import os

import httpx
import pytest

from backend.app import agent
from backend.app.config import Settings
from backend.app.db import Store
from backend.app.evaluation import score
from backend.app.providers import deepseek_turn
from backend.app.scenarios import SCENARIOS


def test_deepseek_never_falls_back_to_another_providers_key(monkeypatch):
    monkeypatch.setenv('TRACE_PROVIDER','deepseek')
    monkeypatch.setenv('OPENAI_API_KEY','other-key')
    monkeypatch.delenv('DEEPSEEK_API_KEY', raising=False)
    monkeypatch.delenv('DEEPSEEK_MODEL', raising=False)
    config = Settings.from_env()
    assert config.model == 'deepseek-flash' and not config.api_key
    monkeypatch.setenv('DEEPSEEK_API_KEY','fake-key')
    assert Settings.from_env().api_key == 'fake-key'


def test_deepseek_repair_and_holdout(tmp_path, monkeypatch):
    scenario = SCENARIOS['pagination']
    config = Settings(data_dir=tmp_path, provider='deepseek', api_key='example', model='deepseek-flash', step_delay=0)
    store = Store(tmp_path/'demo.db')
    batch = store.start_batch([scenario], 'model', config.model)
    if os.getenv('TRACE_TEST_DOCKER') != '1':
        monkeypatch.setattr(agent,'docker_available',lambda _: (True,'ready'))

        def fake_runner(directory, **kwargs):
            assert kwargs['docker_image']
            if scenario.new not in (directory/scenario.filename).read_text():
                return 1, 'FAILED (failures=1)'
            return 0, 'test_holdout.Holdout\nRan 7 tests in 0.001s\nOK\n'
        monkeypatch.setattr(agent,'run_tests',fake_runner)

    def call(identifier, name, args):
        return {'type':'function', 'id':identifier,
                'function':{'name':name, 'arguments':json.dumps(args)}}

    def respond(request):
        assert str(request.url) == 'https://api.deepseek.com/chat/completions'
        assert request.headers['authorization'] == 'Bearer example'
        body = json.loads(request.content)
        assert body['thinking']['type'] == 'disabled'
        assert body['tools'][0]['function']['name'] == 'read_file'
        history = body['messages']
        assert history[0]['role'] == 'system'
        assert 'test_holdout' not in str(history)
        if len(history) == 2:
            msg = {'tool_calls':[call('read','read_file',{'path':scenario.filename})]}
        elif len(history) == 4:
            assert history[-1] == {'role':'tool','tool_call_id':'read','content':scenario.source}
            msg = {'tool_calls':[call('edit','replace_text',{'old':scenario.old,'new':scenario.new}),
                                 call('verify','run_tests',{})]}
        else:
            assert history[-1]['tool_call_id'] == 'verify' and 'Exit code: 0' in history[-1]['content']
            msg = {'content':'Corrected the exclusive slice boundary.'}
        return httpx.Response(200, json={'choices':[{'message':msg,
            'finish_reason':'tool_calls' if 'tool_calls' in msg else 'stop'}],
            'usage':{'prompt_tokens':70,'completion_tokens':15}})

    client = httpx.Client
    monkeypatch.setattr(agent.httpx,'Client',lambda **kw: client(transport=httpx.MockTransport(respond), **kw))
    agent.Worker(store,config).investigate(store.claim())
    report = score(store.trials(batch))
    assert report['verified'] == 1
    assert report['input_tokens'] == 210 and report['output_tokens'] == 45


def test_deepseek_truncated_tool_never_runs(tmp_path):
    def incomplete(request):
        return httpx.Response(200, json={'choices':[{'finish_reason':'length','message':{}}]})
    with httpx.Client(transport=httpx.MockTransport(incomplete)) as client:
        with pytest.raises(ValueError,match='Incomplete'):
            deepseek_turn(client, Settings(data_dir=tmp_path), [], agent.TOOLS)
