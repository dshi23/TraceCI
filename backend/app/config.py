from dataclasses import dataclass
from pathlib import Path
import os

ROOT = Path(__file__).resolve().parents[2]

@dataclass(frozen=True)
class Settings:
    data_dir: Path
    api_key: str = ''
    model: str = ''
    webhook_secret: str = ''
    docker_image: str = 'python:3.12-slim'
    step_delay: float = 0.4
    test_timeout: float = 20.0
    job_timeout: float = 180.0
    max_tool_calls: int = 24

    repair_repos: tuple[str, ...] = ()
    client_id: str = ''
    client_secret: str = ''
    owner_id: str = ''
    origin: str = 'http://127.0.0.1:8000'

    @classmethod
    def from_env(cls):
        return cls(
            data_dir=Path(os.environ.get('CI_DATA_DIR', str(ROOT / 'data'))).resolve(),
            repair_repos=tuple(name.strip().lower() for name in os.getenv('TRACE_REPAIR_REPOS', '').split(',') if name.strip()),
            client_id=os.getenv('GITHUB_CLIENT_ID', '').strip(),
            client_secret=os.getenv('GITHUB_CLIENT_SECRET', '').strip(),
            owner_id=os.getenv('GITHUB_OWNER_ID', '').strip(),
            origin=os.getenv('TRACE_ORIGIN', 'http://127.0.0.1:8000').rstrip('/'),
            api_key=os.environ.get('ANTHROPIC_API_KEY', ''),
            model=os.environ.get('ANTHROPIC_MODEL', ''),
            webhook_secret=os.environ.get('GITHUB_WEBHOOK_SECRET', ''),
            docker_image=os.environ.get('CI_DOCKER_IMAGE', 'python:3.12-slim'),
            step_delay=float(os.environ.get('CI_STEP_DELAY', '0.4')),
            test_timeout=float(os.environ.get('CI_TEST_TIMEOUT', '20')),
            job_timeout=float(os.environ.get('CI_JOB_TIMEOUT', '180')),
        )
