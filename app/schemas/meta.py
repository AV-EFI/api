from pydantic import BaseModel, ConfigDict


class VersionInfo(BaseModel):
    """Application version and optional build metadata."""

    name: str
    version: str
    commit: str | None = None
    built_at: str | None = None


class ValidationFingerprint(BaseModel):
    """Identity of the packaged validator and schema."""

    model_config = ConfigDict(extra="allow")

    package: str
    source: str
    id: str
    version: str
    metamodel_version: str
    sha256: str
    report_contract: str


__all__ = ["ValidationFingerprint", "VersionInfo"]
