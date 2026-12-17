from importlib import metadata
from pathlib import Path
import tomllib
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.config import settings
from app.helpers.submission_validation import validation_fingerprint
from app.main import EFI_PATH
from app.main import app as main_app

client = TestClient(main_app)


def test_version_reports_name_and_package_version():
    with (
        patch.object(settings, "APP_COMMIT", None),
        patch.object(settings, "APP_BUILD_TIME", None),
    ):
        response = client.get(f"{EFI_PATH}/version")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"name", "version", "commit", "built_at"}
    assert body["name"] == "AVefi API"
    assert body["version"] == metadata.version("api")
    assert body["commit"] is None
    assert body["built_at"] is None


def test_version_reports_build_metadata_when_stamped():
    with (
        patch.object(settings, "APP_COMMIT", "a" * 40),
        patch.object(settings, "APP_BUILD_TIME", "2026-12-17T09:00:00Z"),
    ):
        response = client.get(f"{EFI_PATH}/version")

    assert response.status_code == 200
    body = response.json()
    assert body["commit"] == "a" * 40
    assert body["built_at"] == "2026-12-17T09:00:00Z"


def test_version_is_the_installed_project_version():
    pyproject = Path(__file__).parents[2] / "pyproject.toml"
    project = tomllib.loads(pyproject.read_text(encoding="utf-8"))

    assert metadata.version("api") == project["project"]["version"]


def test_validation_returns_the_fingerprint():
    response = client.get(f"{EFI_PATH}/validation")

    assert response.status_code == 200
    assert response.json() == validation_fingerprint()


def test_metadata_endpoints_do_not_require_authentication():
    assert client.get(f"{EFI_PATH}/version").status_code == 200
    assert client.get(f"{EFI_PATH}/validation").status_code == 200
