# TraceCI API

Run `./scripts/start.sh` and open [interactive API documentation](http://127.0.0.1:8000/docs). Requests and responses are JSON except for redirects, event streams and patch downloads.

## Session

| Method and path | Behavior |
| --- | --- |
| GET /api/auth/session | Reports whether OAuth is enabled and the current login |
| GET /api/auth/login | Begins GitHub authorization with S256 PKCE and browser-bound state |
| GET /api/auth/callback | Exchanges a single-use code and checks the configured owner |
| POST /api/auth/logout | Invalidates the server session and clears its cookie |

When OAuth is enabled, all other API paths require the session cookie except the signed webhook. Browser POST requests must originate from TRACE_ORIGIN. Sessions expire after eight hours. Use the built dashboard on the same origin.

## Investigations

| Method and path | Behavior |
| --- | --- |
| GET /api/health | Database, queue, worker heartbeat, model and Docker readiness, webhook and repository settings |
| GET /api/scenarios | Reviewed Python regression definitions without known fixes |
| POST /api/investigations | Queue a manual task, e.g. `{"scenario":"discount","mode":"demo"}` |
| GET /api/investigations | Latest 100 summaries with review status. Fetch details for patch and test output |
| GET /api/investigations/{id} | Task details, chronological events, before/after output and metrics |
| GET /api/investigations/{id}/events?after=0 | Stream incremental updates and log entries over SSE |
| POST /api/investigations/{id}/cancel | Cancel queued or running work |
| POST /api/investigations/{id}/retry | Create a distinct run for a completed manual task |
| POST /api/investigations/{id}/review | Record a final decision on a verified candidate |
| GET /api/investigations/{id}/patch | Download an approved, digest-matched patch |

Manual scenarios are discount, shipping and pagination. Modes are demo and model. Jobs progress from queued to running and finish as succeeded, failed or cancelled. A blocked notification uses status failed and phase blocked. A candidate diff can exist before verification. Check status and tests before applying any patch. Capacity is 30 active tasks. A full queue returns HTTP 429.

### Patch review

A successful run with a patch exposes `patch_sha256`, `review_status` and `review` in its detail response. Submit `{"decision":"approved","sha256":"<patch_sha256>","comment":"Checked the boundary cases."}` or use `"rejected"` with a nonempty reason. Notes are limited to 1,000 characters. The server records the owner login or `Local owner`, a UTC timestamp and the exact patch digest.

An identical submission returns the recorded result. A conflicting decision, stale digest or unverified run returns HTTP 409. Rejection does not change the original test outcome. The diff remains visible, but only the approved version is downloadable.

### Streaming

Use an EventSource with the same session cookie as the REST client. Pass the last received event ID as `after`. On reconnect, the `Last-Event-ID` header takes precedence. IDs are global, ordered and may have gaps. Each `trace` frame carries a JSON object with an `events` array of new records. The first frame includes current run fields. Merge subsequent field changes and append new events by ID. A final `done` frame ends the stream. Close the EventSource to stop automatic reconnection. Idle streams emit a comment every ten seconds.

## Public repositories

| Method and path | Behavior |
| --- | --- |
| GET /api/github/runs?repo=owner/name | Latest 30 completed workflows |
| GET /api/github/runs/{run_id}?repo=owner/name | Failed jobs from the selected attempt, first failed log excerpt, file paths |
| POST /api/github/preview | Return the selected module and tests after validating the commit and file policy |
| POST /api/github/repair | With explicit consent, queue a Docker-only model investigation |
| POST /api/webhooks/github | Verify HMAC-SHA256 over the raw request and atomically deduplicate X-GitHub-Delivery |

Preview takes `repo`, numeric `run_id`, full `sha`, `source` and `tests`. Repair requires the same fields plus `"consent":true` and a server allowlist match. Both requests resolve the workflow and check its immutable Git tree. Preview never executes a file. Webhooks accept up to 1 MB and record completed workflow failures or timeouts for human review.

## Evaluations

- `POST /api/evaluations` queues an entire batch atomically. Submit `{"mode":"demo"}` for the offline baseline. A paid batch requires `{"mode":"model","confirm_cost":true}`.
- `GET /api/evaluations` returns the twelve latest batches.
- `GET /api/evaluations/{batch}` returns progress, timing, model, token totals and trial IDs. Follow the investigation ID for detailed results.

The heldout field is null before the extra suite runs, 0 for failed verification and 1 for passed verification. The verified rate stays null until all trials terminate. Missing usage is unknown. No endpoint creates a remote pull request or pushes a patch.
