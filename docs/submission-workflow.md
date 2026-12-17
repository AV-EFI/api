# Submission Workflow

The submission API accepts AVefi records over HTTP, stores them as durable
jobs in PostgreSQL, and processes them asynchronously against the Handle/PID
service. A client receives an opaque token immediately and uses it to poll
status and read the processing journal.

This document is both a contract for API consumers and an operating guide for
maintainers. It describes the implemented behaviour, not a roadmap.

## Contents

- [Consumer guide](#consumer-guide)
  - [Authentication](#authentication)
  - [Create a submission](#create-a-submission)
  - [Validate without queueing](#validate-without-queueing)
  - [Normalisation](#normalisation)
  - [Validation and rejected requests](#validation-and-rejected-requests)
  - [Read submission status](#read-submission-status)
  - [Read the journal](#read-the-journal)
  - [Status codes](#status-codes)
  - [Limits, queueing, and chunking](#limits-queueing-and-chunking)
  - [Retention and expiry](#retention-and-expiry)
- [Maintainer guide](#maintainer-guide)
  - [Components](#components)
  - [Persistence model](#persistence-model)
  - [Job lifecycle](#job-lifecycle)
  - [Failure handling](#failure-handling)
  - [PID safety](#pid-safety)
  - [Configuration](#configuration)
  - [Deployment and operations](#deployment-and-operations)
  - [Security and privacy](#security-and-privacy)
  - [Testing and CI](#testing-and-ci)
  - [Remote Handle record lifecycle](#remote-handle-record-lifecycle)

## Consumer guide

### Authentication

Create, status and journal endpoints use HTTP Basic Auth. The validation
endpoint is public and needs no credentials.

1. The username must match the `handle.keyword` of exactly one issuer record
   in the configured Elasticsearch primary index.
2. The password is sent to the Handle service in one authentication `GET`.
   It is not stored on the job and is not passed to the worker.
3. The provider handle, PID prefix, issuer name, and ISIL identifier are
   derived from the Elasticsearch issuer record and stored as an immutable
   snapshot on the job.

Status and journal reads authenticate the same way. The token alone is not
sufficient: the authenticated principal must match the principal that created
the submission. Possession of a token without matching credentials returns
`401`.

The server also requires configured worker credentials for the derived prefix
before it accepts a submission. If those credentials are missing or incomplete,
submission returns `503`. Status and journal reads do not depend on server-side
worker credentials. Validation does not check them either.

Expected failures map as follows:

| Condition | Response |
|---|---|
| Missing or malformed Basic Auth | `401` with `WWW-Authenticate: Basic` |
| Unknown issuer principal or bad Handle credentials | `401` with `WWW-Authenticate: Basic` |
| Elasticsearch/Handle unavailable, or duplicate/incomplete issuer data | `503` |
| Unexpected authentication failure | `500` |

### Create a submission

```http
POST /rest/v1/submissions
Authorization: Basic ...
Content-Type: application/json
```

The body is either one AVefi moving-image record object or a JSON array of
records. A successful request returns `202 Accepted`:

```json
{
  "token": "submission-token-example",
  "status": "queued",
  "status_url": "/rest/v1/submissions/submission-token-example",
  "normalisation_count": 0,
  "normalisations": []
}
```

The `202` response means the job has been durably queued. Processing happens
asynchronously; use `status_url` or the journal endpoint to follow progress.

Intake performs these steps in order:

1. Check the body size.
2. Check the raw record count before normalisation.
3. Normalise the document.
4. Validate the normalised document with the packaged AVefi rules.
5. Enforce the per-provider queue quota.
6. Insert the job as `queued`, notify the worker, and commit.

A body or record list that exceeds a hard limit is rejected before expensive
normalisation or validation work.

### Validate without queueing

```http
POST /rest/v1/submissions/validate
Content-Type: application/json
```

The body is the same record object or array as a submission. The endpoint
performs the same size checks, normalisation and AVefi validation, but it does
not queue a job, does not touch PostgreSQL, and needs no credentials. A valid
body returns `200`:

```json
{
  "record_count": 3,
  "normalisation_count": 0,
  "normalisations": [],
  "validator": {
    "package": "0.8.0",
    "source": "package:avefi_schema/model.schema.json",
    "id": "https://www.av-efi.net/av-efi-schema/model",
    "version": "3.0",
    "metamodel_version": "1.12.0",
    "sha256": "...",
    "report_contract": "2.0"
  }
}
```

A rejected body returns `413` or `422` with the same envelopes as a rejected
submission. `200` means the body passed. Use this
endpoint to check a chunk before submitting it, or to inspect normalisations
without creating a job.

### Normalisation

Every accepted payload is normalised, even when the submitted document is
already valid. Normalisation rewrites only values that fail a schema pattern
and can be repaired unambiguously, for example `PT22M24S` to `PT00H22M24S`.
It never adds, removes, or reorders records.

The stored payload is the normalised document, serialised as canonical JSON:
compact, sorted keys, and raw UTF-8 rather than escaped non-ASCII.
`normalisation_count` records how many values changed, and `normalisations`
lists them:

```json
{
  "record": "WorkVariant.w1",
  "pointer": "/same_as/0/id",
  "before": "https://www.wikidata.org/entity/Q42",
  "after": "Q42",
  "rule": "wikidata-id"
}
```

`normalisations` is empty when nothing changed. Individual rewrites are
reported only in the `202` response; later status and journal reads describe
processing results, not intake rewrites.

`avefi:LocalResource.id` and `has_source_key` are deliberately excluded from
normalisation. Clients use the submitted values to match a created PID to its
source record, so a non-conforming value is reported as invalid instead of
being rewritten. All other values that already conform are left untouched.

### Validation and rejected requests

Accepted records are checked with the packaged `avefi_schema[fast]` validator.
The rules cover:

- JSON Schema conformance;
- field length limits;
- required and duplicate identifiers;
- unresolved local references;
- dangling records;
- the placeholder issuer;
- Removed items without a PID;
- directed reference cycles.

The validator and schema identity is reported as `validator` in the envelopes
below and is available separately from the public
`GET /rest/v1/validation` endpoint.

A chunk is accepted or rejected whole. There is no partial acceptance at
intake, and the worker does not revalidate an accepted payload.

A rejected submission returns `422` with a flat envelope:

```json
{
  "detail": "Submission contains invalid AVefi records",
  "invalid": 2,
  "dependants": 1,
  "truncated": false,
  "validator": {
    "package": "0.8.0",
    "source": "package:avefi_schema/model.schema.json",
    "id": "https://www.av-efi.net/av-efi-schema/model",
    "version": "3.0",
    "metamodel_version": "1.12.0",
    "sha256": "...",
    "report_contract": "2.0"
  },
  "diagnostics": [
    {
      "code": "reference.cycle",
      "severity": "error",
      "record": "WorkVariant.w1",
      "pointer": "/is_part_of",
      "params": {
        "members": ["WorkVariant.w1"],
        "relations": ["is_part_of"]
      },
      "message": "..."
    }
  ]
}
```

`invalid` is the number of records that failed their own checks, and
`dependants` counts records removed only because a record they refer to was
rejected. `diagnostics` is capped by `SUBMISSION_VALIDATION_MAX_DIAGNOSTICS`;
`truncated` reports whether findings were dropped.

Requests rejected before validation use the same envelope with `invalid: 0`,
`dependants: 0`, `truncated: false`, and empty `diagnostics`, so clients only
need one error shape. Malformed JSON and a record count above
`SUBMISSION_MAX_RECORDS` supply their own `detail` string. A record the loader
cannot parse is reported in the validation envelope as a `record.unparseable`
diagnostic, and the chunk is rejected as a whole.

### Read submission status

```http
GET /rest/v1/submissions/{token}
Authorization: Basic ...
```

The response is a compact summary, not the full journal:

```json
{
  "token": "submission-token-example",
  "status": "running",
  "record_count": 3,
  "completed_operations": 1,
  "failed_operations": 0,
  "created_at": 1730000000,
  "started_at": 1730000005,
  "finished_at": null,
  "updated_at": 1730000010,
  "failure_code": null,
  "failure_message": null
}
```

`status` is one of `queued`, `running`, `succeeded`, or `failed`. Timestamps
are Unix seconds in UTC. `started_at` is set on the first claim and
`finished_at` on a terminal state. `completed_operations` and
`failed_operations` are derived from journal entries.

For a terminal failure, `failure_code` and `failure_message` contain sanitized
details. They are `null` for queued, running, and successful jobs.

Status requests return `404` for an unknown token and `401` when the
authenticated principal differs from the job's submitter.

### Read the journal

```http
GET /rest/v1/submissions/{token}/journal?after=0&limit=500
Authorization: Basic ...
```

The journal is append-only and ordered by a monotonic `sequence` per job:

```json
{
  "entries": [
    {
      "sequence": 1,
      "outcome": "succeeded",
      "action": "CREATE",
      "pid": "21.11155/0123456789ABCDEF",
      "local_id": "w1",
      "record_type": "WorkVariant",
      "error_code": null,
      "error_message": null,
      "created_at": 1730000010
    }
  ],
  "next_after": null
}
```

- `after` is the last sequence the client has already seen. Only entries with
  a larger sequence are returned.
- `limit` is clamped to between `1` and `SUBMISSION_JOURNAL_PAGE_SIZE`.
- `next_after` is the last returned sequence when the page is full, and
  `null` when there are no more entries to fetch.
- `outcome` is `succeeded` or `failed`.
- Successful entries normally include `action`, `pid`, `local_id`, and
  `record_type`.
- Failed entries include sanitized `error_code` and `error_message`.

The journal preserves the partial result of a failed submission. It is also
the source of the operation counts in the status response. An expired or
unknown token returns `404`; a token belonging to another principal returns
`401`.

### Status codes

| Code | Meaning |
|---|---|
| `200` | Validation-only request accepted the body |
| `202` | Submission accepted and queued |
| `401` | Missing/bad Basic Auth, unknown principal, invalid Handle credentials, or status request from a different principal (create, status and journal only) |
| `404` | Unknown or expired submission token |
| `409` | Provider queue quota exceeded |
| `413` | Request body exceeds `SUBMISSION_MAX_BODY_BYTES` |
| `422` | Malformed JSON, invalid AVefi records, or record count above `SUBMISSION_MAX_RECORDS` |
| `500` | Unexpected internal application failure |
| `503` | Elasticsearch/Handle unavailable, duplicate or incomplete issuer data, or missing server credentials for the prefix (create only) |

### Limits, queueing, and chunking

| Setting | Default |
|---|---|
| `SUBMISSION_MAX_BODY_BYTES` | 10 MiB |
| `SUBMISSION_MAX_RECORDS` | 2000 |
| `SUBMISSION_MAX_QUEUED_JOBS_PER_PROVIDER` | 100 |
| `SUBMISSION_MAX_QUEUED_BYTES_PER_PROVIDER` | 500 MiB |
| `SUBMISSION_JOURNAL_PAGE_SIZE` | 500 |

Recommended client target: up to 500 records or 5 MiB per request. Server
hard limits are 2000 records or 10 MiB uncompressed.

Each request must be a complete, internally resolvable chunk. Split large
imports into independent chunks; a five-digit-record import is a sequence of
queued submissions.

For one provider:

- multiple queued jobs are allowed;
- exactly one job may be running at a time;
- queued jobs are claimed oldest-first, so processing stays FIFO.

The queue quota applies to `queued` jobs only. Exceeding either the queued-job
count or the queued-byte limit returns `409`. A client receiving `409` should
wait for queued work to drain before retrying.

Clients should:

- treat the token as a receipt, not as authorization;
- poll status with the same credentials used to submit;
- follow `next_after` until it is `null` to read the complete journal;
- retry transport-level failures with backoff, but do not resubmit a chunk
  while an earlier submission for the same chunk may still be queued or
  running;
- use `local_id` and the original `avefi:LocalResource.id` values to map
  created PIDs back to submitted records.

### Retention and expiry

Terminal jobs are retained for a bounded period and then deleted permanently.

| Job state | Retention |
|---|---|
| `succeeded` | 30 days from `finished_at` |
| `failed` | 90 days from `finished_at` |
| `queued` | Never auto-expired |
| `running` | Handled by the stale-lease reaper |

Retention is measured from `finished_at`, not `created_at`, so time spent
queued does not consume the retention window.

Deleting a job also deletes its journal entries and PID plan. No tombstone or
summary is retained. After expiry, the token behaves like an unknown token:
status and journal requests return `404`.

Remote Handle records created before success or failure are published remote
objects and are not deleted by local retention. Database backups and
application logs follow their own separate retention.

## Maintainer guide

### Components

| Component | Responsibility |
|---|---|
| FastAPI application | Authenticates submitters, normalises and validates chunks, enqueues jobs, serves status and journal |
| PostgreSQL | Durable job queue, payloads, leases, journal, and PID plan |
| Worker | Claims jobs, performs Handle/PID operations, records checkpoints, retries transient failures, expires terminal jobs |
| Handle/PID service | Remote record store reached with server-side credentials selected by prefix |

The API and worker use the same image. The worker runs
`python -m app.worker`; it does not serve HTTP and does not need the proxy
network. Both processes mount the same read-only `config` directory.

### Persistence model

`submission_jobs` stores one row per accepted submission. Important fields
include the opaque token, submitter principal and authentication method,
provider handle and prefix, issuer profile snapshot, normalised payload,
SHA-256 payload digest, record and normalisation counts, validator fingerprint,
status, attempt count, worker ID, lease expiry, next retry time, timestamps,
and sanitized failure details.

`submission_journal_entries` is append-only. Entries are keyed by submission
token and a monotonic sequence, and record the outcome, operation, PID, local
identifier, record type, sanitized error details, and creation time.

`submission_pid_plan` stores the planned PID for each CREATE operation, keyed
by submission token plus record identifier. It makes retries and stale-lease
recovery idempotent.

Both child tables reference `submission_jobs.token` with `ON DELETE CASCADE`.
Deleting a terminal job therefore removes its journal and PID plan in the same
statement.

Important indexes:

- token lookup (primary key);
- submitter/status lookup;
- queued-job selection by status and `next_attempt_at`;
- lease-expiry lookup by status and `lease_expires_at`;
- provider queue lookups;
- a partial unique index preventing more than one `running` job per provider;
- a partial terminal index on `(status, finished_at)` where status is
  `succeeded` or `failed`, used by retention cleanup.

Migration `007` backfills `finished_at` from `updated_at` for existing terminal
rows where it is null, then creates the terminal cleanup index. Cleanup never
falls back to `created_at`.

### Job lifecycle

```text
queued -> running -> succeeded
                  -> failed
       ^          |
       |          v
       +------- queued (retryable failure)
```

1. The API inserts a job as `queued` and sends `pg_notify` in the same
   transaction. PostgreSQL delivers the notification only if the submission
   commits.
2. The worker claims the oldest eligible queued job whose provider has no
   running job. Selection uses `FOR UPDATE SKIP LOCKED`; the partial unique
   index is the final guard against two workers claiming one provider.
3. Claiming sets `running`, the worker ID, lease expiry, and
   `started_at`, increments `attempt_count`, and clears `next_attempt_at`.
4. The worker reconstructs records, scheduler, client, and journal state,
   persists planned PIDs for pending CREATE operations, then executes the
   dependency graph outside a database transaction.
5. The lease is verified and extended immediately before every remote call.
6. Successful operations are appended to the journal transactionally.
7. A successful job is marked `succeeded` with `finished_at`.
8. A retryable failure is returned to `queued` with exponential backoff.
9. A terminal failure is marked `failed` with sanitized failure details.
10. A lost lease aborts the job without requeueing it; the stale-lease reaper
    recovers it after expiry.

The worker owns one dedicated `LISTEN` connection for the `submission_jobs`
channel. If the listener cannot connect or disconnects, the worker logs the
failure and falls back to polling with capped backoff. Polling remains the
durable fallback because notifications can be missed during a disconnect.

A stale `running` job is requeued with backoff when its lease expires, or
marked `failed` with `retry_exhausted` when its attempt budget is already
spent. `SUBMISSION_WORKER_LEASE_SECONDS` must exceed the worst-case duration of
one remote operation.

### Failure handling

Retry delays use exponential backoff:
`base * 2^(attempt_count - 1)`, capped at
`SUBMISSION_WORKER_RETRY_MAX_SECONDS`.

| Failure code | Cause | Retryable |
|---|---|---|
| `dependency_unavailable` | Transport error, timeout, `408`, `429`, or Handle `5xx` | Yes |
| `auth_failed` | Handle `401` or `403` | No |
| `remote_not_found` | Handle `404` | No |
| `remote_error` | Other Handle `4xx` | No |
| `invalid_payload` | Payload, validation, or unreferenced-record error | No |
| `service_credentials_unavailable` | Worker lacks server-side Handle credentials | No |
| `internal_error` | Unexpected worker failure | No |
| `retry_exhausted` | Attempt budget exhausted | Terminal |

A failure during planning may be recorded as a journal entry without a
concrete scheduler task. Per-operation failures are recorded with the
operation context and sanitized error details.

### PID safety

Before executing a job, the worker persists one planned PID per pending CREATE
record. Every retry therefore uses the same planned PID.

If a remote CREATE returns `412` because a previous attempt already created the
resource, the worker fetches the handle with `GET`, validates its KIP data, and
adopts the existing record instead of creating a duplicate. Update operations
are naturally idempotent.

There is no client-facing retry endpoint. A failed job is terminal for the
client after the retry budget is exhausted. Operator recovery must be explicit
and auditable.

### Configuration

Defaults live in `app/core/config.py` and can be overridden through
`config/config.ini` or environment variables. The submission settings are:

```ini
SUBMISSION_MAX_BODY_BYTES="10485760"
SUBMISSION_MAX_RECORDS="2000"
SUBMISSION_MAX_QUEUED_JOBS_PER_PROVIDER="100"
SUBMISSION_MAX_QUEUED_BYTES_PER_PROVIDER="524288000"
SUBMISSION_JOURNAL_PAGE_SIZE="500"
SUBMISSION_PLACEHOLDER_ISSUER_ID="https://w3id.org/avefi/issuer/unspecified"
SUBMISSION_VALIDATION_MAX_DIAGNOSTICS="100"
```

Worker settings:

```ini
SUBMISSION_WORKER_MAX_ATTEMPTS="3"
SUBMISSION_WORKER_RETRY_BASE_SECONDS="10"
SUBMISSION_WORKER_RETRY_MAX_SECONDS="600"
SUBMISSION_WORKER_LEASE_SECONDS="600"
SUBMISSION_WORKER_POLL_SECONDS="2"
```

Retention and cleanup settings:

```ini
SUBMISSION_CLEANUP_ENABLED="true"
SUBMISSION_RETENTION_SUCCEEDED_SECONDS="2592000"
SUBMISSION_RETENTION_FAILED_SECONDS="7776000"
SUBMISSION_CLEANUP_INTERVAL_SECONDS="3600"
SUBMISSION_CLEANUP_BATCH_SIZE="200"
SUBMISSION_CLEANUP_MAX_BATCHES_PER_RUN="100"
```

Server-side Handle credentials come from `config/credentials.json`, a JSON
array selected by prefix. The deployment repository installs this file from a
protected CI variable or leaves an existing host-managed file in place. Never
commit real credentials.

### Deployment and operations

- Deploy the API and worker from the same image tag. An API rollout without a
  worker leaves accepted jobs queued until a worker starts.
- `POST /rest/v1/submissions/validate` is unauthenticated and CPU-bound.
  Rate-limit it at the reverse proxy; the endpoint keeps the body and record
  limits but does no queueing or database work.
- Run migrations before the application and worker start.
- The worker needs the database network and outbound access to the Handle
  service.
- One worker process processes one job at a time and keeps each provider's
  submissions FIFO. Multiple workers can process different providers in
  parallel.
- Initial worker concurrency should stay at one.

Inspect the queue with:

```sql
SELECT status, count(*)
FROM submission_jobs
GROUP BY status;

SELECT token, provider_handle, status, attempt_count, next_attempt_at
FROM submission_jobs
WHERE status = 'queued'
ORDER BY created_at;

SELECT token, provider_handle, attempt_count, lease_expires_at
FROM submission_jobs
WHERE status = 'running'
ORDER BY lease_expires_at;

SELECT status, count(*), min(finished_at), max(finished_at)
FROM submission_jobs
WHERE status IN ('succeeded', 'failed')
GROUP BY status;
```

Monitor at least:

- queued jobs older than an agreed threshold;
- repeated worker claim failures;
- jobs stuck in `running` with expired leases;
- growth of the terminal-job tables;
- cleanup sweep failures.

Cleanup is a background task in the worker. When
`SUBMISSION_CLEANUP_ENABLED` is true, it runs once at startup and then every
`SUBMISSION_CLEANUP_INTERVAL_SECONDS`. Each sweep deletes at most
`SUBMISSION_CLEANUP_MAX_BATCHES_PER_RUN` batches of
`SUBMISSION_CLEANUP_BATCH_SIZE` rows. Deletion uses
`FOR UPDATE SKIP LOCKED` and a transaction-scoped two-key advisory lock, so
concurrent workers do not duplicate a sweep.

The cleanup task logs only the number of deleted jobs and any sweep failure;
it never logs tokens, principals, or payloads. A failed sweep is logged and
retried after the next interval without stopping job processing.

Queued jobs are never auto-expired. An old queued job is an operational alert,
not a cleanup candidate.

### Security and privacy

- The client password is used only for the one Handle authentication request
  and is never persisted or passed to the worker.
- Jobs store the submitter principal but no credential columns.
- Status reads require both a valid token and the matching principal.
- Validation is public by design. It exposes the same schema fingerprint and
  diagnostics as a rejected submission, but no job data or credentials.
- Failure details returned to clients are sanitized. Raw stack traces, remote
  response bodies, access tokens, and credentials are not exposed.
- Logs must not contain client passwords, server credentials, payloads, or
  principals.
- Terminal job deletion removes the normalised payload, digest, profile,
  principal, journal, and PID plan. No audit summary survives the retention
  period.
- Database backups and application logs follow their own retention and are not
  rewritten by live-row deletion.

### Testing and CI

Unit tests cover authentication, intake normalisation and validation, the
`422` envelope, status and journal contracts, queue limits, worker
classification, retries, leases, PID planning, and cleanup cutoff logic.

Live PostgreSQL tests are enabled by setting `TEST_DATABASE_URL`. They cover
claim locking, notification delivery, worker success and failure flows,
journal pagination, cascade deletion, and retention. The test database name must
contain `test`; the suite refuses to run otherwise.

CI applies migrations with `alembic upgrade head` and runs `alembic check`
before executing the full suite. Local runs skip live tests when
`TEST_DATABASE_URL` is unset.

### Remote Handle record lifecycle

Local retention deletes only job data in PostgreSQL. It does not delete Handle
records that the worker successfully created or updated before a job failed or
succeeded. Those records are published remote objects and need their own
lifecycle policy if they ever need to be removed.
