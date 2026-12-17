# Versioning Policy

This document defines how the application version changes. It is the
reference for choosing a release number and for reviewing dependency
upgrades.

## What the public contract is

The public contract is the externally observable HTTP API:

- paths, methods and status codes;
- request and response fields, including their meaning and whether they
  are optional;
- authentication and authorization requirements;
- error, rejection and report envelopes;
- job, status and journal semantics;
- validation acceptance rules and report codes.

Internal modules, database schema and deployment scripts are not part of
the public contract. Operational breaks still belong in the release
notes.

## Two independent axes

The project versions two different things:

- the **application** with Semantic Versioning (`MAJOR.MINOR.PATCH`);
- the **HTTP contract** with the `/rest/v1` path prefix.

They are independent. Do not put the application version in the URL, and
do not change `/rest/v1` merely because the application released a
major version. A breaking HTTP change is an application MAJOR; a new API
path version is a separate decision that also requires a MAJOR release.

## When to bump

| Bump | Conditions |
|---|---|
| **MAJOR** | An endpoint is removed or renamed, or its method or path changes. A request or response field is removed, renamed, retyped, made required, or changes meaning. Status codes, error/report codes or envelope shapes change for an existing condition. Authentication or authorization requirements change. Job, status or journal semantics change incompatibly. Validation is **tightened** so payloads that were previously accepted are rejected. The report contract majors, or the schema majors with renames or removals. A supported API path version or a documented deployment environment is dropped. |
| **MINOR** | A new endpoint is added. New optional request fields or additive response fields are added. New diagnostic codes, journal fields or status values appear that old clients can ignore. A feature is added without changing existing behaviour. Something is deprecated, with removal deferred to a MAJOR. Validation is **loosened** so more payloads are accepted. A validator or schema upgrade accepts at least everything the previous one accepted and only adds codes or fields. A new Python or PostgreSQL version is supported. |
| **PATCH** | A bug fix restores documented behaviour. A security fix does not change the contract. Dependencies, CI, documentation, tests, refactors and performance change without observable API effects. Human-readable message wording changes; codes, pointers and `params` keys are the contract, not the prose. A regression is reverted. |

A dependency bump is classified by its observable effect, not by the
dependency's own version bump. A transitive upgrade that changes accepted
submissions is MAJOR even when the dependency only moved a minor
version.

## Validator and report contract

`avefi-schema` is a dependency, but its acceptance rules are part of our
contract:

- a stricter validator that rejects previously accepted payloads is an
  application **MAJOR**;
- an additive validator change that accepts everything it accepted before
  is **MINOR**;
- message-only changes are **PATCH**.

The same rule applies to `REPORT_CONTRACT_VERSION`: a major report
contract is an application MAJOR, and additive fields are MINOR.

## Other special cases

- **Python floor.** Raising `requires-python` is MAJOR only if it breaks a
  documented, self-managed installation. For the container-only
  deployment path it is MINOR, with an upgrade note.
- **Database migrations.** If a release requires manual steps, downtime or
  is irreversible, describe it under “Upgrade notes”. Use MAJOR when an
  operator cannot upgrade in place.
- **Build metadata.** Keep `version` clean (`1.4.2`). Expose the commit and
  build time as separate fields, never as `1.4.2+gabc1234`; SemVer
  ignores build metadata and it confuses exact-version comparisons.
- **Deprecations.** Announce them in a MINOR and remove them only in a
  MAJOR.

## The 0.x line

SemVer permits breaking changes in `0.MINOR`, which is a weak promise for
an API that is already deployed. The submission and validation contract
should become `1.0.0` when it is dependable. Until then, `/rest/v1` is
not yet a stability promise, and breaking changes must still be called
out in the changelog.

## Version endpoint

`GET /rest/v1/version` is public and reports:

```json
{
  "name": "AVefi API",
  "version": "0.1.0",
  "commit": "bc674fd77eca97a7004f8371ca84eefcf0e167cd",
  "built_at": "2026-12-17T09:00:00Z"
}
```

`version` is the installed package version from `pyproject.toml`. The
image build may stamp `commit` and `built_at` through the build arguments
`APP_COMMIT` and `APP_BUILD_TIME`, which are also written as the OCI
labels `org.opencontainers.image.revision` and
`org.opencontainers.image.created`. Both fields are `null` when the image
was not stamped. `built_at` is passed through as a string; RFC 3339 in
UTC is the convention.

## Deployments

There is one release version per release, tagged `vX.Y.Z`.

- A deployment runs a released version; it does not have a version of
  its own.
- Builds are distinguished by the `commit` reported by `/version`.
- A hotfix must bump PATCH and be merged back into `main`.
- Never deploy different code under an already-released version.

## Release procedure

1. Make sure the `Unreleased` section of `CHANGELOG.md` is complete.
2. Choose MAJOR, MINOR or PATCH using the rules above.
3. Run `./release.sh <type>` from `main`.
4. The script checks the branch, the working tree, the changelog and tag
   uniqueness, bumps the version, promotes `Unreleased`, commits, tags
   `vX.Y.Z`, and pushes the commit and tag to `origin`.
5. Build the image from the tag, passing `APP_COMMIT` and
   `APP_BUILD_TIME` if possible.
6. Deploy the released image and verify `/rest/v1/version`.

Tags use the `vX.Y.Z` form. The historical `0.0.1` tag predates this
policy and is left unchanged.
