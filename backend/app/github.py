"""Bounded, read-only GitHub Actions client for public repositories."""
from contextlib import contextmanager
import base64
import json
import re
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request

router = APIRouter(prefix='/api/github')
REPO = re.compile(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}')
SHA = re.compile('[a-f0-9]{40}')
PY_FILE = re.compile(r'(?:[a-zA-Z0-9_-]+/)*[a-zA-Z_][a-zA-Z_0-9]*\.py')
FAILURES = ('failure', 'timed_out')


def bounded(response, limit):
    if response.status_code != 200:
        status = response.status_code
        if status == 404:
            raise HTTPException(404, 'Repository, run or file not found on GitHub.')
        if status in (403, 429):
            raise HTTPException(403, 'GitHub denied this read. Check access and API rate limits.')
        raise HTTPException(502, f'GitHub returned HTTP {status}.')
    data = bytearray()
    for chunk in response.iter_bytes(chunk_size=65536):
        data.extend(chunk)
        if len(data) > limit:
            raise HTTPException(413, 'GitHub response exceeds the size limit.')
    return bytes(data)


def scrub(text):
    text = re.sub(r'\x1b\[[0-9;]*[mK]', '', text)
    text = re.sub(r'(?i)(?:gh[pousr]_|github_pat_|sk-ant-)[\w-]+', '[redacted]', text)
    return re.sub(r'(?im)(authorization|token|password|secret|api[_-]?key)\s*[:=].*',
                  r'\1: [redacted]', text)


class Repository:
    def __init__(self, name, token='', transport=None):
        if not REPO.fullmatch(name) or name.split('/')[1] in ('.', '..'):
            raise HTTPException(422, 'Use owner/repository.')
        self.name = name
        self.client = httpx.Client(transport=transport, timeout=12, follow_redirects=False)
        self.headers = {'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28'}
        if token:
            self.headers['Authorization'] = 'Bearer ' + token

    def stream(self, resource, **params):
        return self.client.stream('GET', f'https://api.github.com/repos/{self.name}{resource}',
                                  headers=self.headers, params=params)

    def get(self, resource, **params):
        with self.stream(resource, **params) as response:
            return json.loads(bounded(response, 6_000_000))

    def require_public(self):
        meta = self.get('')
        if meta.get('private') is not False or meta['full_name'].lower() != self.name.lower():
            raise HTTPException(403, 'Only public repositories are supported.')

    def summary(self, raw):
        sha = raw['head_sha']
        if not SHA.fullmatch(sha) or raw['repository']['full_name'].lower() != self.name.lower():
            raise HTTPException(502, 'Unexpected workflow identity.')
        return dict(id=int(raw['id']), sha=sha, title=raw.get('name') or 'Workflow',
                    branch=raw.get('head_branch') or 'detached', conclusion=raw.get('conclusion'),
                    attempt=int(raw.get('run_attempt') or 1), created=raw['created_at'])

    def runs(self):
        runs = self.get('/actions/runs', status='completed', per_page=30)['workflow_runs']
        return [self.summary(run) for run in runs]

    def run(self, run_id):
        result = self.summary(self.get(f'/actions/runs/{int(run_id)}'))
        if result['id'] != run_id or result['conclusion'] not in FAILURES:
            raise HTTPException(409, 'Select a failed or timed-out workflow run.')
        return result

    def files(self, sha):
        commit = self.get(f'/git/commits/{sha}')
        tree_id = commit['tree']['sha']
        if commit['sha'] != sha or not SHA.fullmatch(tree_id):
            raise HTTPException(502, 'Unexpected Git commit identity.')
        tree = self.get(f'/git/trees/{tree_id}', recursive=1)
        if tree.get('truncated'):
            raise HTTPException(413, 'Git tree is too large for a focused investigation.')
        return {entry['path']: entry['sha'] for entry in tree['tree']
                if entry['mode'] in ('100644', '100755') and entry['type'] == 'blob'
                and PY_FILE.fullmatch(entry['path']) and entry.get('size', 0) <= 24000
                and SHA.fullmatch(entry['sha'])}

    def blob(self, blob_id):
        raw = self.get(f'/git/blobs/{blob_id}')
        if raw.get('sha') != blob_id or raw.get('encoding') != 'base64':
            raise HTTPException(502, 'Unexpected file identity.')
        content = base64.b64decode(raw['content'])
        if len(content) > 24000 or b'\x00' in content:
            raise HTTPException(422, 'Select UTF-8 source files up to 24 KB.')
        return content.decode('utf-8')

    def log(self, job_id):
        with self.stream(f'/actions/jobs/{int(job_id)}/logs') as response:
            if response.status_code != 302:
                data = bounded(response, 1_000_000)
            else:
                location = response.headers.get('location', '')
                url = urlsplit(location)
                if (url.scheme != 'https' or url.username or url.password or url.port not in (None, 443)
                        or not (url.hostname or '').endswith(('.blob.core.windows.net',
                                                             '.actions.githubusercontent.com'))):
                    raise HTTPException(502, 'Unexpected GitHub log location.')
                # Never forward the GitHub bearer token to storage.
                with self.client.stream('GET', location) as download:
                    data = bounded(download, 1_000_000)
        return scrub(data.decode('utf-8', errors='replace'))[-12000:]

    def inspect(self, run_id):
        run = self.run(run_id)
        jobs = self.get(f"/actions/runs/{run_id}/attempts/{run['attempt']}/jobs", per_page=100)['jobs']
        failures = []
        for job in jobs:
            if job.get('conclusion') not in FAILURES or job['head_sha'] != run['sha']:
                continue
            failures.append(dict(id=int(job['id']), name=job['name'],
                                 steps=[s['name'] for s in job.get('steps', []) if s['conclusion'] in FAILURES]))
        log, warning = '', ''
        if failures:
            try:
                log = self.log(failures[0]['id'])
            except (HTTPException, httpx.HTTPError) as error:
                if getattr(error, 'status_code', None) == 403:
                    warning = ('GitHub denied access to the job log. Check permissions and API limits.'
                               if 'Authorization' in self.headers else
                               'GitHub denied anonymous log access. Configure GitHub OAuth or view the log on GitHub.')
                else:
                    warning = 'First failed job log unavailable, expired or over 1 MB. See GitHub for full logs.'
        try:
            files = sorted(self.files(run['sha']))
        except (HTTPException, httpx.HTTPError):
            files = []
            warning = (warning + ' Commit tree unavailable or too large. Source selection disabled.').strip()
        return dict(run=run, jobs=failures, log=log, warning=warning, files=files)


@contextmanager
def repository(request, name):
    user = request.state.user
    repo = Repository(name, user['token'] if user else '', getattr(request.app.state, 'github_transport', None))
    try:
        repo.require_public()
        yield repo
    except httpx.HTTPError as exc:
        raise HTTPException(502, 'Could not reach GitHub. Try again later.') from exc
    except (KeyError, ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(502, 'Unexpected GitHub response. Refresh and retry.') from exc
    finally:
        repo.client.close()


@router.get('/runs')
def runs(request: Request, repo: str):
    with repository(request, repo) as github:
        return github.runs()


@router.get('/runs/{run_id}')
def inspect(request: Request, repo: str, run_id: int):
    with repository(request, repo) as github:
        return github.inspect(run_id)


def snapshot(request, repo, run_id, sha, source, tests):
    """At most two regular blobs from the selected run. Never use paths from a checkout."""
    from .source_policy import validate_source
    if not SHA.fullmatch(sha) or not all(PY_FILE.fullmatch(p) for p in (source, tests)):
        raise HTTPException(422, 'Select two Python files at a full commit SHA.')
    filename = source.split('/')[-1]
    if (filename.startswith('test') or filename.startswith('__') or filename.endswith('_test.py')
            or not tests.split('/')[-1].startswith('test') or source == tests):
        raise HTTPException(422, 'Choose a regular module and a separate test*.py file.')
    with repository(request, repo) as github:
        run = github.run(run_id)
        if run['sha'] != sha:
            raise HTTPException(409, 'Workflow changed. Reload the run before continuing.')
        tree = github.files(sha)
        if not all(path in tree for path in (source, tests)):
            raise HTTPException(422, 'Both files must be small regular files in the selected tree.')
        code, suite = github.blob(tree[source]), github.blob(tree[tests])
    try:
        validate_source(code)
    except (ValueError, RecursionError) as exc:
        raise HTTPException(422, 'Choose a self-contained Python function module. ' + str(exc)) from exc
    if 'unittest' not in suite:
        raise HTTPException(422, 'The selected suite must use Python unittest.')
    return dict(run=run, path=source, test_path=tests, code=code, suite=suite)
