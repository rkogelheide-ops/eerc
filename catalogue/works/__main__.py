"""Local CLI of the work level.

    python -m catalogue.works fetch <dir>                 GND works snapshot from lobid into <dir>
    python -m catalogue.works report recall <testlist.csv>
    python -m catalogue.works report sample <method> [--n 30]
    python -m catalogue.works report rematch <parts|local|all> [--n 30] [--variants CSV]

Uses CATALOGUE_DATABASE_URL. fetch makes network requests (owner's OK before running it
from the laptop, AGENTS.md).
"""

import argparse
import logging
import sys
from pathlib import Path


def _fetch(args) -> None:
    from catalogue.works import snapshot

    snapshot.fetch_gnd(Path(args.dir))


def _report(args) -> None:
    from catalogue.db import connect
    from catalogue.works import evaluate

    with connect() as conn:
        if args.kind == "recall":
            print(evaluate.render(evaluate.recall(conn, Path(args.arg))))
        elif args.kind == "rematch":
            learned = []
            if args.variants:
                from catalogue.works import reviewed
                learned = reviewed.learned_rows(conn, Path(args.variants))
            print(evaluate.render_rematch(evaluate.rematch(conn, scope=args.arg, n=args.n, learned=learned)))
        else:
            print(evaluate.render_samples(evaluate.sample(conn, args.arg, n=args.n)))


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m catalogue.works")
    commands = p.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("fetch")
    fetch.add_argument("dir")
    fetch.set_defaults(func=_fetch)
    report = commands.add_parser("report")
    report.add_argument("kind", choices=["recall", "sample", "rematch"])
    report.add_argument("arg", help="recall: test list CSV; sample: link method; rematch: parts, local or all")
    report.add_argument("--n", type=int, default=30)
    report.add_argument("--variants", help="rematch: a work title variants CSV to try (not loaded)")
    report.set_defaults(func=_report)
    return p


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    args = parser().parse_args(argv)
    args.func(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
