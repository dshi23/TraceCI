"""Local-first HTTP API with optional single-owner OAuth."""
from contextlib import asynccontextmanager
import hashlib
import hmac
import json
import re
from urllib.parse import urlsplit
from pathlib import Path
import time
from typing import Literal
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from .auth import install_auth
from .stream import router as stream_router
from .github import router as github_router, snapshot
from .evaluation import score
from .agent import Worker
from .config import ROOT, Settings
from .db import Store, TERMINAL, QueueFull, ReviewConflict
from .sandbox import docker_available
from .scenarios import SCENARIOS

class CreateInvestigation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    scenario: Literal['discount','shipping','pagination'] = 'discount'
    mode: Literal['demo','model'] = 'demo'


class PatchReview(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    decision: Literal['approved', 'rejected']
    sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    comment: str = Field(default='', max_length=1000)


class Evaluation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    mode: Literal['model','demo']
    confirm_cost: bool = False


class Selection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    repo: str
    run_id: int
    sha: str
    source: str
    tests: str


class Approved(Selection):
    consent: Literal[True]


def create_app(settings: Settings | None = None):
    settings = settings or Settings.from_env()
    store = Store(settings.data_dir/'traceci.db', settings.database_url)
    if settings.redis_url:
        from .broker import Dispatcher
        worker = Dispatcher(store, settings)
    else:
        worker = Worker(store, settings)
    cached_docker = {'at':0.0,'available':False,'reason':'Not checked yet.'}

    def model_health():
        if time.monotonic()-cached_docker['at']>20:
            available,reason=docker_available(settings.docker_image)
            cached_docker.update(at=time.monotonic(),available=available,reason=reason)
        return bool(settings.api_key and settings.model and cached_docker['available'])

    @asynccontextmanager
    async def lifespan(app):
        worker.start()
        try:
            yield
        finally:
            worker.shutdown()

    app = FastAPI(title='TraceCI',version='0.1.0',lifespan=lifespan)
    app.state.store,app.state.worker,app.state.settings=store,worker,settings
    app.add_middleware(CORSMiddleware,allow_origins=[
        'http://localhost:5173','http://127.0.0.1:5173','http://localhost:8000','http://127.0.0.1:8000',
        'http://localhost:4173','http://127.0.0.1:4173'],allow_methods=['GET','POST'],allow_headers=['Content-Type', 'Last-Event-ID'])

    install_auth(app, settings)
    app.include_router(github_router)
    app.include_router(stream_router)

    @app.middleware('http')
    async def local_write_origins(request,call_next):
        if request.method=='POST' and not request.url.path.startswith('/api/webhooks/'):
            origin=request.headers.get('origin')
            if origin and origin != settings.origin:
                try:
                    parsed = urlsplit(origin)
                    allowed = (parsed.scheme == 'http' and parsed.hostname in {'localhost','127.0.0.1'}
                        and parsed.port in {5173,4173,request.url.port or 80}
                        and not parsed.username and not parsed.password and not parsed.path
                        and not parsed.query and not parsed.fragment)
                except ValueError:
                    allowed = False
                if not allowed:
                    return JSONResponse({'detail':'Cross-origin write rejected.'},status_code=403)
        response=await call_next(request)
        response.headers['X-Content-Type-Options']='nosniff'
        return response

    @app.exception_handler(QueueFull)
    async def queue_full(request, exc):
        return JSONResponse({'detail':'Queue is full. Wait for existing investigations to finish.'}, status_code=429)

    def get_item(identifier):
        item=store.get(identifier)
        if not item:
            raise HTTPException(404,'Investigation not found.')
        return item

    def enqueue(scenario_id,mode):
        if mode=='model' and not model_health():
            raise HTTPException(409,'Model mode requires an API key, a model, and a running Docker daemon with the configured image already pulled.')
        scenario=SCENARIOS[scenario_id]
        item=store.create(scenario_id,mode,'traceci-demo/commerce-api',scenario.commit_sha,scenario.branch,scenario.name)
        store.event(item['id'],'info','Investigation queued',
                    'Offline deterministic baseline selected.' if mode=='demo' else 'Model-backed investigation selected; code execution is Docker-only.')
        worker.wakeup.set()
        return store.get(item['id'])

    @app.get('/api/health')
    def health():
        configured=model_health()
        return {'status':'ok','database':'postgresql' if settings.database_url else 'sqlite',
                'queue':'redis' if settings.redis_url else 'embedded',
                'worker_alive':worker.alive(), 'execution_mode':'trusted-fixtures','model_configured':configured,
                'provider':settings.provider,'model_name':settings.model or None,'docker_available':cached_docker['available'],
                'docker_reason':cached_docker['reason'],'webhook_configured':bool(settings.webhook_secret),
                'external_execution_enabled':bool(settings.repair_repos),
                'repair_repos':settings.repair_repos}

    @app.post('/api/github/preview')
    def preview(body: Selection, request: Request):
        return snapshot(request, **body.model_dump())

    @app.post('/api/github/repair', status_code=201)
    def repair(body: Approved, request: Request):
        if body.repo.lower() not in settings.repair_repos:
            raise HTTPException(403, 'Add this trusted public repository to TRACE_REPAIR_REPOS first.')
        if not model_health():
            raise HTTPException(409, 'Model credentials and a prepared Docker runner are required.')
        data = snapshot(request, **body.model_dump(exclude={'consent'}))
        data['provider'] = settings.provider
        run = data['run']
        item = store.create(str(run['id']), 'model', body.repo, run['sha'], run['branch'],
                            run['title'], source='github', snapshot=data)
        store.event(item['id'], 'info', 'Approved repository repair',
                    f"{body.source} and {body.tests} at {run['sha']}. Only these files will be mounted.")
        worker.wakeup.set()
        return store.get(item['id'])

    @app.get('/api/evaluations/{batch}')
    def evaluation(batch: str):
        rows = store.trials(batch)
        if not rows:
            raise HTTPException(404, 'Unknown evaluation.')
        return score(rows)

    @app.get('/api/evaluations')
    def evaluations():
        return [evaluation(batch) for batch in store.batches()]

    @app.post('/api/evaluations', status_code=201)
    def start_evaluation(body: Evaluation):
        if body.mode == 'model' and not (body.confirm_cost and model_health()):
            raise HTTPException(409, 'Model evaluation requires cost confirmation, a model and Docker.')
        batch = store.start_batch(SCENARIOS.values(), body.mode,
                                  settings.model if body.mode == 'model' else 'deterministic')
        worker.wakeup.set()
        return evaluation(batch)

    @app.get('/api/scenarios')
    def scenarios():
        return [{'id':s.id,'name':s.name,'description':s.description,'repository':'traceci-demo/commerce-api',
                 'branch':s.branch,'commit_sha':s.commit_sha} for s in SCENARIOS.values()]

    @app.get('/api/investigations')
    def list_investigations():
        return store.list()

    @app.post('/api/investigations',status_code=201)
    def create_investigation(body:CreateInvestigation):
        return enqueue(body.scenario,body.mode)

    @app.get('/api/investigations/{identifier}')
    def investigation(identifier:str):
        return get_item(identifier)

    @app.post('/api/investigations/{identifier}/cancel')
    def cancel(identifier:str):
        get_item(identifier)
        if not store.cancel(identifier):
            raise HTTPException(409,'Only queued or running investigations can be cancelled.')
        return get_item(identifier)

    @app.post('/api/investigations/{identifier}/retry',status_code=201)
    def retry(identifier:str):
        item=get_item(identifier)
        if item['status'] not in TERMINAL:
            raise HTTPException(409,'Wait for the investigation to finish before retrying.')
        if item['source']!='manual':
            raise HTTPException(409,'Restart from the GitHub or Evaluations tab.')
        return enqueue(item['scenario'],item['mode'])

    @app.post('/api/investigations/{identifier}/review')
    def review(identifier: str, body: PatchReview, request: Request):
        if body.decision == 'rejected' and not body.comment:
            raise HTTPException(422, 'Explain why you are rejecting the patch.')
        if '\x00' in body.comment:
            raise HTTPException(422, 'Invalid character in review comment.')
        user = request.state.user
        try:
            store.review(identifier, body.sha256, body.decision, body.comment,
                         user['login'] if user else 'Local owner')
        except KeyError:
            raise HTTPException(404, 'Investigation not found.')
        except ReviewConflict as conflict:
            raise HTTPException(409, str(conflict))
        return get_item(identifier)

    @app.get('/api/investigations/{identifier}/patch')
    def patch(identifier:str):
        item=get_item(identifier)
        if not item['patch']:
            raise HTTPException(404,'No candidate patch is available.')
        if (item.get('review_status') != 'approved'
                or item['review']['sha256'] != item['patch_sha256']):
            raise HTTPException(409, 'Approve this verified patch before downloading it.')
        return PlainTextResponse(item['patch'],headers={'Content-Disposition':f'attachment; filename="traceci-{identifier}.patch"'})

    @app.post('/api/webhooks/github')
    async def webhook(request:Request):
        if not settings.webhook_secret:
            raise HTTPException(503,'GitHub webhook is not configured. Set GITHUB_WEBHOOK_SECRET.')
        body=bytearray()
        async for part in request.stream():
            body.extend(part)
            if len(body)>1024*1024:
                raise HTTPException(413,'Webhook body exceeds 1 MB.')
        signature=request.headers.get('x-hub-signature-256','')
        expected='sha256='+hmac.new(settings.webhook_secret.encode(),body,hashlib.sha256).hexdigest()
        if not re.fullmatch(r'sha256=[0-9a-f]{64}', signature) or not hmac.compare_digest(signature,expected):
            raise HTTPException(401,'Invalid GitHub webhook signature.')
        delivery=request.headers.get('x-github-delivery','')
        if not delivery or len(delivery)>128 or not delivery.isascii():
            raise HTTPException(400,'A valid X-GitHub-Delivery header is required.')
        try:
            payload=json.loads(body)
        except (ValueError,UnicodeDecodeError):
            raise HTTPException(400,'Invalid JSON body.')
        if not isinstance(payload,dict):
            raise HTTPException(400,'Expected a JSON object.')
        metadata=None
        if request.headers.get('x-github-event')=='workflow_run' and payload.get('action')=='completed':
            run=payload.get('workflow_run')
            repo=payload.get('repository')
            if not isinstance(run,dict) or not isinstance(repo,dict):
                raise HTTPException(400,'Missing workflow_run or repository object.')
            if run.get('conclusion') in {'failure','timed_out'}:
                fields={'repository':repo.get('full_name'),'commit_sha':run.get('head_sha'),
                        'branch':run.get('head_branch'),'title':run.get('name') or 'Failed GitHub workflow'}
                if any(not isinstance(value,str) or not value or len(value)>300 for value in fields.values()):
                    raise HTTPException(400,'Invalid workflow metadata.')
                if type(run.get('id')) is int and run['id'] > 0:
                    fields['run_id'] = str(run['id'])
                metadata=fields
        result,duplicate=store.record_webhook(delivery,metadata)
        return {'accepted':True,'duplicate':duplicate,'outcome':result['outcome'],
                'investigation_id':result['investigation_id'],'external_execution_enabled':False}

    frontend=ROOT/'frontend'/'dist'
    if frontend.is_dir():
        app.mount('/assets',StaticFiles(directory=frontend/'assets'),name='assets')

        @app.get('/favicon.svg')
        def favicon():
            return FileResponse(frontend/'favicon.svg',media_type='image/svg+xml')

        @app.get('/')
        def index():
            return FileResponse(frontend/'index.html')
    else:
        @app.get('/')
        def index():
            return {'service':'TraceCI','docs':'/docs','frontend':'Start the frontend development server, or build frontend/dist to serve it here.'}

    return app

app=create_app()
