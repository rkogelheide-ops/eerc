"""Helpers for the shellac catalogue tests."""

from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures" / "schellack"


def pick(importer, external_id: str) -> dict:
    """Payload of one fixture record, as the importer's read() delivers it."""
    for record in importer.read(FIXTURES):
        if record.external_id == external_id:
            return record.payload
    raise KeyError(f"{external_id} not in the {importer.SOURCE_CODE} fixtures")
