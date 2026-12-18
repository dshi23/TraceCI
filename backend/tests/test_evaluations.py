import time
from dataclasses import replace
import pytest
from fastapi.testclient import TestClient
from backend.app import agent
from backend.app.config import Settings
from backend.app.db import Store, QueueFull
from backend.app.evaluation import score
from backend.app.main import create_app
from backend.app.scenarios import SCENARIOS
from backend.tests.test_model import scripted_provider


def test_evaluation_uses_the_actual_held_out_suite(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path, step_delay=0))) as client:
        assert client.post('/api/evaluations', json={'mode':'model'}).status_code == 409
        result = client.post('/api/evaluations', json={'mode':'demo'}).json()
        assert not result['complete'] and result['verified_rate'] is None
        deadline = time.monotonic() + 20
        while not result['complete'] and time.monotonic() < deadline:
            time.sleep(.1)
            result = client.get('/api/evaluations/' + result['id']).json()
        assert result['verified'] == result['total'] == 3, result
        assert result['model'] == 'deterministic' and result['input_tokens'] is None
        assert result['verified_rate'] == 1 and result['p95_seconds'] > 0
        assert result == client.get('/api/evaluations').json()[0]
        for trial in result['results']:
            detail = client.get('/api/investigations/' + trial['investigation_id']).json()
            assert 'test_holdout.Holdout' in detail['tests_after']
            assert 'test_holdout' not in detail['tests_before']


def test_batch_admission_all_or_nothing(tmp_path):
    store = Store(tmp_path/'batch.db')
    for _ in range(28):
        store.create('shipping','demo','example/shop','sha','dev','Example')
    with pytest.raises(QueueFull):
        store.start_batch(SCENARIOS.values(), 'demo', 'baseline')
    assert len(store.list()) == 28
    assert not store.batches()


def test_holdout_detects_overfit_offline_patch(tmp_path, monkeypatch):
    case = replace(SCENARIOS['discount'], new='total = calculate_total(items, 10 if customer.get("discount_percent") else 0)')
    monkeypatch.setitem(SCENARIOS, case.id, case)
    store = Store(tmp_path/'overfit.db')
    batch = store.start_batch([case], 'demo', 'baseline')
    agent.Worker(store,Settings(data_dir=tmp_path, step_delay=0)).investigate(store.claim())
    result = score(store.trials(batch))
    assert result['visible_only'] == 1 and result['verified'] == 0


def test_model_evaluation_uses_reported_usage_and_no_hidden_input(tmp_path, monkeypatch):
    import os
    case = SCENARIOS['shipping']
    store = Store(tmp_path/'model.db')
    batch = store.start_batch([case], 'model', 'test-model')
    settings = Settings(data_dir=tmp_path, step_delay=0, api_key='scripted', model='test-model')
    if os.getenv('TRACE_TEST_DOCKER') != '1':
        monkeypatch.setattr(agent, 'docker_available', lambda _: (True, 'ready'))

        def fake_runner(directory, **kwargs):
            assert kwargs['docker_image']
            if case.new not in (directory/case.filename).read_text():
                return 1, 'FAILED (failures=1)'
            return 0, 'test_holdout.Holdout\nRan 6 tests\nOK\n'
        monkeypatch.setattr(agent, 'run_tests', fake_runner)

    usage = {'input_tokens': 101, 'output_tokens': 21}
    requests = scripted_provider(monkeypatch, [
        (200, {'usage':usage, 'content':[
            {'type':'tool_use','id':'a','name':'replace_text','input':{'old':case.old,'new':case.new}}]}),
        (200, {'usage':usage, 'content':[{'type':'text','text':'Fix threshold.'}]}),
    ])
    agent.Worker(store, settings).investigate(store.claim())
    result = score(store.trials(batch))
    assert result['verified'] == 1
    assert result['input_tokens'] == 202 and result['output_tokens'] == 42
    assert 'test_holdout' not in str(requests)
