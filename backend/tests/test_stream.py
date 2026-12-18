import json

from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import create_app


def frames(response):
    assert response.headers['content-type'].startswith('text/event-stream')
    assert response.headers['x-accel-buffering'] == 'no'
    assert response.headers['cache-control'] == 'no-store'
    return [dict(line.split(': ', 1) for line in chunk.splitlines())
            for chunk in response.text.split('\n\n') if 'event: ' in chunk]


def test_live_events_and_terminal_replay(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path, step_delay=.08))) as client:
        job = client.post('/api/investigations', json={}).json()
        path = '/api/investigations/' + job['id']
        updates = frames(client.get(path + '/events'))
        assert updates[0]['event'] == 'trace'
        assert updates[-1]['event'] == 'done'
        history = client.get(path).json()
        trace = [e for frame in updates for e in json.loads(frame['data'])['events']]
        assert trace == history['events']
        assert trace[-1]['title'] == 'Verified patch ready for review'
        cursor = trace[-2]['id']
        resumed = frames(client.get(path + '/events?after=0', headers={'Last-Event-ID': str(cursor)}))
        assert len(resumed) == 1
        assert json.loads(resumed[0]['data'])['events'] == trace[-1:]
        end = frames(client.get(path + '/events?after=' + updates[-1]['id']))
        assert json.loads(end[0]['data'])['events'] == []
        assert json.loads(end[0]['data'])['patch'] == history['patch']


def test_stream_checks_cursor_auth_and_cancelled_state(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        path = '/api/investigations/unknown/events'
        assert client.get(path).status_code == 404
        assert client.get(path + '?after=-1').status_code == 422
        for value in ['xyz', '9' * 80, str(2**63)]:
            assert client.get(path, headers={'Last-Event-ID': value}).status_code == 400
        job = client.post('/api/investigations', json={}).json()
        url = '/api/investigations/' + job['id']
        client.post(url + '/cancel')
        last = frames(client.get(url + '/events'))[-1]
        assert last['event'] == 'done'
        assert json.loads(last['data'])['events'][-1]['title'] == 'Investigation cancelled'
    protected = Settings(data_dir=tmp_path, client_id='id', client_secret='test', owner_id='1')
    with TestClient(create_app(protected), base_url=protected.origin) as client:
        assert client.get(url + '/events').status_code == 401


def test_worker_cannot_publish_after_cancel(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    store = app.state.store
    job = store.create('discount', 'demo', 'example/repo', 'sha', 'main', 'example')
    identifier = job['id']
    assert store.claim()['id'] == identifier
    assert store.cancel(identifier)
    # A worker passed its pre-step check just before cancellation.
    store.update(identifier, phase='checkout')
    store.event(identifier, 'info', 'Prepared immutable fixture')
    assert not store.finish(identifier, 'succeeded', 'complete', 'done', .1, ('success', 'done'))
    item = store.get(identifier)
    assert item['phase'] == item['status'] == 'cancelled'
    assert [event['title'] for event in item['events']] == ['Investigation cancelled']
