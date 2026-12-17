from datetime import UTC, datetime
import hashlib
import json
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
import pytest

from app.core.config import settings
from app.core.db import get_db
from app.helpers.submission_auth import (
    InvalidSubmissionCredentials,
    SubmissionAuthUnavailable,
    SubmissionAuthUnexpected,
    SubmissionIdentity,
)
from app.helpers.submission_store import QueueLimitReached
from app.main import EFI_PATH, api
from app.main import app as main_app
from app.models.submission import SubmissionJob, SubmissionJournalEntry

client = TestClient(main_app)


def _identity():
    return SubmissionIdentity(
        submitter_principal="SDK",
        authentication_method="basic",
        provider_handle="21.11155/SDK",
        prefix="21.11155",
        profile={
            "has_issuer_name": "Stiftung Deutsche Kinemathek",
            "has_issuer_id": "https://w3id.org/isil/DE-MUS-407010",
        },
    )


def _job(token="token-1", submitter="SDK"):
    now = datetime.now(UTC)
    return SubmissionJob(
        token=token,
        submitter_principal=submitter,
        authentication_method="basic",
        provider_handle="21.11155/SDK",
        prefix="21.11155",
        issuer_profile={"has_issuer_name": "X", "has_issuer_id": "Y"},
        payload=[{"category": "avefi:WorkVariant"}],
        payload_digest="d" * 64,
        record_count=1,
        payload_bytes=100,
        status="queued",
        created_at=now,
        updated_at=now,
    )


def _entry(sequence=1, outcome="succeeded"):
    return SubmissionJournalEntry(
        submission_token="token-1",
        sequence=sequence,
        outcome=outcome,
        action="CREATE",
        pid="21.11155/ABC",
        created_at=datetime.now(UTC),
    )


def _store(**overrides):
    store = MagicMock()
    store.create_queued_job = AsyncMock(return_value=_job())
    store.get_job = AsyncMock(return_value=_job())
    store.get_journal_counts = AsyncMock(return_value=(1, 0))
    store.get_journal = AsyncMock(return_value=[])
    for key, value in overrides.items():
        setattr(store, key, value)
    return store


@pytest.fixture
def api_client():
    async def _fake_db():
        yield MagicMock()

    api.dependency_overrides[get_db] = _fake_db
    yield client
    api.dependency_overrides.pop(get_db, None)


def _local(identifier):
    return {"category": "avefi:LocalResource", "id": identifier}


def _submission():
    """Return a complete work/manifestation/item hierarchy."""
    return [
        {
            "category": "avefi:WorkVariant",
            "type": "Monographic",
            "has_primary_title": {
                "type": "PreferredTitle",
                "has_name": "Test",
            },
            "has_identifier": [_local("w1")],
        },
        {
            "category": "avefi:Manifestation",
            "has_primary_title": {
                "type": "TitleProper",
                "has_name": "Test",
            },
            "has_identifier": [_local("m1")],
            "is_manifestation_of": [_local("w1")],
        },
        {
            "category": "avefi:Item",
            "has_primary_title": {
                "type": "TitleProper",
                "has_name": "Test",
            },
            "has_identifier": [_local("i1")],
            "is_item_of": _local("m1"),
        },
    ]


def _normalisation_submission():
    """Return a valid submission with one repairable authority identifier."""
    records = _submission()
    records[0]["same_as"] = [
        {
            "category": "avefi:WikidataResource",
            "id": "https://www.wikidata.org/entity/Q42",
        }
    ]
    return records


def _invalid_record():
    """Return a record the schema can parse but the validator rejects."""
    return {
        "category": "avefi:WorkVariant",
        "has_primary_title": {"has_name": "Test", "type": "PreferredTitle"},
        "type": "Monographic",
    }


@pytest.fixture
def auth_identity():
    with patch(
        "app.routers.submissions.resolve_submission_identity",
        return_value=_identity(),
    ):
        yield


@pytest.fixture
def service_credentials_ok():
    with patch("app.routers.submissions.require_service_credentials"):
        yield


def test_missing_basic_auth_returns_401(api_client):
    response = api_client.post(f"{EFI_PATH}/submissions", json=_submission())
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Basic"


def test_invalid_credentials_return_401(api_client):
    with patch(
        "app.routers.submissions.resolve_submission_identity",
        side_effect=InvalidSubmissionCredentials,
    ):
        response = api_client.post(
            f"{EFI_PATH}/submissions",
            json=_submission(),
            auth=("SDK", "wrong"),
        )
    assert response.status_code == 401


def test_auth_unavailable_returns_503(api_client):
    with patch(
        "app.routers.submissions.resolve_submission_identity",
        side_effect=SubmissionAuthUnavailable,
    ):
        response = api_client.post(
            f"{EFI_PATH}/submissions",
            json=_submission(),
            auth=("SDK", "password"),
        )
    assert response.status_code == 503


def test_unexpected_auth_failure_returns_500(api_client):
    with patch(
        "app.routers.submissions.resolve_submission_identity",
        side_effect=SubmissionAuthUnexpected,
    ):
        response = api_client.post(
            f"{EFI_PATH}/submissions",
            json=_submission(),
            auth=("SDK", "password"),
        )
    assert response.status_code == 500


def test_oversized_body_returns_413(
    api_client, auth_identity, service_credentials_ok
):
    with patch.object(settings, "SUBMISSION_MAX_BODY_BYTES", 100):
        response = api_client.post(
            f"{EFI_PATH}/submissions",
            content=b'{"x": "' + b"a" * 200 + b'"}',
            headers={"content-type": "application/json"},
            auth=("SDK", "password"),
        )
    assert response.status_code == 413


def test_invalid_json_returns_422(
    api_client, auth_identity, service_credentials_ok
):
    with patch("app.routers.submissions.SubmissionStore"):
        response = api_client.post(
            f"{EFI_PATH}/submissions",
            content=b"not json",
            headers={"content-type": "application/json"},
            auth=("SDK", "password"),
        )
    assert response.status_code == 422
    body = response.json()
    assert body["detail"] == "Invalid JSON"
    assert body["invalid"] == 0
    assert body["dependants"] == 0
    assert body["truncated"] is False
    assert body["diagnostics"] == []
    assert {
        "package",
        "version",
        "sha256",
        "report_contract",
    } <= set(body["validator"])


def test_schema_invalid_returns_422(
    api_client, auth_identity, service_credentials_ok
):
    with patch("app.routers.submissions.SubmissionStore"):
        response = api_client.post(
            f"{EFI_PATH}/submissions",
            json=_invalid_record(),
            auth=("SDK", "password"),
        )
    assert response.status_code == 422


def test_unparseable_record_returns_report(
    api_client, auth_identity, service_credentials_ok
):
    store = _store()
    with patch("app.routers.submissions.SubmissionStore", return_value=store):
        response = api_client.post(
            f"{EFI_PATH}/submissions",
            json=[{"category": "avefi:WorkVariant"}],
            auth=("SDK", "password"),
        )

    assert response.status_code == 422
    body = response.json()
    assert body["detail"] == "Submission contains invalid AVefi records"
    assert body["invalid"] == 0
    assert body["dependants"] == 0
    assert body["truncated"] is False
    assert [diagnostic["code"] for diagnostic in body["diagnostics"]] == [
        "record.unparseable"
    ]
    assert body["diagnostics"][0]["record"] == "item[0]"
    assert body["diagnostics"][0]["params"]["index"] == 0
    store.create_queued_job.assert_not_awaited()


def test_record_count_limit_returns_422(
    api_client, auth_identity, service_credentials_ok
):
    records = _submission() * 2
    with (
        patch("app.routers.submissions.SubmissionStore"),
        patch.object(settings, "SUBMISSION_MAX_RECORDS", 1),
    ):
        response = api_client.post(
            f"{EFI_PATH}/submissions", json=records, auth=("SDK", "password")
        )
    assert response.status_code == 422
    body = response.json()
    assert body["detail"] == "Record limit exceeded"
    assert body["invalid"] == 0
    assert body["dependants"] == 0
    assert body["truncated"] is False
    assert body["diagnostics"] == []
    assert {
        "package",
        "version",
        "sha256",
        "report_contract",
    } <= set(body["validator"])


def test_record_count_limit_is_checked_before_normalisation(
    api_client, auth_identity, service_credentials_ok
):
    records = _submission() * 2
    with (
        patch("app.routers.submissions.SubmissionStore"),
        patch.object(settings, "SUBMISSION_MAX_RECORDS", 1),
        patch(
            "app.routers.submissions.normalise_payload",
            side_effect=AssertionError("normalised too early"),
        ) as normalise,
        patch(
            "app.routers.submissions.check_submission",
            side_effect=AssertionError("validated too early"),
        ) as check,
    ):
        response = api_client.post(
            f"{EFI_PATH}/submissions", json=records, auth=("SDK", "password")
        )

    assert response.status_code == 422
    assert response.json()["detail"] == "Record limit exceeded"
    normalise.assert_not_called()
    check.assert_not_called()


def test_create_single_record_returns_202(
    api_client, auth_identity, service_credentials_ok
):
    store = _store()
    with patch("app.routers.submissions.SubmissionStore", return_value=store):
        response = api_client.post(
            f"{EFI_PATH}/submissions",
            json=_submission(),
            auth=("SDK", "password"),
        )
    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "queued"
    assert body["status_url"].startswith("/rest/v1/submissions/")
    assert body["normalisation_count"] == 0
    assert body["normalisations"] == []
    store.create_queued_job.assert_awaited_once()
    kwargs = store.create_queued_job.await_args.kwargs
    assert kwargs["record_count"] == 3
    assert kwargs["normalisation_count"] == 0
    assert kwargs["payload"] == _submission()
    assert {
        "package",
        "version",
        "sha256",
        "report_contract",
    } <= set(kwargs["validation_fingerprint"])


def test_create_normalises_authority_identifier_returns_202(
    api_client, auth_identity, service_credentials_ok
):
    store = _store()
    with patch("app.routers.submissions.SubmissionStore", return_value=store):
        response = api_client.post(
            f"{EFI_PATH}/submissions",
            json=_normalisation_submission(),
            auth=("SDK", "password"),
        )

    assert response.status_code == 202
    body = response.json()
    assert body["normalisation_count"] == 1
    assert body["normalisations"] == [
        {
            "record": "WorkVariant.w1",
            "pointer": "/same_as/0/id",
            "before": "https://www.wikidata.org/entity/Q42",
            "after": "Q42",
            "rule": "wikidata-id",
        }
    ]

    store.create_queued_job.assert_awaited_once()
    kwargs = store.create_queued_job.await_args.kwargs
    assert kwargs["normalisation_count"] == 1
    assert kwargs["payload"][0]["same_as"][0]["id"] == "Q42"
    stored = json.dumps(
        kwargs["payload"],
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    assert kwargs["payload_digest"] == hashlib.sha256(stored).hexdigest()
    assert kwargs["payload_bytes"] == len(stored)


def test_stored_payload_keeps_local_ids_and_source_keys(
    api_client, auth_identity, service_credentials_ok
):
    records = _submission()
    records[0]["described_by"] = [
        {
            "has_issuer_name": "Stiftung Deutsche Kinemathek",
            "has_issuer_id": "https://w3id.org/isil/DE-MUS-407010",
            "has_source_key": ["source-key"],
        }
    ]
    store = _store()
    with patch("app.routers.submissions.SubmissionStore", return_value=store):
        response = api_client.post(
            f"{EFI_PATH}/submissions",
            json=records,
            auth=("SDK", "password"),
        )

    assert response.status_code == 202
    kwargs = store.create_queued_job.await_args.kwargs
    assert kwargs["normalisation_count"] == 0
    assert (
        kwargs["payload"][0]["has_identifier"] == records[0]["has_identifier"]
    )
    assert kwargs["payload"][0]["described_by"][0]["has_source_key"] == [
        "source-key"
    ]


def test_local_identifier_whitespace_returns_422(
    api_client, auth_identity, service_credentials_ok
):
    records = _submission()
    records[0]["has_identifier"][0]["id"] = " w1 "
    store = _store()
    with patch("app.routers.submissions.SubmissionStore", return_value=store):
        response = api_client.post(
            f"{EFI_PATH}/submissions",
            json=records,
            auth=("SDK", "password"),
        )

    assert response.status_code == 422
    body = response.json()
    assert "schema.violation" in {
        diagnostic["code"] for diagnostic in body["diagnostics"]
    }
    store.create_queued_job.assert_not_awaited()


def test_source_key_whitespace_returns_422(
    api_client, auth_identity, service_credentials_ok
):
    records = _submission()
    records[0]["described_by"] = [
        {
            "has_issuer_name": "Stiftung Deutsche Kinemathek",
            "has_issuer_id": "https://w3id.org/isil/DE-MUS-407010",
            "has_source_key": [" source-key "],
        }
    ]
    store = _store()
    with patch("app.routers.submissions.SubmissionStore", return_value=store):
        response = api_client.post(
            f"{EFI_PATH}/submissions",
            json=records,
            auth=("SDK", "password"),
        )

    assert response.status_code == 422
    body = response.json()
    assert "schema.violation" in {
        diagnostic["code"] for diagnostic in body["diagnostics"]
    }
    store.create_queued_job.assert_not_awaited()


def test_mutual_equivalence_is_accepted(
    api_client, auth_identity, service_credentials_ok
):
    store = _store()
    records = [
        {
            "category": "avefi:WorkVariant",
            "type": "Monographic",
            "has_primary_title": {
                "type": "PreferredTitle",
                "has_name": "Test",
            },
            "has_identifier": [_local("w1")],
        },
        {
            "category": "avefi:Manifestation",
            "has_primary_title": {
                "type": "TitleProper",
                "has_name": "Test",
            },
            "has_identifier": [_local("m1")],
            "is_manifestation_of": [_local("w1")],
        },
        {
            "category": "avefi:Manifestation",
            "has_primary_title": {
                "type": "TitleProper",
                "has_name": "Test",
            },
            "has_identifier": [_local("m2")],
            "is_manifestation_of": [_local("w1")],
        },
        {
            "category": "avefi:Item",
            "has_primary_title": {
                "type": "TitleProper",
                "has_name": "Test",
            },
            "has_identifier": [_local("i1")],
            "is_item_of": _local("m1"),
            "is_copy_of": [_local("i2")],
        },
        {
            "category": "avefi:Item",
            "has_primary_title": {
                "type": "TitleProper",
                "has_name": "Test",
            },
            "has_identifier": [_local("i2")],
            "is_item_of": _local("m2"),
            "is_copy_of": [_local("i1")],
        },
    ]
    with patch("app.routers.submissions.SubmissionStore", return_value=store):
        response = api_client.post(
            f"{EFI_PATH}/submissions",
            json=records,
            auth=("SDK", "password"),
        )

    assert response.status_code == 202
    store.create_queued_job.assert_awaited_once()


def _cycle_submission():
    records = _submission()
    records[0]["type"] = "Analytic"
    records[0]["is_part_of"] = [_local("w2")]
    records.insert(
        1,
        {
            "category": "avefi:WorkVariant",
            "type": "Analytic",
            "has_primary_title": {
                "type": "PreferredTitle",
                "has_name": "Other",
            },
            "has_identifier": [_local("w2")],
            "is_part_of": [_local("w1")],
        },
    )
    return records


def test_reference_cycle_returns_422_with_diagnostics(
    api_client, auth_identity, service_credentials_ok
):
    store = _store()
    with patch("app.routers.submissions.SubmissionStore", return_value=store):
        response = api_client.post(
            f"{EFI_PATH}/submissions",
            json=_cycle_submission(),
            auth=("SDK", "password"),
        )

    assert response.status_code == 422
    body = response.json()
    assert body["invalid"] == 2
    assert body["truncated"] is False
    assert {
        "package",
        "version",
        "sha256",
        "report_contract",
    } <= set(body["validator"])
    assert "reference.cycle" in {
        diagnostic["code"] for diagnostic in body["diagnostics"]
    }
    store.create_queued_job.assert_not_awaited()


def test_diagnostics_are_truncated(
    api_client, auth_identity, service_credentials_ok
):
    with (
        patch("app.routers.submissions.SubmissionStore"),
        patch.object(settings, "SUBMISSION_VALIDATION_MAX_DIAGNOSTICS", 1),
    ):
        response = api_client.post(
            f"{EFI_PATH}/submissions",
            json=_cycle_submission(),
            auth=("SDK", "password"),
        )

    body = response.json()
    assert response.status_code == 422
    assert body["truncated"] is True
    assert len(body["diagnostics"]) == 1


def test_create_queue_limit_returns_409(
    api_client, auth_identity, service_credentials_ok
):
    store = _store()
    store.create_queued_job = AsyncMock(side_effect=QueueLimitReached("jobs"))
    with patch("app.routers.submissions.SubmissionStore", return_value=store):
        response = api_client.post(
            f"{EFI_PATH}/submissions",
            json=_submission(),
            auth=("SDK", "password"),
        )
    assert response.status_code == 409


def test_server_credentials_missing_returns_503(api_client, auth_identity):
    store = _store()
    with (
        patch(
            "app.routers.submissions.require_service_credentials",
            side_effect=SubmissionAuthUnavailable,
        ),
        patch("app.routers.submissions.SubmissionStore", return_value=store),
    ):
        response = api_client.post(
            f"{EFI_PATH}/submissions",
            json=_submission(),
            auth=("SDK", "password"),
        )

    assert response.status_code == 503
    store.create_queued_job.assert_not_awaited()


def test_status_does_not_require_server_credentials(api_client, auth_identity):
    store = _store()
    with (
        patch(
            "app.routers.submissions.require_service_credentials"
        ) as require_credentials,
        patch("app.routers.submissions.SubmissionStore", return_value=store),
    ):
        response = api_client.get(
            f"{EFI_PATH}/submissions/token-1", auth=("SDK", "password")
        )

    assert response.status_code == 200
    require_credentials.assert_not_called()


def test_status_returns_compact_summary(api_client, auth_identity):
    store = _store()
    with patch("app.routers.submissions.SubmissionStore", return_value=store):
        response = api_client.get(
            f"{EFI_PATH}/submissions/token-1", auth=("SDK", "password")
        )
    assert response.status_code == 200
    body = response.json()
    assert body["token"] == "token-1"
    assert body["status"] == "queued"
    assert body["record_count"] == 1
    assert body["completed_operations"] == 1


def test_status_unknown_token_returns_404(api_client, auth_identity):
    store = _store(get_job=AsyncMock(return_value=None))
    with patch("app.routers.submissions.SubmissionStore", return_value=store):
        response = api_client.get(
            f"{EFI_PATH}/submissions/missing", auth=("SDK", "password")
        )
    assert response.status_code == 404


def test_status_wrong_principal_returns_401(api_client, auth_identity):
    store = _store(get_job=AsyncMock(return_value=_job(submitter="other")))
    with patch("app.routers.submissions.SubmissionStore", return_value=store):
        response = api_client.get(
            f"{EFI_PATH}/submissions/token-1", auth=("SDK", "password")
        )
    assert response.status_code == 401


def test_journal_paginates_entries(api_client, auth_identity):
    store = _store(
        get_job=AsyncMock(return_value=_job()),
        get_journal=AsyncMock(return_value=[_entry(1), _entry(2)]),
    )
    with patch("app.routers.submissions.SubmissionStore", return_value=store):
        response = api_client.get(
            f"{EFI_PATH}/submissions/token-1/journal",
            params={"limit": 100},
            auth=("SDK", "password"),
        )
    assert response.status_code == 200
    body = response.json()
    assert len(body["entries"]) == 2
    assert body["entries"][0]["sequence"] == 1


def test_status_succeeded_reports_finished_at(api_client, auth_identity):
    now = datetime.now(UTC)
    job = _job()
    job.status = "succeeded"
    job.started_at = now
    job.finished_at = now
    store = _store(
        get_job=AsyncMock(return_value=job),
        get_journal_counts=AsyncMock(return_value=(4, 0)),
    )
    with patch("app.routers.submissions.SubmissionStore", return_value=store):
        response = api_client.get(
            f"{EFI_PATH}/submissions/token-1", auth=("SDK", "password")
        )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "succeeded"
    assert body["completed_operations"] == 4
    assert body["failed_operations"] == 0
    assert body["finished_at"] == int(now.timestamp())
    assert body["failure_code"] is None
    assert body["failure_message"] is None


def test_status_failed_reports_failure_details(api_client, auth_identity):
    now = datetime.now(UTC)
    job = _job()
    job.status = "failed"
    job.started_at = now
    job.finished_at = now
    job.failure_code = "invalid_payload"
    job.failure_message = "Submission payload is invalid"
    store = _store(
        get_job=AsyncMock(return_value=job),
        get_journal_counts=AsyncMock(return_value=(0, 1)),
    )
    with patch("app.routers.submissions.SubmissionStore", return_value=store):
        response = api_client.get(
            f"{EFI_PATH}/submissions/token-1", auth=("SDK", "password")
        )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "failed"
    assert body["completed_operations"] == 0
    assert body["failed_operations"] == 1
    assert body["finished_at"] == int(now.timestamp())
    assert body["failure_code"] == "invalid_payload"
    assert body["failure_message"] == "Submission payload is invalid"


def test_journal_full_page_returns_the_last_sequence(
    api_client, auth_identity
):
    store = _store(
        get_job=AsyncMock(return_value=_job()),
        get_journal=AsyncMock(return_value=[_entry(1), _entry(2)]),
    )
    with patch("app.routers.submissions.SubmissionStore", return_value=store):
        response = api_client.get(
            f"{EFI_PATH}/submissions/token-1/journal",
            params={"limit": 2},
            auth=("SDK", "password"),
        )

    assert response.status_code == 200
    assert response.json()["next_after"] == 2


def test_journal_partial_page_returns_no_cursor(api_client, auth_identity):
    store = _store(
        get_job=AsyncMock(return_value=_job()),
        get_journal=AsyncMock(return_value=[_entry(1), _entry(2)]),
    )
    with patch("app.routers.submissions.SubmissionStore", return_value=store):
        response = api_client.get(
            f"{EFI_PATH}/submissions/token-1/journal",
            params={"limit": 5},
            auth=("SDK", "password"),
        )

    assert response.status_code == 200
    assert response.json()["next_after"] is None


def test_journal_empty_page_returns_no_cursor(api_client, auth_identity):
    store = _store(
        get_job=AsyncMock(return_value=_job()),
        get_journal=AsyncMock(return_value=[]),
    )
    with patch("app.routers.submissions.SubmissionStore", return_value=store):
        response = api_client.get(
            f"{EFI_PATH}/submissions/token-1/journal",
            params={"limit": 2},
            auth=("SDK", "password"),
        )

    assert response.status_code == 200
    assert response.json()["entries"] == []
    assert response.json()["next_after"] is None


def test_journal_forwards_the_after_cursor(api_client, auth_identity):
    store = _store(
        get_job=AsyncMock(return_value=_job()),
        get_journal=AsyncMock(return_value=[_entry(8)]),
    )
    with patch("app.routers.submissions.SubmissionStore", return_value=store):
        response = api_client.get(
            f"{EFI_PATH}/submissions/token-1/journal",
            params={"after": 7, "limit": 2},
            auth=("SDK", "password"),
        )

    assert response.status_code == 200
    store.get_journal.assert_awaited_once_with("token-1", after=7, limit=2)


def test_journal_limit_is_clamped_to_the_page_size(api_client, auth_identity):
    entries = [_entry(sequence) for sequence in range(1, 6)]
    store = _store(
        get_job=AsyncMock(return_value=_job()),
        get_journal=AsyncMock(return_value=entries),
    )
    with (
        patch("app.routers.submissions.SubmissionStore", return_value=store),
        patch.object(settings, "SUBMISSION_JOURNAL_PAGE_SIZE", 5),
    ):
        response = api_client.get(
            f"{EFI_PATH}/submissions/token-1/journal",
            params={"limit": 1000},
            auth=("SDK", "password"),
        )

    assert response.status_code == 200
    store.get_journal.assert_awaited_once_with("token-1", after=0, limit=5)
    assert response.json()["next_after"] == 5


def test_journal_entry_pins_failure_fields(api_client, auth_identity):
    entry = _entry(1, outcome="failed")
    entry.local_id = "w1"
    entry.record_type = "WorkVariant"
    entry.error_code = "dependency_unavailable"
    entry.error_message = "Handle service is unavailable"
    store = _store(
        get_job=AsyncMock(return_value=_job()),
        get_journal=AsyncMock(return_value=[entry]),
    )
    with patch("app.routers.submissions.SubmissionStore", return_value=store):
        response = api_client.get(
            f"{EFI_PATH}/submissions/token-1/journal",
            params={"limit": 2},
            auth=("SDK", "password"),
        )

    assert response.status_code == 200
    body = response.json()["entries"][0]
    assert set(body) == {
        "sequence",
        "outcome",
        "action",
        "pid",
        "local_id",
        "record_type",
        "error_code",
        "error_message",
        "created_at",
    }
    assert body["outcome"] == "failed"
    assert body["local_id"] == "w1"
    assert body["record_type"] == "WorkVariant"
    assert body["error_code"] == "dependency_unavailable"
    assert body["error_message"] == "Handle service is unavailable"


def test_create_does_not_persist_or_return_the_password(
    api_client, auth_identity, service_credentials_ok
):
    store = _store()
    with patch("app.routers.submissions.SubmissionStore", return_value=store):
        response = api_client.post(
            f"{EFI_PATH}/submissions",
            json=_submission(),
            auth=("SDK", "client-password"),
        )

    assert response.status_code == 202
    assert "password" not in response.text
    kwargs = store.create_queued_job.await_args.kwargs
    assert "password" not in kwargs
    assert kwargs["submitter_principal"] == "SDK"
    assert kwargs["provider_handle"] == "21.11155/SDK"


def test_validate_returns_report_without_queueing():
    store = _store()
    with (
        patch(
            "app.routers.submissions.SubmissionStore", return_value=store
        ) as store_class,
        patch(
            "app.routers.submissions.require_service_credentials",
            side_effect=AssertionError("validation checked credentials"),
        ),
    ):
        response = client.post(
            f"{EFI_PATH}/submissions/validate", json=_submission()
        )

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "record_count",
        "normalisation_count",
        "normalisations",
        "validator",
    }
    assert body["record_count"] == 3
    assert body["normalisation_count"] == 0
    assert body["normalisations"] == []
    assert {
        "package",
        "version",
        "sha256",
        "report_contract",
    } <= set(body["validator"])
    store_class.assert_not_called()
    store.create_queued_job.assert_not_awaited()


def test_validate_reports_normalisations():
    response = client.post(
        f"{EFI_PATH}/submissions/validate",
        json=_normalisation_submission(),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["normalisation_count"] == 1
    assert body["normalisations"] == [
        {
            "record": "WorkVariant.w1",
            "pointer": "/same_as/0/id",
            "before": "https://www.wikidata.org/entity/Q42",
            "after": "Q42",
            "rule": "wikidata-id",
        }
    ]


def test_validate_ignores_authorization_header():
    with patch(
        "app.routers.submissions.resolve_submission_identity",
        side_effect=AssertionError("validation authenticated"),
    ):
        response = client.post(
            f"{EFI_PATH}/submissions/validate",
            json=_submission(),
            auth=("nobody", "wrong"),
        )

    assert response.status_code == 200


def test_validate_does_not_use_the_database():
    async def _unexpected_db():
        raise AssertionError("validation used the database")

    api.dependency_overrides[get_db] = _unexpected_db
    try:
        response = client.post(
            f"{EFI_PATH}/submissions/validate", json=_submission()
        )
    finally:
        api.dependency_overrides.pop(get_db, None)

    assert response.status_code == 200


def test_validate_invalid_json_returns_422():
    response = client.post(
        f"{EFI_PATH}/submissions/validate",
        content=b"not json",
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 422
    body = response.json()
    assert body["detail"] == "Invalid JSON"
    assert body["invalid"] == 0
    assert body["dependants"] == 0
    assert body["truncated"] is False
    assert body["diagnostics"] == []
    assert {
        "package",
        "version",
        "sha256",
        "report_contract",
    } <= set(body["validator"])


def test_validate_schema_invalid_returns_422():
    response = client.post(
        f"{EFI_PATH}/submissions/validate", json=_invalid_record()
    )

    assert response.status_code == 422


def test_validate_unparseable_record_returns_report():
    response = client.post(
        f"{EFI_PATH}/submissions/validate",
        json=[{"category": "avefi:WorkVariant"}],
    )

    assert response.status_code == 422
    body = response.json()
    assert body["detail"] == "Submission contains invalid AVefi records"
    assert [diagnostic["code"] for diagnostic in body["diagnostics"]] == [
        "record.unparseable"
    ]


def test_validate_record_count_limit_returns_422():
    with patch.object(settings, "SUBMISSION_MAX_RECORDS", 1):
        response = client.post(
            f"{EFI_PATH}/submissions/validate", json=_submission() * 2
        )

    assert response.status_code == 422
    assert response.json()["detail"] == "Record limit exceeded"


def test_validate_oversized_body_returns_413():
    with patch.object(settings, "SUBMISSION_MAX_BODY_BYTES", 100):
        response = client.post(
            f"{EFI_PATH}/submissions/validate",
            content=b'{"x": "' + b"a" * 200 + b'"}',
            headers={"content-type": "application/json"},
        )

    assert response.status_code == 413
