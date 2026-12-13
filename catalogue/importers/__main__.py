"""CLI: python -m catalogue.importers {slub,dnb,bnf,discogs,sbn} <data_dir> [--complete]

--complete: every query part of the harvest has finished, so records missing
from the data are withdrawn. Without it the run is partial and withdraws nothing.

After the import, persons are created from new authority IDs and credits are
linked to them: re-derived records lose their person links, so this step is part
of every import. Credits without IDs on the recordings and source records the run
touched are then linked by name (catalogue.name_linking); the source records cover
mentions without a recording. Finally the public figures are stored again.
"""

import argparse
from pathlib import Path

from catalogue.db import connect, pipeline_lock
from catalogue.figures import refresh_figures
from catalogue.importers import bnf, discogs, dnb, sbn, slub
from catalogue.importers.flow import RunStats, run_import
from catalogue.name_linking import link_by_name
from catalogue.persons import create_persons_from_hints, resolve_credits

IMPORTERS = {m.SOURCE_CODE: m for m in (slub, dnb, bnf, discogs, sbn)}
# Harvests that write a marker when every query finished; --complete needs it.
DONE_MARKERS = {"sbn": "sbn_done.json"}


def run(source: str, data_dir: Path, complete: bool) -> RunStats:
    """Import one source from data_dir, then resolve persons, link by name and store the figures.

    Holds the pipeline lock; raises RuntimeError at once if another run holds it.
    """
    importer = IMPORTERS[source]
    marker = DONE_MARKERS.get(source)
    if complete and marker and not (Path(data_dir) / marker).exists():
        raise RuntimeError(f"{source}: --complete needs {marker} (the harvest has not finished)")
    with connect() as conn, pipeline_lock(conn):
        stats = run_import(conn, importer, importer.read(data_dir), complete=complete)
        print(stats)
        print("persons created:", create_persons_from_hints(conn), "credits linked:", resolve_credits(conn))
        print("linked by name:", link_by_name(conn, stats.recordings, stats.source_records))
        refresh_figures(conn)
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m catalogue.importers")
    parser.add_argument("source", choices=sorted(IMPORTERS))
    parser.add_argument("data_dir", type=Path)
    parser.add_argument("--complete", action="store_true", help="withdraw records missing from this run")
    args = parser.parse_args()
    run(args.source, args.data_dir, args.complete)


if __name__ == "__main__":
    main()
