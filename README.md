# TraceCI

A CI failure investigation workbench: reproduce a regression, inspect source,
propose a patch, rerun immutable tests, and review the evidence in a live dashboard.

**This is a runnable portfolio MVP, not a service for arbitrary production repositories.**
The complete repair flow works on three bundled Python repositories. Offline mode
uses transparent deterministic repairs; optional model mode uses an actual tool loop
and Docker. GitHub webhook intake is implemented; remote checkout and pull-request
creation are intentionally not advertised as working features.

## Run locally

Requirements: Python 3.12+ (including `venv`) and Node.js 22+ with npm.

```bash
./scripts/setup.sh
./scripts/start.sh
```

Open [the dashboard](http://127.0.0.1:8000), click **Run demo**, and choose a regression.
No API key or Docker installation is needed for demo mode. API documentation is at
[/docs](http://127.0.0.1:8000/docs). The server binds to localhost.

The setup script creates `.venv`, installs backend dependencies, and builds the
frontend. The start script serves the compiled frontend and API from one origin.
Set `PORT=8001` to use a different local port. Stop with Ctrl+C; start again to
verify that investigation history persists in `data/`.

## What works

- Responsive React/TypeScript dashboard with real API polling and investigation details.
- SQLite WAL queue, transactional job claims, persisted events and results, cancellation,
  retry as a new investigation, and recovery of interrupted work after restart.
- Three reproducible regressions: dropped customer discount, free-shipping boundary,
  and pagination off-by-one. Every run executes the actual failing and repaired tests.
- Unified patch download and before/after test logs. Tests are immutable; fixtures
  reset for every run. Generated patches require human review.
- Optional Anthropic tool-using agent with constrained file tools and execution budgets.
- Docker-only execution for model-authored source; no automatic host fallback or image pull.
- HMAC-SHA256 GitHub webhook verification and durable delivery deduplication.
- Backend regression tests, frontend type checking/build, CI workflow, and a live API
  evaluation script that writes measured results.

## Try the full flow

1. Start a discount investigation in **Offline demo** mode.
2. Watch the worker reproduce `10000 != 9000`, inspect `orders.py`, and prepare a patch.
3. Inspect the execution trace and complete before/after test output.
4. Download the unified diff. The dashboard reports success only after verification.
5. Try shipping and pagination, cancel a running investigation, or retry a terminal one.

The displayed fixture commit is a content identifier for the bundled source and tests,
not a commit fetched from GitHub. No synthetic successful runs are seeded into the database.

## Enable the actual model agent

Copy `.env.example` to `.env` and set `ANTHROPIC_API_KEY` and `ANTHROPIC_MODEL` to a
model available in your Anthropic account. Start Docker and prepare the sandbox image:

```bash
docker pull python:3.12-slim
./scripts/start.sh
```

The model selects tools to read/search files, inspect the diff, perform an exact source
replacement, and run tests. It does not receive the known demo repair. Final verification
is performed by the worker independently of the model's completion message.

The container has no network, a read-only workspace/root filesystem, no Linux
capabilities, an unprivileged user, and CPU/memory/PID/time/output limits. The provider
key stays in the API process and is never passed into the test container. Source/test
content is sent to the model provider in model mode. Model requests may incur charges.
Docker is a practical local boundary, not a hardened public multi-tenant sandbox.

## GitHub integration status

Set `GITHUB_WEBHOOK_SECRET` and configure a GitHub webhook for `workflow_run` events
at `/api/webhooks/github` through a deployment or tunnel you control. Deliveries must
include `X-Hub-Signature-256`, `X-GitHub-Delivery`, and `X-GitHub-Event`.

Signature-verified completed failed workflows appear as **blocked** investigations
with their repository and commit metadata. Repeated delivery IDs do not create duplicate
records. Successful/unrelated events are ignored. **External source checkout, GitHub log
download, dependency installation, and PR creation are not implemented.** This explicit
boundary keeps incoming webhooks from executing arbitrary code on your computer.

## Development and checks

For hot reload, run the API in one terminal and Vite in another:

```bash
.venv/bin/python -m uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000
cd frontend
npm run dev
```

Vite proxies `/api` to port 8000. Run the project checks and a live three-scenario evaluation:

```bash
./scripts/check.sh
python3 scripts/evaluate.py
```

The evaluation requires the app to be running. It stores `artifacts/evaluation.json`.
Use `--mode model` to measure the actual model loop or `--repetitions 3` for repeated
runs. Offline success measures workflow correctness on known fixtures, **not** AI repair
accuracy. `backend/requirements.lock` records the environment used for verification;
`requirements.txt` gives compatible dependency ranges.

## Architecture and next steps

See [architecture](docs/architecture.md) for state transitions, execution boundaries,
tradeoffs, and a concrete path to a multi-worker service. See [the API contract](backend/API.md)
for endpoint details. This version deliberately runs a **single API process** with one worker.
Do not deploy it publicly as-is: authentication, tenancy, quota enforcement, remote execution,
and distributed worker leases remain future work.

For a resume, describe the implementation and measured results honestly. Start with:

> Built a CI investigation workbench with a persistent job queue, cancellation/recovery,
> Docker-isolated model tools, and a React dashboard for reviewing test-verified patches.

Add repair accuracy, throughput, and latency only after measuring them on a representative
dataset. The bundled three-fixture baseline is a development harness, not a production scale benchmark.

The implementation was verified locally with **44 backend tests**, a successful
TypeScript/Vite production build, and all **3/3** fixture repairs through the live
HTTP API. The offline evaluation averaged approximately **3.2 seconds** per run on
the development machine with the default display delay. This is not a throughput
benchmark. The provider protocol was tested with scripted responses; live paid
model calls and Docker execution require your credentials/runtime and were not
performed in the development environment.

MIT licensed.
