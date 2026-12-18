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


@pytest.fixture
def postgres_url():
    """Never mutate shared tables. Every test owns a random schema."""
    import uuid
    from urllib.parse import urlencode

    url = os.getenv('TRACE_TEST_DATABASE_URL')
    if not url:
        pytest.skip('Set TRACE_TEST_DATABASE_URL to run PostgreSQL integration tests.')
    import psycopg
    from psycopg import sql

    schema = 'test_' + uuid.uuid4().hex
    with psycopg.connect(url, autocommit=True) as db:
        db.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
        try:
            yield url + ('&' if '?' in url else '?') + urlencode({'options': '-csearch_path=' + schema})
        finally:
            db.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
