"""Run the matching test cases from ``matching_cases.py``.

The case data is checked now. The assessment itself is skipped until
``app.helpers.matching`` provides ``assess_pair(a, b)``, which takes
two index documents and returns an object with ``is_match`` and
``reasons`` (a set of the reason codes in ``matching_cases``).
"""

from collections import Counter

from avefi_schema import model_pydantic_v2 as efi
from matching_cases import CASES, EXCLUSION_REASONS, REASONS
import pytest

from app.helpers import matching

assess_pair = getattr(matching, "assess_pair", None)


def test_case_ids_and_handles_are_unique():
    ids = Counter(case.id for case in CASES)
    assert [i for i, n in ids.items() if n > 1] == []
    handles = Counter(
        doc["handle"] for case in CASES for doc in (case.a, case.b)
    )
    assert [h for h, n in handles.items() if n > 1] == []


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.id)
def test_case_is_well_formed(case):
    for doc in (case.a, case.b):
        efi.WorkVariant.model_validate(doc["has_record"])
    assert case.reasons, "every case names what the decision rests on"
    assert case.reasons <= REASONS
    if not case.match:
        assert case.reasons & EXCLUSION_REASONS, (
            "a rejected pair names the exclusion or the missing evidence"
        )


@pytest.mark.skipif(
    assess_pair is None,
    reason="assess_pair is not implemented yet (concept in docs/matching.md)",
)
@pytest.mark.parametrize("case", CASES, ids=lambda case: case.id)
def test_assessment(case):
    for a, b in ((case.a, case.b), (case.b, case.a)):
        result = assess_pair(a, b)
        assert result.is_match is case.match
        assert case.reasons <= set(result.reasons)
