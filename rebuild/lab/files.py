"""The files of the rule lab: DuckDB sessions and finished exports."""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

FORMAT = 1
MANIFEST = "manifest.json"
PART = ".part"
FETCH = 50_000
SESSION = "set memory_limit = '900MB'; set threads = 3"   # the laptop has little free memory


class LabFilesError(RuntimeError):
    """A folder that is no complete export, or runs that do not belong together."""


def quoted(path: Path) -> str:
    """A path as an SQL string."""
    return "'" + str(path).replace("'", "''") + "'"


def duckdb_session(temp: Path):
    """An in-memory DuckDB database with the lab's limits; what does not fit goes to the folder temp."""
    import duckdb
    db = duckdb.connect()
    db.execute(SESSION)
    db.execute(f"set temp_directory = {quoted(temp)}")
    return db


@dataclass
class Export:
    """A finished export: one DuckDB view per table."""
    folder: Path
    manifest: dict
    db: object

    def rows(self, sql: str) -> Iterator[dict]:
        """The rows as dicts, fetched in batches with a cursor of its own (temp tables are not seen
        by it, tables are)."""
        cursor = self.db.cursor().execute(sql)
        names = [d[0] for d in cursor.description]
        while batch := cursor.fetchmany(FETCH):
            for row in batch:
                yield dict(zip(names, row))

    def __enter__(self) -> "Export":
        return self

    def __exit__(self, *exc) -> None:
        self.db.close()


def open_export(folder: Path) -> Export:
    """Open a finished export; LabFilesError for anything else."""
    folder = Path(folder)
    if folder.suffix == PART:
        raise LabFilesError(f"{folder} is not finished: the export stopped half-way")
    path = folder / MANIFEST
    if not path.exists():
        raise LabFilesError(f"{folder} has no {MANIFEST}: not a finished export")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("format") != FORMAT:
        raise LabFilesError(f"{folder} has format {manifest.get('format')}, this code reads format {FORMAT}")
    missing = [t for t in manifest["tables"] if not (folder / f"{t}.parquet").exists()]
    if missing:
        raise LabFilesError(f"{folder} lacks the files of {', '.join(missing)}")
    cache = folder / "cache"
    cache.mkdir(exist_ok=True)      # DuckDB creates its own folder in it, but not this one
    db = duckdb_session(cache / "duckdb")
    for table in manifest["tables"]:
        db.execute(f"create view {table} as from read_parquet({quoted(folder / f'{table}.parquet')})")
    return Export(folder, manifest, db)


def require(export: Export, columns: dict[str, set[str]]) -> None:
    """LabFilesError when the export was written before these columns were part of it."""
    tables = export.manifest["tables"]
    missing = sorted(f"{table}.{column}" for table, names in columns.items()
                     for column in names - set(tables.get(table, {}).get("columns", ())))
    if missing:
        raise LabFilesError(f"{export.folder} lacks {', '.join(missing)}: make a new export with lab-export")
