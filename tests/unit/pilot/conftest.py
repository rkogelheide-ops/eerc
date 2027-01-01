# A small export of the rule lab, written with DuckDB from a few lines per test. No database.

import gzip
import json

import pytest

from rebuild.lab.files import open_export

COLUMNS = {
    "credit": "mention_id bigint, position integer, name varchar, source_text varchar, category varchar, person_id bigint, method varchar",
    "mention": "mention_id bigint, record_id bigint, title varchar, side varchar, merged_recording_id bigint, matrix_raw varchar, confirmed boolean",
    "record": "record_id bigint, source varchar, external_id varchar, disc_id bigint",
    "person": "person_id bigint, name varchar, birth varchar, death varchar, gnd varchar, wikidata varchar, kind varchar",
    "work": "work_id bigint, origin varchar, title varchar, composer_key varchar",
    "mention_work": "mention_id bigint, work_id bigint, method varchar, status varchar",
    "issue": "record_id bigint, label_id bigint, family varchar, catalog_body varchar, uncertain boolean, label_raw varchar, catalog_raw varchar"}


class Catalogue:
    """Collects rows; open() writes them as an export and opens it."""

    def __init__(self, folder):
        self.folder, self.rows, self.discs, self.pairs, self.gnd, self.discogs = folder, {t: [] for t in COLUMNS}, {}, [], [], []

    def record(self, record, source="discogs", number=None, disc=None, label=None):
        """number: (family, number) of the record, the family may be None; label: the ID of its label; disc: its disc, in the build and in the run of lab-discs."""
        self.rows["record"].append((record, source, str(record), disc or record))
        if number:
            self.rows["issue"].append((record, label, *number, False, (number[0] or "label").title(), number[1]))
        self.discs[record] = disc or record

    def mention(self, mention, record, title, *credits, recording=None, matrix=None, confirmed=None, side=None, work=None):
        """credits: (name, category, person_id); work: (work_id, method)."""
        confirmed = recording is not None if confirmed is None else confirmed
        self.rows["mention"].append((mention, record, title, side, recording, matrix, confirmed))
        for i, (name, category, person) in enumerate(credits):
            self.rows["credit"].append((mention, i, name, None, category, person, "authority" if person else None))
        if work:
            self.rows["mention_work"].append((mention, *work, "candidate"))

    def person(self, person, name, gnd=None, birth=None, kind="person"):
        self.rows["person"].append((person, name, birth, None, gnd, None, kind))

    def work(self, work, title, composer=None, origin="local"):
        self.rows["work"].append((work, origin, title, composer))
        if origin == "gnd":
            self.gnd.append({"type": ["MusicalWork"], "gndIdentifier": f"g{work}", "preferredName": title,
                             "firstComposer": [{"label": f"{composer.title()}, Hans", "id": "x/1"}] if composer else []})

    def open(self):
        import duckdb
        db = duckdb.connect()
        folder = self.folder / "build-1"
        folder.mkdir()
        tables = {}
        for table, columns in COLUMNS.items():
            db.execute(f"create table {table} ({columns})")
            marks = ", ".join("?" * len(columns.split(",")))
            for row in self.rows[table]:
                db.execute(f"insert into {table} values ({marks})", row)
            db.execute(f"copy {table} to '{folder / f'{table}.parquet'}' (format parquet)")
            tables[table] = {"rows": len(self.rows[table]), "columns": [c.split()[0] for c in columns.split(", ")]}
        (folder / "manifest.json").write_text(json.dumps({"format": 1, "build": 1, "tables": tables}))
        runs = self.folder / "discs"
        runs.mkdir()
        db.execute("create table discs (record_id bigint, disc_id bigint)")
        db.execute("create table pairs (a bigint, b bigint, verdict varchar, joined boolean, other_sources boolean)")
        for row in self.discs.items():
            db.execute("insert into discs values (?, ?)", row)
        for row in self.pairs:
            db.execute("insert into pairs values (?, ?, ?, ?, ?)", row)
        for name in ("discs", "pairs"):
            db.execute(f"copy {name} to '{runs / f'{name}.parquet'}' (format parquet)")
        db.close()
        with gzip.open(self.folder / "gnd.jsonl.gz", "wt", encoding="utf-8") as out:
            out.writelines(json.dumps(r) + "\n" for r in self.gnd)
        (self.folder / "discogs.jsonl").write_text(
            "".join(json.dumps(r) + "\n" for r in self.discogs or [{"id": "0", "released": None}]), encoding="utf-8")
        from pilot.tasks.common import Paths
        paths = Paths(runs, self.folder / "gnd.jsonl.gz", self.folder / "discogs.jsonl", self.folder / "cache")
        return open_export(folder), paths


@pytest.fixture
def catalogue(tmp_path):
    return Catalogue(tmp_path)
