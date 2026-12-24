"""Local CLI of the CCE MVP (#71). Reads files only, except `measure`, which reads the database.

    python -m catalogue.cce parse <cce_dir>                     snapshot, failed entries, quality figures
    python -m catalogue.cce sample <cce_dir> [--n 200] [--seed 1]   entries for the agent review
    python -m catalogue.cce measure <cce_dir> [--sample N] [--seed 1] [--us-only] [--testlist CSV --pieces a,b]
                                                                read-only report (CATALOGUE_DATABASE_URL)

<cce_dir> holds volumes.tsv and djvu_txt/ (see docs/superpowers/specs/2026-12-24-cce-measure-design.md).
"""

import argparse
import logging
import sys
from pathlib import Path


def _parse(args) -> None:
    from catalogue.cce import quality, snapshot

    result = snapshot.parse_all(Path(args.dir))
    snapshot.write(result, Path(args.dir))
    print(quality.render(result.quality, result.two_scan))


def _sample(args) -> None:
    from catalogue.cce import snapshot

    print(snapshot.sample(Path(args.dir), args.n, args.seed))


def _measure(args) -> None:
    from catalogue.cce import measure

    print(measure.main(Path(args.dir), sample=args.sample, seed=args.seed, us_only=args.us_only,
                       testlist=Path(args.testlist) if args.testlist else None,
                       testlist_pieces=set(args.pieces.split(",")) if args.pieces else None))


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(prog="python -m catalogue.cce")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("parse")
    p.add_argument("dir")
    p.set_defaults(func=_parse)
    p = sub.add_parser("sample")
    p.add_argument("dir")
    p.add_argument("--n", type=int, default=200)
    p.add_argument("--seed", type=int, default=1)
    p.set_defaults(func=_sample)
    p = sub.add_parser("measure")
    p.add_argument("dir")
    p.add_argument("--sample", type=int)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--us-only", action="store_true", help="only sides on US labels")
    p.add_argument("--testlist", help="works test list CSV (#67)")
    p.add_argument("--pieces", help="comma-separated test-list pieces to evaluate")
    p.set_defaults(func=_measure)
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main(sys.argv[1:])
