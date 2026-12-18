# Architecture

```text
Browser (React / TypeScript)
         │ REST + SSE
         ▼
FastAPI ───────────────► SQLite WAL or PostgreSQL
  │                       │ investigations, events, deliveries
  │ lifecycle             │ transactional claim
  ▼                       ▼
Embedded worker or Redis consumers / temporary workspace from bundled case or approved Git blobs
  ├─ Offline: reviewed deterministic repair + real host unittest execution
  └─ Model: provider tool loop ──► constrained read/search/edit tools
                                 └─► restricted Docker test runner
         │
         ▼
Stored diagnosis + diff + before/after logs + execution metrics
         │
         ▼
Human review of a verified patch → approved download or documented rejection
```

## Data flow

GitHub OAuth is optional. A configured instance admits one numeric GitHub account ID. A browser-bound, ten-minute state and S256 PKCE verifier protect the callback. A random HttpOnly cookie points to an eight-hour in-memory session. The browser never receives the GitHub token. Access logs are disabled by the start script to avoid logging callback codes.

The public repository browser reads the workflow attempt, failed steps, a bounded excerpt from the first failed job log and the Git tree. It strips common credential patterns from the excerpt. Treat logs as sensitive even after this filter. It does not send the remote log to the model. Instead, the model sees the local reproduction output. The client follows only a bounded log download from recognized storage domains and drops GitHub authorization on that request.

A signed webhook creates a blocked record. Repair requires separate user approval, a trusted repository allowlist match and a fresh check of the GitHub run and SHA. Store the two selected files in the same transaction as their queue entry. Reconstruct the workspace from the saved snapshot after a restart.

## Job semantics

`queued → running → succeeded | failed | cancelled`

Phases add detail: checkout, reproduce, investigate, patch, verify, complete.
A cancelled queued job is never claimed. A running cancellation is checked between
steps and while test processes execute. Terminal updates do not overwrite a cancellation.
Retry creates a new investigation rather than rewriting the previous record.

On embedded startup or external worker recovery, interrupted running investigations return to the queue. Execution starts
from a fresh copy of the original source/tests. This is **at-least-once execution**;
it is not instruction-level checkpointing and may repeat provider calls after a crash.
History and partial evidence remain visible. Provider billing is not exactly-once.

Each operation opens a separate connection. Short write transactions use SQLite BEGIN IMMEDIATE or a PostgreSQL transaction advisory lock to serialize queue admission, claims and webhook deduplication.
The default embedded mode supports one worker thread in one API process. Keep one API process for the in-memory OAuth sessions in both modes.

With PostgreSQL and Redis configured, a dispatcher publishes pending IDs in a Redis sorted set scored by creation time. It wakes on submission and reconciles every four seconds. Workers use BZPOPMIN, acquire a per-job PostgreSQL session lock, then claim the matching queued row. Duplicate deliveries and cancelled jobs cannot start a new attempt. Recovery skips locked jobs. The worker uses the lock connection for all writes, so a disconnected attempt cannot write over a replacement. Each attempt has its own working directory. Heartbeats expire after 15 seconds and inform the dashboard only. They never authorize recovery.

## What counts as a repair

The original suite must fail with a recognizable unittest failure, source must change,
and an independent final suite execution must return a successful unittest summary.
Evaluations additionally introduce held-out tests after the provider finishes editing. A failed holdout marks the job failed even when the visible suite passed. The worker stores test output and a unified diff. Tests cannot be edited using agent tools.
A green existing suite is evidence of regression recovery; it does not establish complete
business correctness or generalize to hidden requirements.

## Review boundary

Verification and review are separate. A verified diff starts pending. The server checks its SHA-256 digest, records one final decision per run and appends the audit event in the same transaction. Exact retries are idempotent. Concurrent conflicting submissions receive HTTP 409. Approval unlocks export of the matching bytes. The underlying diff is already visible to the reviewer. An approval never triggers a repository write.

## Boundaries

- Manual API input selects an allowlisted fixture, never an arbitrary filesystem path or shell command.
- Offline repairs operate only on reviewed bundled programs and never include model output.
- Model edits are confined to the selected module. Model and repository tests always require Docker.
- Containers have a read-only fixture mount, no credentials/socket mount, no network,
  an unprivileged user, dropped capabilities, and resource limits.
- Cancellation/timeouts kill the subprocess group and explicitly remove named containers.
- Provider errors and failed tests remain failed investigations, never fabricated successful fixes.
- Webhook verification uses the exact request bytes and constant-time HMAC comparison.
  Delivery ID deduplication and the resulting record are written in one transaction.
- Default local mode is unauthenticated. Enable owner login before using a non-local origin. A single workspace cannot isolate tenants. Never authorize unfamiliar code merely because it belongs to an allowlisted repository.

## Decisions

**Storage.** SQLite keeps the local demo self-contained. An optional PostgreSQL database shares the same investigation, evaluation, event and webhook schema.

**Live traces.** The selected run streams ordered log records over SSE. The API checks the persisted update timestamp every 250 ms while connected and reads only events beyond the cursor. Final state and its last event commit together. The browser can resume from the last ID and falls back to REST if streaming fails. The dashboard list still refreshes every 2.5 seconds.

**One agent instead of multiple roles:** the tool loop already supports inspection,
repair, and validation. Independent deterministic verification is more useful here
than adding more model calls without measured benefit.

## Path to production

1. Extend owner login to enforce repository ownership, tenant isolation, per-user quotas,
   request size/rate limits, audit retention, and encrypted secret storage.
2. Extend public read access to GitHub App installations with per-repository permissions and isolated multi-file workspaces.
3. Run execution on dedicated ephemeral workers. Add vetted dependency images and separate
   controlled dependency acquisition from network-isolated code execution. Avoid putting a
   Docker socket in the public-facing API container.
4. Add per-owner scheduling limits and protect external side effects with idempotency keys. Budget retries and model token usage.
5. Add a representative evaluation corpus with held-out tests and baseline comparisons.
   Measure correctness, cost per verified fix, false-success rate, p95 queue delay, crash
   recovery, and cancellation latency. Distinguish real model traffic from mocked load tests.
6. Create draft PRs only on user request after final verification. Persist the remote PR ID
   transactionally so retries reconcile an existing PR instead of creating duplicates.

These are future engineering tasks, not claims about the current application.
