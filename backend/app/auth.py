"""Single-owner GitHub OAuth. Session IDs, states and tokens never go to SQLite."""
import base64
import hashlib
import secrets
import time
from threading import Lock
from urllib.parse import urlencode, urlsplit

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

SESSION = 'traceci_session'
BINDING = 'traceci_login'
CALLBACK = '/api/auth/callback'


def install_auth(app, settings):
    origin = settings.origin
    url = urlsplit(origin)
    enabled = any((settings.client_id, settings.client_secret, settings.owner_id))
    if enabled and not (settings.client_id and settings.client_secret and settings.owner_id.isdecimal()):
        raise ValueError('Set GITHUB_CLIENT_ID, GITHUB_CLIENT_SECRET and numeric GITHUB_OWNER_ID together.')
    local = url.hostname in ('localhost', '127.0.0.1')
    if (url.username or url.password or not url.hostname or url.path or url.query or url.fragment
            or not (url.scheme == 'https' or (local and url.scheme == 'http'))):
        raise ValueError('TRACE_ORIGIN must be an HTTPS origin or HTTP loopback URL, without a path.')
    if not local and not enabled:
        raise ValueError('A non-local origin requires GitHub login.')
    hosts = [url.hostname] if enabled else ['localhost', '127.0.0.1', 'testserver']
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts, www_redirect=False)
    cookies = dict(httponly=True, secure=url.scheme == 'https', samesite='lax', path='/')
    pending, sessions = {}, {}
    lock = Lock()

    def prune():
        for cache in (pending, sessions):
            for key, item in list(cache.items()):
                if item['expires'] <= time.monotonic():
                    del cache[key]

    @app.middleware('http')
    async def authenticate(request: Request, call_next):
        path = request.url.path
        with lock:
            prune()
            user = sessions.get(request.cookies.get(SESSION))
        def session_active():
            if not enabled:
                return True
            with lock:
                return (user is not None and user['expires'] > time.monotonic()
                        and sessions.get(request.cookies.get(SESSION)) is user)

        request.state.user = user
        request.state.session_active = session_active
        if enabled and path.startswith('/api/') and path not in {
            '/api/auth/session', '/api/auth/login', CALLBACK, '/api/webhooks/github'
        } and not user:
            return JSONResponse({'detail': 'Sign in with GitHub.'}, status_code=401)
        if (enabled and request.method == 'POST' and path != '/api/webhooks/github'
                and request.headers.get('origin') != origin):
            return JSONResponse({'detail': 'Invalid request origin.'}, status_code=403)
        response = await call_next(request)
        if path.startswith('/api/'):
            response.headers['Cache-Control'] = 'no-store'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['X-Frame-Options'] = 'DENY'
        return response

    @app.get('/api/auth/session')
    def session(request: Request):
        user = request.state.user
        return {'enabled': enabled, 'login': user['login'] if user else None}

    @app.get('/api/auth/login')
    def login():
        if not enabled:
            raise HTTPException(409, 'GitHub login is not configured.')
        state, binding, verifier = (secrets.token_urlsafe(48) for _ in range(3))
        digest = hashlib.sha256(verifier.encode()).digest()
        with lock:
            if len(pending) >= 128:
                raise HTTPException(429, 'Too many sign-in attempts. Try again later.')
            pending[state] = dict(binding=binding, verifier=verifier, expires=time.monotonic() + 600)
        params = dict(client_id=settings.client_id, redirect_uri=origin + CALLBACK,
                      state=state, scope='read:user', code_challenge_method='S256',
                      code_challenge=base64.urlsafe_b64encode(digest).decode().rstrip('='))
        response = RedirectResponse('https://github.com/login/oauth/authorize?' + urlencode(params), 303)
        response.set_cookie(BINDING, binding, max_age=600, **cookies)
        return response

    @app.get(CALLBACK)
    def callback(request: Request, state: str = '', code: str = ''):
        with lock:
            attempt = pending.pop(state, None)
        binding = request.cookies.get(BINDING, '')
        if not attempt or not code or not secrets.compare_digest(binding.encode(), attempt['binding'].encode()):
            return RedirectResponse('/?auth=expired', 303)
        try:
            with httpx.Client(timeout=12, follow_redirects=False) as client:
                result = client.post('https://github.com/login/oauth/access_token',
                    headers={'Accept': 'application/json'},
                    data=dict(client_id=settings.client_id, client_secret=settings.client_secret,
                              code=code, code_verifier=attempt['verifier'], redirect_uri=origin + CALLBACK))
                token = result.raise_for_status().json()['access_token']
                profile = client.get('https://api.github.com/user',
                    headers={'Authorization': 'Bearer ' + token}).raise_for_status().json()
                uid, name = str(profile['id']), profile['login']
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return RedirectResponse('/?auth=failed', 303)
        if uid != settings.owner_id:
            return RedirectResponse('/?auth=denied', 303)
        key = secrets.token_urlsafe(48)
        with lock:
            sessions.pop(request.cookies.get(SESSION), None)
            sessions[key] = dict(login=name, token=token, expires=time.monotonic() + 28800)
        response = RedirectResponse('/', 303)
        response.delete_cookie(BINDING, path='/')
        response.set_cookie(SESSION, key, max_age=28800, **cookies)
        return response

    @app.post('/api/auth/logout')
    def logout(request: Request):
        with lock:
            sessions.pop(request.cookies.get(SESSION), None)
        response = JSONResponse({'ok': True})
        response.delete_cookie(SESSION, path='/')
        return response
