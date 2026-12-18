"""Provider protocol tests use a scripted HTTP client; no network or paid calls."""
import copy
import os
from pathlib import Path
import time
from types import SimpleNamespace
import pytest
from backend.app import agent
from backend.app.agent import Worker
from backend.app.config import Settings
from backend.app.db import Store
from backend.app.execution import BudgetExceeded, run_tests
from backend.app.scenarios import SCENARIOS


def setup_model_worker(tmp_path,monkeypatch):
    scenario=SCENARIOS['discount']
    store=Store(tmp_path/'model.db')
    item=store.create('discount','model','demo/repo',scenario.commit_sha,scenario.branch,scenario.name)
    claimed=store.claim()
    worker=Worker(store,Settings(data_dir=tmp_path,api_key='not-a-real-key',model='test-model',step_delay=0))
    monkeypatch.setattr(agent,'docker_available',lambda _: (True,'ready'))
    executions=[]
    def fixture_tests(workdir,**kwargs):
        # Inspect the actual edited source. Docker invocation itself is separately tested.
        source=(workdir/scenario.filename).read_text()
        executions.append(source)
        if scenario.new in source:
            return 0,'Ran 6 tests in 0.001s\n\nOK\n'
        return 1,'Ran 6 tests in 0.001s\nFAILED (failures=1)\n'
    monkeypatch.setattr(agent,'run_tests',fixture_tests)
    return scenario,store,item,claimed,worker,executions


def scripted_provider(monkeypatch,responses):
    requests=[]
    class Client:
        def __init__(self,**kwargs):
            pass
        def __enter__(self):
            return self
        def __exit__(self,*args):
            pass
        def post(self,url,**kwargs):
            assert url=='https://api.anthropic.com/v1/messages'
            assert kwargs['headers']['anthropic-version']=='2023-06-01'
            requests.append(copy.deepcopy(kwargs['json']))
            status,body=responses[len(requests)-1]
            return SimpleNamespace(status_code=status,json=lambda:body)
    monkeypatch.setattr(agent.httpx,'Client',Client)
    return requests


def test_model_protocol_passes_tool_results_and_verifies_actual_edit(tmp_path,monkeypatch):
    scenario,store,item,claimed,worker,executions=setup_model_worker(tmp_path,monkeypatch)
    requests=scripted_provider(monkeypatch,[
        (200,{'stop_reason':'tool_use','content':[
            {'type':'tool_use','id':'read-1','name':'read_file','input':{'path':scenario.filename}}]}),
        (200,{'stop_reason':'tool_use','content':[
            {'type':'tool_use','id':'edit-1','name':'replace_text','input':{'old':scenario.old,'new':scenario.new}},
            {'type':'tool_use','id':'tests-1','name':'run_tests','input':{}}]}),
        (200,{'stop_reason':'end_turn','content':[{'type':'text','text':'The caller omitted the optional customer discount. Passing it through repairs the reproduced regression.'}]}),
    ])
    worker.investigate(claimed)
    result=store.get(item['id'])
    assert result['status']=='succeeded',result['diagnosis']
    assert len(requests)==3
    read_result=requests[1]['messages'][-1]['content'][0]
    assert read_result=={'type':'tool_result','tool_use_id':'read-1','content':scenario.source,'is_error':False}
    returned_tools=requests[2]['messages'][-1]['content']
    assert [block['tool_use_id'] for block in returned_tools]==['edit-1','tests-1']
    assert '+    '+scenario.new in returned_tools[0]['content']
    assert 'Exit code: 0' in returned_tools[1]['content']
    assert scenario.old in executions[0] and scenario.new not in executions[0]
    assert scenario.new in executions[-1]
    assert len(executions)==3  # reproduce, model-run test, independent final verification
    assert result['metrics']['tool_calls']==5
    assert '--- a/orders.py' in result['patch']


@pytest.mark.parametrize('status',[401,429,500])
def test_model_provider_error_records_failure_without_claiming_fix(tmp_path,monkeypatch,status):
    scenario,store,item,claimed,worker,executions=setup_model_worker(tmp_path,monkeypatch)
    scripted_provider(monkeypatch,[(status,{'error':{'message':'provider problem'}})])
    worker.investigate(claimed)
    result=store.get(item['id'])
    assert result['status']=='failed'
    assert f'HTTP {status}' in result['diagnosis']
    assert 'not-a-real-key' not in result['diagnosis']
    assert result['patch']==''
    assert result['tests_after']==''
    assert len(executions)==1


def test_real_test_timeout_kills_spawned_process_group(tmp_path):
    (tmp_path/'test_hanging.py').write_text('''import subprocess
import sys
import time
import unittest
from pathlib import Path

class HangingTest(unittest.TestCase):
    def test_child_process(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        Path("child.pid").write_text(str(child.pid))
        time.sleep(60)
''')
    started=time.monotonic()
    with pytest.raises(BudgetExceeded,match='exceeded'):
        run_tests(tmp_path,timeout=0.6)
    assert time.monotonic()-started<5
    pid=int((tmp_path/'child.pid').read_text())
    # Orphaned killed children may briefly remain as zombies until PID 1 reaps them.
    # Neither a missing process nor a zombie can continue executing test code.
    def still_running():
        try:
            state=Path(f'/proc/{pid}/stat').read_text().split(') ',1)[1].split()[0]
            return state not in {'Z','X'}
        except FileNotFoundError:
            return False
    deadline=time.monotonic()+1
    while still_running() and time.monotonic()<deadline:
        time.sleep(0.02)
    assert not still_running(),f'Child {pid} survived process-group timeout'
