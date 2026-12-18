import hashlib
import hmac
import json
import time
from dataclasses import replace
import pytest
from fastapi.testclient import TestClient
from backend.app.config import Settings
from backend.app.db import Store
from backend.app.main import create_app
from backend.app.scenarios import SCENARIOS

@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path,step_delay=0,test_timeout=10,webhook_secret='test-secret')

@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as value:
        yield value


def wait_for(client, identifier, statuses={'succeeded','failed','cancelled'},timeout=10):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        result=client.get('/api/investigations/'+identifier)
        assert result.status_code==200
        item=result.json()
        if item['status'] in statuses:
            return item
        time.sleep(0.02)
    pytest.fail('Investigation failed to reach expected state: '+str(item))

@pytest.mark.parametrize('scenario',['discount','shipping','pagination'])
def test_real_demo_reproduces_failure_and_verifies_patch(client,scenario):
    response=client.post('/api/investigations',json={'scenario':scenario,'mode':'demo'})
    assert response.status_code==201
    item=wait_for(client,response.json()['id'])
    assert item['status']=='succeeded',item['diagnosis']
    assert 'FAILED (' in item['tests_before']
    assert '\nOK\n' in item['tests_after']
    assert item['patch'].startswith('--- a/'+SCENARIOS[scenario].filename)
    assert item['metrics']['tool_calls']>=5
    assert any('offline' in event['detail'].lower() for event in item['events'])
    assert client.get(f"/api/investigations/{item['id']}/patch").status_code == 409
    approval = client.post(f"/api/investigations/{item['id']}/review", json={
        'decision': 'approved', 'sha256': hashlib.sha256(item['patch'].encode()).hexdigest()})
    assert approval.json()['review_status'] == 'approved'
    patch=client.get(f"/api/investigations/{item['id']}/patch")
    assert patch.status_code==200
    assert patch.text==item['patch']
    assert 'attachment' in patch.headers['content-disposition']


def test_retry_preserves_completed_history(client):
    original=client.post('/api/investigations',json={}).json()
    first=wait_for(client,original['id'])
    response=client.post(f"/api/investigations/{original['id']}/retry")
    assert response.status_code==201
    assert response.json()['id']!=original['id']
    assert wait_for(client,response.json()['id'])['status']=='succeeded'
    assert client.get('/api/investigations/'+original['id']).json()['patch']==first['patch']


def test_cancellation_stops_active_work(settings):
    with TestClient(create_app(replace(settings,step_delay=0.5))) as client:
        item=client.post('/api/investigations',json={}).json()
        wait_for(client,item['id'],{'running'})
        assert client.post(f"/api/investigations/{item['id']}/cancel").status_code==200
        assert wait_for(client,item['id'])['status']=='cancelled'
        time.sleep(0.1)
        assert client.get('/api/investigations/'+item['id']).json()['status']=='cancelled'


def test_validation_and_unconfigured_model(client):
    assert client.post('/api/investigations',json={'scenario':'../../etc/passwd'}).status_code==422
    assert client.post('/api/investigations',json={'command':'rm -rf /'}).status_code==422
    assert client.post('/api/investigations',json={'mode':'model'}).status_code==409
    assert client.get('/api/investigations/missing').status_code==404
    assert client.get('/api/health').json()['external_execution_enabled'] is False


def test_cross_origin_write_rejected(client):
    response=client.post('/api/investigations',json={},headers={'Origin':'https://attacker.example'})
    assert response.status_code==403
    assert client.get('/api/investigations').json()==[]


def signed_headers(body,delivery='delivery-1',event='workflow_run'):
    return {'X-Hub-Signature-256':'sha256='+hmac.new(b'test-secret',body,hashlib.sha256).hexdigest(),
            'X-GitHub-Delivery':delivery,'X-GitHub-Event':event,'Content-Type':'application/json'}


def failed_payload():
    return {'action':'completed','repository':{'full_name':'acme/commerce'},
            'workflow_run':{'name':'Tests','conclusion':'failure','head_branch':'main','head_sha':'abc123'}}


def test_signed_webhook_deduplicates_and_never_executes_remote_code(client):
    body=json.dumps(failed_payload()).encode()
    first=client.post('/api/webhooks/github',content=body,headers=signed_headers(body)).json()
    second=client.post('/api/webhooks/github',content=body,headers=signed_headers(body)).json()
    assert first['accepted'] and not first['duplicate']
    assert second['duplicate']
    assert first['investigation_id']==second['investigation_id']
    rows=client.get('/api/investigations').json()
    assert len(rows)==1
    assert rows[0]['phase']=='blocked'
    assert rows[0]['status']=='failed'
    assert rows[0]['source']=='github'
    assert 'No remote code' in rows[0]['diagnosis']
    assert client.post(f"/api/investigations/{rows[0]['id']}/retry").status_code==409


def test_invalid_signature_and_malformed_payload(client):
    body=b'{}'
    headers=signed_headers(body)
    headers['X-Hub-Signature-256']='sha256=wrong'
    assert client.post('/api/webhooks/github',content=body,headers=headers).status_code==401
    body=b'[]'
    assert client.post('/api/webhooks/github',content=body,headers=signed_headers(body)).status_code==400
    body=json.dumps({'action':'completed','workflow_run':None,'repository':{}}).encode()
    assert client.post('/api/webhooks/github',content=body,headers=signed_headers(body)).status_code==400


def test_successful_webhook_is_ignored(client):
    payload=failed_payload()
    payload['workflow_run']['conclusion']='success'
    body=json.dumps(payload).encode()
    response=client.post('/api/webhooks/github',content=body,headers=signed_headers(body))
    assert response.status_code==200
    assert response.json()['outcome']=='ignored'
    assert client.get('/api/investigations').json()==[]


def test_interrupted_queue_is_recovered(settings):
    store=Store(settings.data_dir/'traceci.db')
    scenario=SCENARIOS['discount']
    item=store.create('discount','demo','demo/repo',scenario.commit_sha,scenario.branch,scenario.name)
    assert store.claim()['id']==item['id']
    with TestClient(create_app(settings)) as client:
        recovered=wait_for(client,item['id'])
        assert recovered['status']=='succeeded'
        assert any(event['title']=='Recovered after restart' for event in recovered['events'])


def test_custom_local_port_accepts_same_origin_and_rejects_other_port(settings):
    with TestClient(create_app(settings),base_url='http://127.0.0.1:8001') as client:
        assert client.post('/api/investigations',json={},headers={'Origin':'http://127.0.0.1:8001'}).status_code==201
        assert client.post('/api/investigations',json={},headers={'Origin':'http://127.0.0.1:9000'}).status_code==403
        assert client.post('/api/investigations',json={},headers={'Origin':'https://127.0.0.1:8001'}).status_code==403


def test_nonascii_signature_rejected_cleanly(client):
    response=client.post('/api/webhooks/github',content=b'{}',headers=[
        (b'x-hub-signature-256',b'sha256=\xff'),(b'x-github-delivery',b'delivery-invalid')])
    assert response.status_code==401


def test_capacity_counts_older_active_jobs_and_serializes_admission(settings):
    from concurrent.futures import ThreadPoolExecutor
    from backend.app.db import QueueFull
    store = Store(settings.data_dir / "queue.db")

    def enqueue(_):
        try:
            store.create('discount', 'demo', 'demo/repo', 'sha', 'main', 'Demo')
            return True
        except QueueFull:
            return False

    for i in range(29):
        assert enqueue(i)
    running = store.claim()
    for i in range(100):
        store.record_webhook(str(i), dict(repository='example/test', commit_sha='abc',
                                           branch='main', title='Failed build'))
    assert all(item['status'] == 'failed' for item in store.list())
    with ThreadPoolExecutor(max_workers=5) as pool:
        assert sum(pool.map(enqueue, range(5))) == 1
    assert store.cancel(running['id'])
    assert enqueue(0)
