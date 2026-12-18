# TraceCI

[![CI](https://github.com/dshi23/TraceCI/actions/workflows/ci.yml/badge.svg)](https://github.com/dshi23/TraceCI/actions/workflows/ci.yml)

TraceCI is a local workspace for investigating GitHub Actions failures and reviewing small Python fixes. Follow execution over a live event stream, compare test output and decide whether to approve the patch for download. A separate evaluation page checks whether a repair survives edge cases withheld from the agent.

![Reviewing a discount regression in the offline baseline](docs/patch-review.png)

## Run locally

Use Python 3.12+, Node.js 22+ and npm on Linux or macOS. The first setup installs dependencies and builds the React dashboard.

```bash
git clone https://github.com/dshi23/TraceCI.git
cd TraceCI
./scripts/setup.sh
./scripts/start.sh
```

Visit [the dashboard](http://127.0.0.1:8000). Keep one API process running on loopback. Use `PORT=8001 ./scripts/start.sh` if needed. The worker stores local history in `data/`.

- **No key or Docker** — Select **Run demo investigation** to reproduce an order-total failure. Review the patch and compare the failing and passing test logs. Demo mode uses a known replacement and executes real tests on the bundled files.
- **Public GitHub inspection** — Open **GitHub**, enter `owner/repository`, then select a failed or timed-out workflow. The app shows the latest 30 completed runs, failed steps, a bounded log excerpt when available and eligible Python files at that commit. Anonymous GitHub API requests can be rate-limited or denied log access.
- **Repair quality** — Select **Evaluations → Offline baseline → Run evaluation**. Open a result to inspect its tests or use **Report** to save JSON.

## Review a patch

1. Open **Investigations** and select **Awaiting review**. The **Verified** badge reports the test outcome independently of your review decision.
2. Compare **Test output** with the code in **Patch**. Approve the diff to enable copying and downloading, or explain the problem in a note and select **Reject**.
3. Check **Activity** for the reviewer, timestamp, note and SHA-256 digest. A decision is final for that investigation. Start another run for a fresh candidate.

The diff stays visible for inspection in every state. Approval gates the download endpoint. It never applies the patch, pushes a branch or opens a pull request. With OAuth off, reviews are attributed to the local owner.

## Local persistence

By default the API uses SQLite in `data/traceci.db`. To use PostgreSQL, set `TRACE_DATABASE_URL` in `.env` to the URL of a dedicated database, then restart. The database user needs permission to create tables and indexes. Switching stores starts a separate history. Unset the URL to reopen the original SQLite history. Finish active jobs before switching.

Run the PostgreSQL integration tests by setting `TRACE_TEST_DATABASE_URL` to a disposable local database. Each test creates and removes its own schema.

### Optional Redis workers

For a separate execution process, run local PostgreSQL and Redis instances and set these values in `.env`. Replace the example connection details with your own. Use a unique queue name for each database.

```dotenv
TRACE_DATABASE_URL=postgresql://user:password@127.0.0.1:5432/traceci
TRACE_REDIS_URL=redis://127.0.0.1:6379/0
TRACE_QUEUE_NAME=traceci
```

Run `./scripts/start.sh` in one terminal and `./scripts/worker.sh` in another. Check **Configuration** for PostgreSQL, Redis and a connected worker. More worker processes can consume the same queue. Keep the same model, trusted repositories, database and Redis settings across processes. Use direct PostgreSQL connections for session locks. Keep the API and databases on loopback.

Only investigation IDs enter the Redis queue. The API reconciles missed deliveries every four seconds. Jobs stay queued while workers or Redis are offline. An interrupted job may repeat billable calls during recovery. To return to embedded mode, finish active work, stop all workers, unset `TRACE_REDIS_URL` and restart the API.

Set both `TRACE_TEST_DATABASE_URL` and `TRACE_TEST_REDIS_URL` for the integration tests. Tests use a random PostgreSQL schema and queue namespace. GitHub Actions runs both services for each build.

## Enable a model

Create a local configuration if you have not already done so.

```bash
test -f .env || cp .env.example .env
chmod 600 .env
docker pull python:3.12-slim
```

Set the selected provider in `.env` and restart the server. For example, use the following settings with your own key.

```dotenv
TRACE_PROVIDER=deepseek
DEEPSEEK_MODEL=deepseek-flash
DEEPSEEK_API_KEY=
```

| Provider | Key variable | Model variable | Integration |
| --- | --- | --- | --- |
| deepseek | DEEPSEEK_API_KEY | DEEPSEEK_MODEL | [Chat Completions tools](https://api-docs.deepseek.com/guides/tool_calls/) |
| openai | OPENAI_API_KEY | OPENAI_MODEL | [Responses function calling](https://developers.openai.com/api/docs/guides/function-calling/) |
| anthropic | ANTHROPIC_API_KEY | ANTHROPIC_MODEL | Messages tools |

With an empty `TRACE_PROVIDER`, a single configured key selects its matching provider. If multiple keys are present, choose one explicitly. Docker must be running with the configured image already present. **Configuration** checks local readiness only. The first actual provider request checks model and account access.

Model jobs can incur charges. They send selected source, tests, tool results and test output to the configured provider. The worker uses up to 10 model turns and 24 tool calls per task. The dashboard never needs a provider key. Keep real credentials out of Git, screenshots and issue reports.

## GitHub sign-in and notifications

OAuth is optional for a single local user. Create a [GitHub OAuth app](https://github.com/settings/developers) with the homepage and callback below. Use your own numeric account ID, obtainable with `gh api user --jq .id`.

```dotenv
TRACE_ORIGIN=http://127.0.0.1:8000
GITHUB_CLIENT_ID=
GITHUB_CLIENT_SECRET=
GITHUB_OWNER_ID=
```

Set the callback to `http://127.0.0.1:8000/api/auth/callback`. Use the same hostname and port for sign-in. Set all three GitHub fields together. The app checks the account ID before creating an eight-hour session. Sign-out and server restarts invalidate local sessions. See [GitHub OAuth authorization](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps).

To receive notifications, expose only `POST /api/webhooks/github` through an HTTPS relay and configure a JSON webhook for **Workflow runs** with a matching `GITHUB_WEBHOOK_SECRET`. Failed and timed-out runs appear as **Blocked** until reviewed. Delivery IDs are deduplicated. A webhook alone can never authorize code execution or model charges.

### Repair a public repository failure

1. Add a trusted public repository to `TRACE_REPAIR_REPOS=owner/repository` and restart. Separate additional names with commas. The default list is empty.
2. Select a failed workflow under **GitHub** or open a signed notification. Inspect the commit and failed steps.
3. Select one self-contained Python module and one matching `test*.py` unittest file. Review both files before granting permission. Only approve commits you trust, including changes from contributors.
4. Start the model repair. The worker reproduces the failure in Docker, lets the model edit only the module and independently verifies the resulting patch. Inspect the diff in **Patch** and record a decision.

The worker stages two regular UTF-8 blobs up to 24 KB each side by side. Tests must import the module by basename. The module must pass the [function-only source policy](backend/app/source_policy.py). The patch retains the original module path. No dependency installation, arbitrary build scripts, private repositories, automatic pull requests or merges are supported. A passing result covers the selected tests only.

## Evaluation

Each batch runs three regressions and introduces **27 withheld cases** only after the original suite passes. These include eight discount percentages, twelve shipping and pickup combinations, and seven pagination sizes. The small public suite measures behavior on these tasks. It cannot establish a general AI success rate.

Use **Evaluations** for signed-in sessions. With OAuth disabled, the CLI can evaluate a running instance.

```bash
python3 scripts/evaluate.py
# Optional paid run, one batch of three tasks
python3 scripts/evaluate.py --mode model --confirm-cost
```

Reports include completion status, verified repairs, holdout failures, per-task latency, tool counts and provider-reported token usage where available. P95 uses the nearest rank, which is the slowest observation in a three-task batch. An offline run tests the execution path, while a model run measures generated patches on the fixed suite. The CLI writes to `artifacts/` and exits nonzero if any task fails.

## Development

```bash
./scripts/check.sh
# Optional real Docker runner with scripted provider responses
TRACE_TEST_DOCKER=1 .venv/bin/python -m pytest -q backend/tests
```

Follow [the API contract](backend/API.md) and [architecture notes](docs/architecture.md) for queue semantics, recovery and security boundaries. This single-owner application is intended for local use. Do not expose the full API to the public internet. Local job history can include code and model output.

[MIT license](LICENSE)
