from dataclasses import replace
from pathlib import Path
from backend.app import execution
from backend.app.agent import Worker
from backend.app.config import Settings
from backend.app.db import Store
from backend.app.scenarios import SCENARIOS


def test_docker_client_keeps_connection_settings_without_passing_api_secrets(tmp_path,monkeypatch):
    monkeypatch.setenv('DOCKER_HOST','unix:///run/user/1000/docker.sock')
    monkeypatch.setenv('DOCKER_TLS_VERIFY','1')
    monkeypatch.setenv('ANTHROPIC_API_KEY','must-not-forward')
    captured={}
    class Process:
        returncode=0
        def __init__(self,command,**kwargs):
            captured.update(kwargs)
            kwargs['stdout'].write(b'actual test output')
        def poll(self):
            return 0
    monkeypatch.setattr(execution.subprocess,'Popen',Process)
    monkeypatch.setattr(execution,'command_for_tests',lambda *_:['docker','run','sandbox'])
    monkeypatch.setattr(execution,'cleanup_container',lambda *_:None)
    code,output=execution.run_tests(tmp_path,docker_image='test-image')
    assert code==0 and output=='actual test output'
    assert captured['env']['DOCKER_HOST']=='unix:///run/user/1000/docker.sock'
    assert captured['env']['DOCKER_TLS_VERIFY']=='1'
    assert 'ANTHROPIC_API_KEY' not in captured['env']


def test_model_run_tests_tool_is_counted_once(tmp_path,monkeypatch):
    from backend.app import agent
    scenario=SCENARIOS['discount']
    store=Store(tmp_path/'test.db')
    item=store.create('discount','model','demo/repo',scenario.commit_sha,scenario.branch,scenario.name)
    claimed=store.claim()
    worker=Worker(store,Settings(data_dir=tmp_path,api_key='fake-key',model='test-model',step_delay=0))
    monkeypatch.setattr(agent,'docker_available',lambda _: (True,'ready'))
    executions=[]
    def fake_tests(*args,**kwargs):
        executions.append(kwargs)
        return (1,'Ran 6 tests\nFAILED (failures=1)\n') if len(executions)==1 else (0,'Ran 6 tests\n\nOK\n')
    monkeypatch.setattr(agent,'run_tests',fake_tests)
    def fake_model(scenario,workdir,identifier,before,check,test):
        path=workdir/scenario.filename
        path.write_text(scenario.source.replace(scenario.old,scenario.new))
        test()
        return 'Evidence-based diagnosis',3  # read, replace, run_tests
    monkeypatch.setattr(worker,'model_investigation',fake_model)
    worker.investigate(claimed)
    result=store.get(item['id'])
    assert result['status']=='succeeded'
    assert len(executions)==3
    assert result['metrics']['tool_calls']==5  # reproduce + 3 model tools + final verification
    assert all(call['docker_image'] for call in executions)
