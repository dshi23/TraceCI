# Architecture

```text
Browser (React / TypeScript)
         │ REST + polling
         ▼
FastAPI ───────────────► SQLite WAL
  │                       │ investigations, events, deliveries
  │ lifecycle             │ transactional claim
  ▼                       ▼
Single background worker / immutable scenario workspace
  ├─ Offline: reviewed deterministic repair + real host unittest execution
  └─ Model: provider tool loop ──► constrained read/search/edit tools
                                 └─► restricted Docker test runner
         │
         ▼
Stored diagnosis + diff + before/after logs + execution metrics
```

## Job semantics

`queued → running → succeeded | failed | cancelled`

Phases add detail: checkout, reproduce, investigate, patch, verify, complete.
A cancelled queued job is never claimed. A running cancellation is checked between
steps and while test processes execute. Terminal updates do not overwrite a cancellation.
Retry creates a new investigation rather than rewriting the previous record.

On startup, interrupted running investigations return to the queue. Execution starts
from a fresh copy of the original source/tests. This is **at-least-once execution**;
it is not instruction-level checkpointing and may repeat provider calls after a crash.
History and partial evidence remain visible. Provider billing is not exactly-once.

SQLite uses a separate connection per operation and a write transaction to claim work.
This version has one worker thread in one API process. Starting multiple API processes
would make startup recovery interfere with live work, so it is unsupported.

## What counts as a repair

The original suite must fail with a recognizable unittest failure, source must change,
and an independent final suite execution must return a successful unittest summary.
The worker stores both outputs and a unified diff. Tests cannot be edited using agent tools.
A green existing suite is evidence of regression recovery; it does not establish complete
business correctness or generalize to hidden requirements.

## Boundaries

- Manual API input selects an allowlisted fixture, never an arbitrary filesystem path or shell command.
- Offline repairs operate only on reviewed bundled programs and never include model output.
- Model edits are confined to the fixture source. Test execution always requires Docker.
- Containers have a read-only fixture mount, no credentials/socket mount, no network,
  an unprivileged user, dropped capabilities, and resource limits.
- Cancellation/timeouts kill the subprocess group and explicitly remove named containers.
- Provider errors and failed tests remain failed investigations, never fabricated successful fixes.
- Webhook verification uses the exact request bytes and constant-time HMAC comparison.
  Delivery ID deduplication and the resulting record are written in one transaction.
- API is local and unauthenticated. No remote code is fetched or automatically executed.

## Decisions

**SQLite instead of Redis/Postgres:** a zero-service local setup makes the project easy
to run and test. The job-store interface keeps a future migration small. SQLite's
single-writer limit and the in-process lifecycle are explicit constraints.

**Polling instead of streaming:** persistent events are the source of truth; browser
reconnects naturally recover history. Polling is sufficient at local scale. SSE can
later add incremental delivery with a last-event cursor.

**One agent instead of multiple roles:** the tool loop already supports inspection,
repair, and validation. Independent deterministic verification is more useful here
than adding more model calls without measured benefit.

## Path to production

1. Authenticate users; enforce repository ownership, tenant isolation, per-user quotas,
   request size/rate limits, audit retention, and encrypted secret storage.
2. Add a GitHub App with narrow permissions, immutable SHA checkout, bounded log/artifact
   downloads, and repository allowlists. Reject untrusted redirects and archive traversal.
3. Run execution on dedicated ephemeral workers. Add vetted dependency images and separate
   controlled dependency acquisition from network-isolated code execution. Avoid putting a
   Docker socket in the public-facing API container.
4. Replace startup recovery with renewable worker leases and heartbeats in Postgres.
   Split the API and worker, add bounded concurrency/backpressure, and protect external
   side effects with idempotency keys. Budget retries and model token usage.
5. Add a representative evaluation corpus with held-out tests and baseline comparisons.
   Measure correctness, cost per verified fix, false-success rate, p95 queue delay, crash
   recovery, and cancellation latency. Distinguish real model traffic from mocked load tests.
6. Create draft PRs only on user request after final verification. Persist the remote PR ID
   transactionally so retries reconcile an existing PR instead of creating duplicates.

These are future engineering tasks, not claims about the current application.
