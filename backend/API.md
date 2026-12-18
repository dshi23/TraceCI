# TraceCI API

Start from project root: `.venv/bin/python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000`.
Interactive API: `/docs`.

- `GET /api/health`: service status; `model_configured` only true when key, model and Docker image are ready. Docker availability is cached for 20 seconds.
- `GET /api/scenarios`: three immutable bundled Python regressions.
- `POST /api/investigations`: `{ "scenario": "discount", "mode": "demo" }`. Returns HTTP 201 and a queued investigation. Modes: `demo`, `model`; scenarios: `discount`, `shipping`, `pagination`.
- `GET /api/investigations`: newest 100 investigations.
- `GET /api/investigations/{id}`: investigation plus ordered `events`.
- `POST /api/investigations/{id}/cancel`: cancels queued/running work. Stops an active test process.
- `POST /api/investigations/{id}/retry`: creates a separate run from the original scenario, preserving history; terminal manual runs only.
- `GET /api/investigations/{id}/patch`: download unified diff. Returns 404 before a candidate exists.
- `POST /api/webhooks/github`: HMAC-SHA256 verification, 1 MB body limit, transactional delivery idempotency. Failed/timed-out completed `workflow_run` payloads create an explicitly blocked record. Other signed payloads are ignored. **External repositories are not downloaded or executed.**

Investigation states: `queued`, `running`, `succeeded`, `failed`, `cancelled`.
Phases: `queued`, `checkout`, `reproduce`, `investigate`, `patch`, `verify`, `complete`, `failed`, `cancelled`, `blocked`.
Events: `{id,created_at,kind,title,detail}`. Metrics: `{duration_seconds,tool_calls}`. Times are ISO 8601 UTC.

Demo mode runs reviewed bundled Python code on the local host and applies a deterministic, known repair. It does not call a model. Model mode uses Anthropic Messages client tool calls and requires `ANTHROPIC_API_KEY`, explicit `ANTHROPIC_MODEL`, and a Docker daemon with `CI_DOCKER_IMAGE` already available locally. Generated code executes only within that restricted container. The test file is never writable through agent tools. Tool calls, test execution, output, and job duration are bounded. Model calls may take up to 35 seconds; cancellation is checked immediately after an in-flight request completes.

SQLite stores the queue, evidence and patches under `CI_DATA_DIR` (default `data/`). A single worker starts with the API lifespan. On restart interrupted jobs requeue from their immutable starting fixture. Run one API process; multiple replicas are not supported. Queue capacity is 30. This local starter has no user authentication or tenant isolation and must remain bound to loopback. No pull request creation or merge endpoint is provided.
