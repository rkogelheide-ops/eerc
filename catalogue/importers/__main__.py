"""CLI: python -m catalogue.importers {slub,dnb,bnf,discogs} <data_dir> [--complete]

--complete: every query part of the harvest has finished, so records missing
from the data are withdrawn. Without it the run is partial and withdraws nothing.
"""

import argparse
from pathlib import Path

from catalogue.db import connect
from catalogue.importers import bnf, discogs, dnb, slub
from catalogue.importers.flow import run_import

IMPORTERS = {m.SOURCE_CODE: m for m in (slub, dnb, bnf, discogs)}


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m catalogue.importers")
    parser.add_argument("source", choices=sorted(IMPORTERS))
    parser.add_argument("data_dir", type=Path)
    parser.add_argument("--complete", action="store_true", help="withdraw records missing from this run")
    args = parser.parse_args()
    importer = IMPORTERS[args.source]
    with connect() as conn:
        stats = run_import(conn, importer, importer.read(args.data_dir), complete=args.complete)
    print(stats)


if __name__ == "__main__":
    main()
