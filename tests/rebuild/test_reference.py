"""The reference: today's jobs on a sample's extract files."""

from rebuild.build import extract_records
from rebuild.compare import compare
from rebuild.db import connect_build
from rebuild.reference import run_reference
from rebuild.snapshot import snapshot
from rebuild.stage_a import ORDER
from tests.rebuild.today import fixture_dirs
from tests.works_helpers import GND_LINES, write_snapshot


def test_reference_on_all_fixture_records_equals_todays_pipeline(rebuild_url, today_snapshot, fixture_store,
                                                                  tmp_path):
    keys = set()
    for code, records in __import__("tests.rebuild.conftest", fromlist=["fixture_sources"]).fixture_sources().items():
        keys |= {f"{code}:{r.external_id}" for r in records}
    files = {code: tmp_path / f"s@1.{code}.jsonl" for code in ORDER}
    extract_records(fixture_dirs(), keys, files)
    works = write_snapshot(tmp_path / "works", GND_LINES)

    seconds = run_reference(rebuild_url, "reference_s", files, fixture_store, works)

    assert "merge-discs" in seconds
    with connect_build("reference_s", rebuild_url) as conn:
        result = compare(today_snapshot, snapshot(conn))
    assert result.deviations == []
