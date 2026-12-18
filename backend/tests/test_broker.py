import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
import redis
from fastapi.testclient import TestClient

from backend.app.broker import Consumer, Dispatcher
from backend.app.config import Settings
from backend.app.db import Store
from backend.app.main import create_app
from backend.tests.test_api import wait_for


@pytest.fixture
def settings(tmp_path, postgres_url):
    url = os.getenv('TRACE_TEST_REDIS_URL')
    if not url:
        pytest.skip('Set TRACE_TEST_REDIS_URL for real queue tests.')
    name = 'test_' + uuid.uuid4().hex
    try:
        yield Settings(data_dir=tmp_path, database_url=postgres_url,
                       redis_url=url, queue_name=name, step_delay=0)
    finally:
        with redis.Redis.from_url(url) as client:
            client.delete(name + ':ready', name + ':workers')


def test_redis_requires_postgres(tmp_path):
    with pytest.raises(ValueError, match='TRACE_DATABASE_URL'):
        Settings(data_dir=tmp_path, redis_url='redis://localhost')


def test_redis_workers_consume_real_evaluation(settings):
    app = create_app(settings)
    with TestClient(app) as client:
        health = client.get('/api/health').json()
        assert health['queue'] == 'redis' and not health['worker_alive']
        batch = client.post('/api/evaluations', json={'mode': 'demo'}).json()
        workers = [Consumer(Store(settings.data_dir / 'unused', settings.database_url), settings)
                   for _ in range(2)]
        threads = [threading.Thread(target=w.run) for w in workers]
        for thread in threads:
            thread.start()
        try:
            for trial in batch['results']:
                item = wait_for(client, trial['investigation_id'])
                assert item['status'] == 'succeeded', item['diagnosis']
                assert sum(e['title'] == 'Prepared immutable fixture' for e in item['events']) == 1
            assert client.get('/api/health').json()['worker_alive']
            assert client.get('/api/evaluations').json()[0]['verified'] == 3
        finally:
            for worker in workers:
                worker.worker.stop.set()
            for thread in threads:
                thread.join(timeout=5)
        assert not client.get('/api/health').json()['worker_alive']


def test_redis_loss_recovery_duplicate_delivery_and_cancellation(settings, monkeypatch):
    store = Store(settings.data_dir / 'unused', settings.database_url)
    dispatcher, consumer = Dispatcher(store, settings), Consumer(store, settings)
    broker = dispatcher.broker
    first, second = [store.create('discount', 'demo', 'org/repo', 'sha', 'main', 'job')['id']
                     for _ in range(2)]
    with monkeypatch.context() as patch:
        def offline(*args, **kwargs):
            raise redis.ConnectionError('offline')
        patch.setattr(broker.client, 'zadd', offline)
        with pytest.raises(redis.ConnectionError):
            dispatcher.reconcile()
    assert store.get(first)['status'] == 'queued'
    dispatcher.reconcile()
    dispatcher.reconcile()
    assert broker.client.zrange(broker.ready, 0, -1) == [first, second]
    assert broker.take() == first  # Simulate death between pop and claim.
    dispatcher.reconcile()
    assert broker.take() == first
    with store.owned_job(first) as item:
        assert item['id'] == first
        with ThreadPoolExecutor(1) as pool:
            pool.submit(dispatcher.reconcile).result()
            def duplicate():
                with store.owned_job(first) as other:
                    assert other is None
            pool.submit(duplicate).result()
        assert store.get(first)['status'] == 'running'
    # Simulate a dead worker releasing its session without finishing.
    dispatcher.reconcile()
    assert store.cancel(second)
    consumer.consume()
    consumer.consume()
    assert store.get(second)['status'] == 'cancelled'
    assert store.get(first)['status'] == 'succeeded'
    assert sum(e['title'] == 'Recovered after restart' for e in store.get(first)['events']) == 1
    broker.publish({first: time.time()})
    consumer.consume()
    assert sum(e['title'] == 'Verified patch ready for review' for e in store.get(first)['events']) == 1
    broker.client.close()
    consumer.broker.client.close()
