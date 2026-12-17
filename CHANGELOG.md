# Changelog

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres
to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

### Added

- Project setup
- Versioned prefix /rest/v1/ for all endpoints except authentication
  callbacks.
- Endpoints /frontend/search and /frontend/view.
- OAuth2 authentication against Academiccloud with routes under /auth
  without the /rest/v1 prefix.
- Endpoint /matches identifying work efi candidates for merging.
- Submission intake validation with the packaged `avefi_validate` rules:
  JSON Schema, field limits, identifiers, local references, dangling
  records, the placeholder issuer, Removed items without a PID, and
  reference cycles.
- A flat `422` response for rejected submissions with `invalid`,
  `dependants`, `truncated`, the validator fingerprint, and capped
  diagnostics.
- The validator/schema fingerprint is stored on accepted submission jobs.
- Submission intake normalises safe schema values before validation.
  A successful `202` reports `normalisations` with the record, pointer,
  before/after values and rule, and the job stores the normalisation
  count.
- Local identifiers and source keys remain unchanged, so clients can
  map created PIDs back to submitted records.
- The submission worker wakes as soon as a job is accepted, using a
  PostgreSQL `LISTEN`/`NOTIFY` notification. Polling remains the
  fallback when the listener is unavailable.
- Public endpoint `/rest/v1/version` reporting the application version
  and, when the image is stamped, the commit and build time.
- Public endpoint `/rest/v1/validation` reporting the validator and
  schema fingerprint used for submission checks.
- Public endpoint `/rest/v1/submissions/validate` performing the same
  validation and normalisation as submission intake without queueing a
  job, touching the database, or requiring credentials.

### Changed

- Pin `avefi-schema` to 0.8.0 (report contract 2.0, schema 3.0).
- Scheduler ordering is derived from the validator's directed relations.
  Symmetric `same_as` and `is_copy_of` links are references only, and Item
  `same_as` is tracked so PIDs are rewritten without creating a dependency
  cycle.
- Accepted submission payloads are stored in normalised form as canonical
  UTF-8 JSON (compact, sorted keys, non-ASCII unescaped), so
  `payload_digest` and `payload_bytes` describe the stored text.
- Submission authentication distinguishes rejected credentials (`401`),
  dependency outages (`503`) and unexpected Handle failures (`500`)
  instead of reporting every non-credential failure as `503`.
- The minimum supported Python version is now 3.13.
- GitHub Actions now runs the quality checks and tests for `main` and
  pull requests, including a pull-request image build. GitLab CI runs
  the same checks without the image build for pushes to other branches.
- The versioning policy is documented in `docs/versioning.md`, and the
  release script now promotes the changelog, checks tag uniqueness, and
  releases from the canonical remote.
- The production image accepts `APP_COMMIT` and `APP_BUILD_TIME` build
  arguments and records them as OCI labels.

### Fixed

- A submission containing a record the validator cannot parse now returns
  the validation report (`record.unparseable`) instead of an empty envelope.
  The normalised payload is stored only when every record passes.
