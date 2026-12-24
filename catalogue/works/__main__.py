"""Local CLI of the work level (in Azure the same steps run as jobs, see catalogue/jobs.py).

    python -m catalogue.works fetch <dir>                 GND works snapshot from lobid into <dir>
    python -m catalogue.works load <dir>                  load the snapshot in <dir> into the work tables
    python -m catalogue.works build [--sample N] [--dry-run]
    python -m catalogue.works merge-duplicates [--dry-run] [--without duplicates]
    python -m catalogue.works report recall <testlist.csv>
    python -m catalogue.works report sample <method> [--n 30]
    python -m catalogue.works report rematch <parts|local|all> [--n 30] [--variants CSV]

Uses CATALOGUE_DATABASE_URL. fetch makes network requests (owner's OK before running it
from the laptop, AGENTS.md); load and build hold the pipeline lock.
"""

import argparse
import logging
import sys
from pathlib import Path


def _fetch(args) -> None:
    from catalogue.works import snapshot

    snapshot.fetch_gnd(Path(args.dir))


def _load(args) -> None:
    from catalogue.db import connect, pipeline_lock
    from catalogue.works import anchors, snapshot

    with connect() as conn, pipeline_lock(conn):
        anchors.run(conn, Path(args.dir) / snapshot.SNAPSHOT_FILE)


def _build(args) -> None:
    from catalogue.works import build

    argv = (["--sample", str(args.sample)] if args.sample else []) + (["--dry-run"] if args.dry_run else [])
    print(build.main(argv))


def _merge_duplicates(args) -> None:
    from catalogue.db import connect, pipeline_lock
    from catalogue.works import duplicates, rules

    enabled = rules.parse_without(args.without)
    if "duplicates" not in enabled:
        print("rule 'duplicates' is left out: nothing to do")
        return
    with connect() as conn, pipeline_lock(conn):
        pairs = duplicates.plan_merges(duplicates.load_anchors(conn))
        if args.dry_run:
            print(f"{len(pairs)} duplicate works would be merged")
            for keep, drop in pairs[:20]:
                print(f"  {drop} -> {keep}")
            return
        print(f"{duplicates.merge_all(conn, pairs)} duplicate works merged")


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
    load = commands.add_parser("load")
    load.add_argument("dir")
    load.set_defaults(func=_load)
    build = commands.add_parser("build")
    build.add_argument("--sample", type=int)
    build.add_argument("--dry-run", action="store_true")
    build.set_defaults(func=_build)
    merge = commands.add_parser("merge-duplicates")
    merge.add_argument("--dry-run", action="store_true")
    # only the duplicates rule acts on a merge; other names would be accepted and do nothing
    merge.add_argument("--without", action="append", default=[], choices=["duplicates"])
    merge.set_defaults(func=_merge_duplicates)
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
