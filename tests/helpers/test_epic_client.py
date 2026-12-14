from unittest.mock import MagicMock, patch

from avefi_schema import model_pydantic_v2 as efi
from httpx2 import BasicAuth, Request, Response
import pytest

from app.helpers.epic_client import (
    EpicClient,
    create_service_client,
    create_user_client,
    described_by_issuer,
)

ISSUER_A = {
    "has_issuer_id": "https://w3id.org/isil/DE-A",
    "has_issuer_name": "Archiv A",
}
ISSUER_B = {
    "has_issuer_id": "https://w3id.org/isil/DE-B",
    "has_issuer_name": "Archiv B",
}


def _manifestation(described_by=None):
    return efi.MovingImageRecordTypeAdapter.validate_python(
        {
            "category": "avefi:Manifestation",
            "has_primary_title": {"type": "TitleProper", "has_name": "Test"},
            "has_identifier": [
                {"category": "avefi:LocalResource", "id": "m1"}
            ],
            "is_manifestation_of": [
                {"category": "avefi:LocalResource", "id": "w1"}
            ],
            **({"described_by": described_by} if described_by else {}),
        }
    )


def test_service_client_uses_credentials_for_prefix():
    configured = {
        "base_url": "https://handles.example/",
        "auth": BasicAuth("service-user", "service-password"),
    }
    with patch(
        "app.helpers.epic_client.get_credentials", return_value=configured
    ) as get_credentials:
        client = create_service_client(profile={}, prefix="21.11155")

    get_credentials.assert_called_once_with("21.11155")
    assert client.base_url == "https://handles.example/"
    assert client.auth == configured["auth"]
    client.close()


def test_user_client_uses_explicit_in_memory_credentials():
    with (
        patch("app.helpers.epic_client.get_credentials") as get_credentials,
        patch(
            "app.helpers.epic_client.get_handle_base_url"
        ) as get_handle_base_url,
    ):
        client = create_user_client(
            profile={},
            prefix="21.11155",
            username="SDK",
            password="client-password",
            base_url="https://handles.example/",
        )

    get_credentials.assert_not_called()
    get_handle_base_url.assert_not_called()
    assert client.base_url == "https://handles.example/"
    assert (
        client.auth._auth_header
        == BasicAuth("SDK", "client-password")._auth_header
    )
    client.close()


def test_explicit_epic_client_credentials_do_not_read_configuration():
    explicit_auth = BasicAuth("request-user", "request-password")
    with (
        patch("app.helpers.epic_client.get_credentials") as get_credentials,
        patch(
            "app.helpers.epic_client.get_handle_base_url"
        ) as get_handle_base_url,
    ):
        client = EpicClient(
            profile={},
            prefix="21.11155",
            base_url="https://handles.example/",
            auth=explicit_auth,
        )

    get_credentials.assert_not_called()
    get_handle_base_url.assert_not_called()
    assert client.base_url == "https://handles.example/"
    assert client.auth == explicit_auth
    client.close()


def test_explicit_base_url_keeps_explicit_connection_details():
    configured = {
        "base_url": "https://configured.example/",
        "auth": BasicAuth("service-user", "service-password"),
    }
    with patch(
        "app.helpers.epic_client.get_credentials", return_value=configured
    ) as get_credentials:
        client = EpicClient(
            profile={},
            prefix="21.11155",
            base_url="https://handles.example/",
        )

    get_credentials.assert_called_once_with("21.11155")
    assert client.base_url == "https://handles.example/"
    assert client.auth == configured["auth"]
    client.close()


def test_explicit_auth_without_base_url_uses_configured_endpoint():
    with (
        patch(
            "app.helpers.epic_client.get_handle_base_url",
            return_value="https://handles.example/",
        ) as get_handle_base_url,
        patch("app.helpers.epic_client.get_credentials") as get_credentials,
    ):
        client = EpicClient(
            profile={},
            prefix="21.11155",
            auth=BasicAuth("request-user", "request-password"),
        )

    get_handle_base_url.assert_called_once_with("21.11155")
    get_credentials.assert_not_called()
    assert client.base_url == "https://handles.example/"
    client.close()


def test_create_uses_explicit_planned_pid():
    client = create_user_client(
        profile={},
        prefix="21.11155",
        username="SDK",
        password="client-password",
        base_url="https://handles.example/",
    )
    record = MagicMock()

    with patch.object(client, "_put") as put:
        client.create(record, pid="21.11155/PLANNED")

    put.assert_called_once_with("21.11155/PLANNED", record, preexisting=False)
    client.close()


def test_create_generates_pid_when_none_is_supplied():
    client = create_user_client(
        profile={},
        prefix="21.11155",
        username="SDK",
        password="client-password",
        base_url="https://handles.example/",
        suffix="SUFFIX",
    )
    record = MagicMock()

    with patch.object(client, "_put") as put:
        client.create(record)

    pid = put.call_args.args[0]
    assert pid.startswith("21.11155/")
    assert pid.endswith("-SUFFIX")
    put.assert_called_once_with(pid, record, preexisting=False)
    client.close()


def test_efi_from_response_rejects_a_non_kip_handle():
    client = EpicClient(
        profile={},
        prefix="21.11155",
        base_url="https://handles.example/",
        auth=BasicAuth("request-user", "request-password"),
    )
    request = Request("GET", "https://handles.example/21.11155/PID")
    response = Response(
        200,
        json=[{"parsed_data": "https://example.org/not-kip"}],
        request=request,
    )

    with pytest.raises(ValueError):
        client.efi_from_response(response)

    client.close()


def test_described_by_issuer_keeps_matching_issuer():
    record = _manifestation({**ISSUER_A, "has_source_key": ["m1"]})

    described_by = described_by_issuer(record, ISSUER_A)

    assert described_by is record.described_by
    assert described_by.has_source_key == ["m1"]


def test_described_by_issuer_sets_missing_issuer():
    record = _manifestation()

    described_by = described_by_issuer(record, ISSUER_B)

    assert described_by.has_issuer_id == ISSUER_B["has_issuer_id"]


def test_described_by_issuer_refuses_other_issuer_with_value_error():
    record = _manifestation({**ISSUER_A, "has_source_key": ["m1"]})

    with pytest.raises(ValueError) as excinfo:
        described_by_issuer(record, ISSUER_B)

    message = str(excinfo.value)
    assert "Issuer https://w3id.org/isil/DE-B may not attribute" in message
    assert "to https://w3id.org/isil/DE-A" in message
