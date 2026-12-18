"""Shared emulator for provider tests on machines without the Docker test image."""
import os

import pytest

from backend.app import agent


@pytest.fixture
def configure_runner(monkeypatch):
    def configure(scenario):
        if os.getenv('TRACE_TEST_DOCKER') == '1':
            return
        monkeypatch.setattr(agent, 'docker_available', lambda _: (True, 'ready'))

        def simulate(directory, **kwargs):
            assert kwargs['docker_image'] == 'python:3.12-slim'
            source = (directory / scenario.filename).read_text()
            if source != scenario.source.replace(scenario.old, scenario.new, 1):
                return 1, 'FAILED (failures=1)'
            # Do not expose a future test in the model's intermediate tool result.
            if (directory / 'test_holdout.py').exists():
                return 0, 'test_holdout.Holdout ... ok\nRan 2 tests\nOK\n'
            return 0, 'Ran 1 test\nOK\n'

        monkeypatch.setattr(agent, 'run_tests', simulate)
    return configure
