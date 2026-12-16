"""Intake validation with the packaged AVefi validator."""

from importlib.metadata import version
from unittest.mock import patch

from avefi_validate import REPORT_CONTRACT_VERSION, schema_fingerprint

from app.core.config import settings
from app.core.jsoncodec import dumpb
from app.helpers.submission_payload import decode_payload
from app.helpers.submission_validation import (
    check_records,
    check_submission,
    invalid_envelope,
    normalise_payload,
    rejection_envelope,
    validation_fingerprint,
)


def _local(identifier):
    return {"category": "avefi:LocalResource", "id": identifier}


def _hierarchy():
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


def _cycle():
    return [
        {
            "category": "avefi:WorkVariant",
            "type": "Analytic",
            "has_primary_title": {
                "type": "PreferredTitle",
                "has_name": "One",
            },
            "has_identifier": [_local("w1")],
            "is_part_of": [_local("w2")],
        },
        {
            "category": "avefi:WorkVariant",
            "type": "Analytic",
            "has_primary_title": {
                "type": "PreferredTitle",
                "has_name": "Two",
            },
            "has_identifier": [_local("w2")],
            "is_part_of": [_local("w1")],
        },
    ]


def test_fingerprint_names_the_validator_and_schema():
    fingerprint = validation_fingerprint()
    schema = schema_fingerprint()

    assert fingerprint["package"] == version("avefi_schema")
    assert fingerprint["version"] == schema["version"]
    assert fingerprint["report_contract"] == REPORT_CONTRACT_VERSION
    assert len(fingerprint["sha256"]) == 64
    assert validation_fingerprint() is fingerprint


def test_normalise_payload_repairs_authority_identifiers():
    records = _hierarchy()
    records[0]["same_as"] = [
        {
            "category": "avefi:WikidataResource",
            "id": "https://www.wikidata.org/entity/Q42",
        }
    ]

    result = normalise_payload(records)

    assert result.document[0]["same_as"][0]["id"] == "Q42"
    assert len(result.changes) == 1
    change = result.changes[0]
    assert change.record == "WorkVariant.w1"
    assert change.pointer == "/same_as/0/id"
    assert change.before == "https://www.wikidata.org/entity/Q42"
    assert change.after == "Q42"
    assert change.rule == "wikidata-id"


def test_normalise_payload_preserves_record_count():
    records = _hierarchy()
    records[0]["same_as"] = [
        {
            "category": "avefi:WikidataResource",
            "id": "https://www.wikidata.org/entity/Q42",
        }
    ]

    result = normalise_payload(records)

    assert len(result.document) == len(records)
    assert len(result.changes) == 1
    assert [
        record["has_identifier"][0]["id"] for record in result.document
    ] == ["w1", "m1", "i1"]


def test_check_submission_reports_unparseable_record():
    check = check_submission(dumpb([{"category": "avefi:WorkVariant"}]))

    assert check.report.passed is False
    assert check.report.initial == 1
    assert check.records == []
    codes = [str(diagnostic.code) for diagnostic in check.report.diagnostics]
    assert codes == ["record.unparseable"]


def test_a_complete_hierarchy_passes():
    assert check_records(decode_payload(_hierarchy())).passed


def test_a_reference_cycle_is_reported():
    result = check_records(decode_payload(_cycle()))

    assert not result.passed
    assert result.invalid == 2
    assert {str(diagnostic.code) for diagnostic in result.diagnostics} == {
        "reference.cycle"
    }


def test_invalid_envelope_carries_the_counts_and_fingerprint():
    envelope = invalid_envelope(check_records(decode_payload(_cycle())))

    assert envelope["detail"] == ("Submission contains invalid AVefi records")
    assert envelope["invalid"] == 2
    assert envelope["dependants"] == 0
    assert envelope["truncated"] is False
    assert envelope["validator"] == validation_fingerprint()
    assert len(envelope["diagnostics"]) == 2


def test_invalid_envelope_truncates_diagnostics():
    result = check_records(decode_payload(_cycle()))
    with patch.object(settings, "SUBMISSION_VALIDATION_MAX_DIAGNOSTICS", 1):
        envelope = invalid_envelope(result)

    assert envelope["truncated"] is True
    assert len(envelope["diagnostics"]) == 1


def test_rejection_envelope_has_no_diagnostics():
    envelope = rejection_envelope("Invalid AVefi records")

    assert envelope["detail"] == "Invalid AVefi records"
    assert envelope["invalid"] == 0
    assert envelope["dependants"] == 0
    assert envelope["truncated"] is False
    assert envelope["validator"] == validation_fingerprint()
    assert envelope["diagnostics"] == []
