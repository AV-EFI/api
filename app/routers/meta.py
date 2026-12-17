from fastapi import APIRouter

from .. import __version__
from ..core.config import settings
from ..helpers.submission_validation import validation_fingerprint
from ..schemas.meta import ValidationFingerprint, VersionInfo

router = APIRouter()


@router.get(
    "/version",
    summary="Report the application version and build metadata",
)
async def version_info() -> VersionInfo:
    """Return the release version and, when stamped, the build."""
    return VersionInfo(
        name=settings.APP_NAME,
        version=__version__,
        commit=settings.APP_COMMIT or None,
        built_at=settings.APP_BUILD_TIME or None,
    )


@router.get(
    "/validation",
    summary="Report the validator and schema fingerprint",
)
async def validation_info() -> ValidationFingerprint:
    """Return the identity recorded on accepted submission jobs."""
    return ValidationFingerprint(**validation_fingerprint())
