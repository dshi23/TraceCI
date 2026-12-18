from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.db import QueueFull, Store
from backend.app.main import create_app
from backend.app.scenarios import SCENARIOS
from backend.tests.test_api import wait_for


def test_postgres_persists_investigations_and_evaluations(postgres_url, tmp_path):
    settings = Settings(data_dir=tmp_path, database_url=postgres_url, step_delay=0)
    with TestClient(create_app(settings)) as client:
        health = client.get('/api/health').json()
        assert health['database'] == 'postgresql'
        assert postgres_url not in str(health)
        batch = client.post('/api/evaluations', json={'mode': 'demo'}).json()
        for trial in batch['results']:
            item = wait_for(client, trial['investigation_id'])
            assert item['status'] == 'succeeded', item['diagnosis']
            assert item['events'] and item['patch']
    with TestClient(create_app(settings)) as client:
        latest = client.get('/api/evaluations').json()[0]
        assert latest['id'] == batch['id'] and latest['verified'] == 3
    assert not (tmp_path / 'traceci.db').exists()


def test_postgres_deduplication_claims_and_capacity(postgres_url, tmp_path):
    store = Store(tmp_path / 'unused', postgres_url)
    data = dict(repository='owner/repo', commit_sha='abc', branch='main', title='CI')
    with ThreadPoolExecutor(6) as pool:
        deliveries = list(pool.map(lambda _: store.record_webhook('same', data), range(6)))
        assert sum(not duplicate for _, duplicate in deliveries) == 1
        job = store.create('discount', 'demo', 'a/b', '123', 'main', 'demo', snapshot={'text': '?'})
        assert store.snapshot(job['id']) == {'text': '?'}
        claims = list(pool.map(lambda _: store.claim(), range(6)))
        assert sum(bool(claim) for claim in claims) == 1
        assert store.cancel(job['id']) and store.cancelled(job['id'])

        def enqueue(_):
            try:
                return store.start_batch(SCENARIOS.values(), 'demo', 'offline')
            except QueueFull:
                return None

        batches = [b for b in pool.map(enqueue, range(12)) if b]
        assert len(batches) == 10
        assert all(len(store.trials(batch)) == 3 for batch in batches)


def test_invalid_database_configuration_does_not_fall_back(tmp_path):
    with pytest.raises(ValueError, match='TRACE_DATABASE_URL'):
        Settings(data_dir=tmp_path, database_url='sqlite://unexpected')
