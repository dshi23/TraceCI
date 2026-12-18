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

    provider: str = 'anthropic'
    repair_repos: tuple[str, ...] = ()
    client_id: str = ''
    client_secret: str = ''
    owner_id: str = ''
    origin: str = 'http://127.0.0.1:8000'

    database_url: str = ''
    redis_url: str = ''
    queue_name: str = 'traceci'

    def __post_init__(self):
        if self.database_url and not self.database_url.startswith(('postgresql://', 'postgres://')):
            raise ValueError('TRACE_DATABASE_URL must be a PostgreSQL URL.')
        if self.redis_url and (not self.database_url or not self.redis_url.startswith(('redis://', 'rediss://'))):
            raise ValueError('Set TRACE_DATABASE_URL and a valid TRACE_REDIS_URL together for external workers.')
        if not self.queue_name or not self.queue_name.replace('-', '').replace('_', '').isalnum():
            raise ValueError('Use letters, digits, underscores or hyphens in TRACE_QUEUE_NAME.')

    @classmethod
    def from_env(cls):
        provider = os.getenv('TRACE_PROVIDER','').lower().strip()
        defaults = {'deepseek':'deepseek-flash', 'openai':'gpt-5.4-mini', 'anthropic':''}
        if not provider:
            configured = [name for name in defaults if os.getenv(name.upper()+'_API_KEY', '').strip()]
            if len(configured) > 1:
                raise ValueError('Select TRACE_PROVIDER when multiple provider keys are set.')
            provider = configured[0] if configured else 'deepseek'
        if provider not in defaults:
            raise ValueError('TRACE_PROVIDER must be deepseek, openai or anthropic.')
        prefix = provider.upper()
        return cls(
            redis_url=os.getenv('TRACE_REDIS_URL', '').strip(),
            queue_name=os.getenv('TRACE_QUEUE_NAME', 'traceci').strip(),
            database_url=os.getenv('TRACE_DATABASE_URL', '').strip(),
            data_dir=Path(os.environ.get('CI_DATA_DIR', str(ROOT / 'data'))).resolve(),
            repair_repos=tuple(name.strip().lower() for name in os.getenv('TRACE_REPAIR_REPOS', '').split(',') if name.strip()),
            client_id=os.getenv('GITHUB_CLIENT_ID', '').strip(),
            client_secret=os.getenv('GITHUB_CLIENT_SECRET', '').strip(),
            owner_id=os.getenv('GITHUB_OWNER_ID', '').strip(),
            origin=os.getenv('TRACE_ORIGIN', 'http://127.0.0.1:8000').rstrip('/'),
            provider=provider,
            api_key=os.getenv(prefix+'_API_KEY', '').strip(),
            model=os.getenv(prefix+'_MODEL', '').strip() or defaults[provider],
            webhook_secret=os.environ.get('GITHUB_WEBHOOK_SECRET', ''),
            docker_image=os.environ.get('CI_DOCKER_IMAGE', 'python:3.12-slim'),
            step_delay=float(os.environ.get('CI_STEP_DELAY', '0.4')),
            test_timeout=float(os.environ.get('CI_TEST_TIMEOUT', '20')),
            job_timeout=float(os.environ.get('CI_JOB_TIMEOUT', '180')),
        )
