"""Canonical JSON serialisation used for payload storage and digests."""

from app.core import db
from app.core.jsoncodec import dumpb, dumps


def test_dumps_is_canonical_and_keeps_non_ascii():
    value = {"title": "Šumná", "name": "Amélie"}

    encoded = dumps(value)

    assert encoded == '{"name":"Amélie","title":"Šumná"}'
    assert "\\u" not in encoded


def test_dumpb_returns_utf8_bytes():
    value = {"name": "Amélie"}

    assert dumpb(value) == dumps(value).encode("utf-8")
    assert b"Am\xc3\xa9lie" in dumpb(value)


def test_engine_uses_the_canonical_serializer(monkeypatch):
    monkeypatch.setattr(
        db.settings,
        "DATABASE_URL",
        "postgresql+asyncpg://user:pass@localhost:5432/db",
    )
    monkeypatch.setattr(db, "_engine", None)

    engine = db.get_engine()

    serializer = engine.dialect._json_serializer
    assert serializer is dumps
    assert serializer({"name": "Amélie"}) == '{"name":"Amélie"}'
