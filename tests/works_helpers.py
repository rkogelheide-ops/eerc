"""Helpers for the work-level tests: GND snapshot files and a minimal side importer."""

import gzip
import json

from catalogue.importers.model import MentionData, PersonCredit, SourceRecord
from catalogue.works import snapshot
from tests.catalogue_helpers import FIXTURES

GND_LINES = (FIXTURES / "works" / "gnd_works.jsonl").read_text(encoding="utf-8").splitlines()


def write_snapshot(folder, lines=GND_LINES, marker=True):
    """A snapshot file (and marker) as fetch-gnd-works writes it."""
    folder.mkdir(parents=True, exist_ok=True)
    with gzip.open(folder / snapshot.SNAPSHOT_FILE, "wt", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    if marker:
        (folder / snapshot.MARKER_FILE).write_text(json.dumps({"records": len(lines), "fetched": "2026-12-05"}))
    return folder / snapshot.SNAPSHOT_FILE


def link_works(conn, folder, lines=GND_LINES) -> dict[str, int]:
    """Stage B3 on the stored sides: writes the snapshot into folder, loads its anchor works,
    links the sides and forms the local works; commits and returns B3's counts."""
    from rebuild.stage_b_works import run_works
    counts = run_works(conn, write_snapshot(folder, lines))
    conn.commit()
    return counts


class Sides:
    """A minimal importer: each payload lists its sides with title, side and credits."""
    SOURCE_CODE = "discogs"

    @staticmethod
    def derive(payload):
        return [MentionData(matrix_raw=m.get("matrix", ""), label=m.get("label", "Odeon"), catalog_no=None, title=m["title"],
                            date_text=None, year_from=None, year_to=None, catalog_url=None, side=m.get("side"),
                            persons=[PersonCredit(name, role) for name, role in m.get("credits", [])])
                for m in payload["mentions"]]


def record(external_id, title, credits=(), side=None, matrix="", label="Odeon"):
    return SourceRecord(external_id, {"mentions": [
        {"title": title, "credits": list(credits), "side": side, "matrix": matrix, "label": label}]})


def import_sides(conn, *records):
    from tests.rebuild_helpers import load_records
    load_records(conn, {"discogs": list(records)}, importers={"discogs": Sides})


def mention_id(conn, external_id):
    return conn.execute("select m.id from mention m join source_record r on r.id = m.source_record_id"
                        " where r.external_id = %s", (external_id,)).fetchone()["id"]


def gnd_work(conn, gnd_id):
    return conn.execute("select id from work where gnd = %s", (gnd_id,)).fetchone()["id"]
