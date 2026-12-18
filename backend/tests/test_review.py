from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import create_app
from backend.tests.test_api import wait_for


def test_decision_is_immutable_and_preserves_verification(tmp_path):
    settings = Settings(data_dir=tmp_path, step_delay=0)
    with TestClient(create_app(settings)) as client:
        job = client.post('/api/investigations', json={}).json()
        item = wait_for(client, job['id'])
        path = '/api/investigations/' + item['id']
        assert item['review_status'] == 'pending'
        body = {'decision': 'rejected', 'sha256': item['patch_sha256']}
        assert client.post(path + '/review', json={**body, 'comment': '  '}).status_code == 422
        body['comment'] = 'Please cover negative order totals.'
        for invalid in [{'reviewer': 'someone'}, {'comment': 'x' * 1001}, {'decision': 'merged'}]:
            assert client.post(path + '/review', json={**body, **invalid}).status_code == 422
        assert client.post(path + '/review', json={**body, 'sha256': '0'*64}).status_code == 409
        for _ in range(2):
            result = client.post(path + '/review', json=body).json()
            assert result['review_status'] == 'rejected' and result['status'] == 'succeeded'
            assert len(result['events']) == len(item['events']) + 1
        assert client.post(path + '/review', json={**body, 'decision': 'approved'}).status_code == 409
    with TestClient(create_app(settings)) as client:
        assert client.get(path + '/patch').status_code == 409
        assert client.get('/api/investigations').json()[0]['review_status'] == 'rejected'
        assert client.get(path).json()['review']['comment'] == body['comment']
        retry = client.post(path + '/retry').json()
        assert wait_for(client, retry['id'])['review_status'] == 'pending'


@pytest.mark.parametrize('postgres', [False, True])
def test_only_one_concurrent_review_commits(postgres, request, tmp_path):
    url = request.getfixturevalue('postgres_url') if postgres else ''
    settings = Settings(data_dir=tmp_path, database_url=url, step_delay=0)
    with TestClient(create_app(settings)) as client:
        job = client.post('/api/investigations', json={}).json()
        item = wait_for(client, job['id'])
        path = '/api/investigations/' + item['id']

        def decide(decision):
            return client.post(path + '/review', json={
                'decision': decision, 'comment': 'checked', 'sha256': item['patch_sha256']}).status_code

        with ThreadPoolExecutor(2) as pool:
            assert sorted(pool.map(decide, ['approved', 'rejected'])) == [200, 409]
        result = client.get(path).json()
        assert result['review']['reviewer'] == 'Local owner'
        assert result['review']['sha256'] == item['patch_sha256']
        assert len(result['events']) == len(item['events']) + 1
        assert client.get(path + '/patch').status_code == (200 if result['review_status'] == 'approved' else 409)


def test_no_approval_for_unverified_or_changed_diffs(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, step_delay=0))
    with TestClient(app) as client:
        job = client.post('/api/investigations', json={}).json()
        item = wait_for(client, job['id'])
        path = '/api/investigations/' + item['id']
        body = {'decision': 'approved', 'sha256': item['patch_sha256']}
        assert client.post('/api/investigations/missing/review', json=body).status_code == 404
        assert client.post(path + '/review', json=body).status_code == 200
        store = app.state.store
        store.update(item['id'], patch='changed')
        assert client.get(path + '/patch').status_code == 409
        for status in ['failed', 'running', 'cancelled']:
            store.update(item['id'], status=status, patch=item['patch'])
            assert client.post(path + '/review', json=body).status_code == 409
            assert client.get(path + '/patch').status_code == 409
