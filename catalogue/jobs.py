"""Entry point of the Azure Container Apps Job: one pipeline command per execution.

    python -m catalogue.jobs migrate
    python -m catalogue.jobs import <source> <YYYY-MM-DD> [--complete]
    python -m catalogue.jobs persons
    python -m catalogue.jobs fetch-authorities [--kinds K ...] [--limit N]
    python -m catalogue.jobs wikidata
    python -m catalogue.jobs person-names
    python -m catalogue.jobs renormalize [--batch-size N] [--limit N] [--dry-run]
    python -m catalogue.jobs rederive-credits <dnb|discogs> [...]
    python -m catalogue.jobs rederive-sides [--batch-size N] [--limit N] [--dry-run]
    python -m catalogue.jobs backfill-discs
    python -m catalogue.jobs link-unparsed
    python -m catalogue.jobs catalog-keys
    python -m catalogue.jobs disc-candidates
    python -m catalogue.jobs merge-discs [--dry-run] [--limit N]
    python -m catalogue.jobs merge-recordings [--dry-run] [--limit N] [--batch-size N]
    python -m catalogue.jobs fetch-gnd-works
    python -m catalogue.jobs load-works
    python -m catalogue.jobs build-works [--sample N] [--dry-run]
    python -m catalogue.jobs figures
    python -m catalogue.jobs prerender [--limit N]
    python -m catalogue.jobs db-health
    python -m catalogue.jobs rebuild --build N --harvest DATE [--sbn-harvest DATE] [--until STEP] [--resume]
    python -m catalogue.jobs rebuild-export --build N
    python -m catalogue.jobs adopt-rebuild

`rebuild` builds the whole catalogue from the harvests into the database eerc_rebuild on the
same server, in steps that resume (#195, rebuild/job.py); `--until` splits it into several
executions under the job's time limit. `rebuild-export` uploads the live build's grouping, so
it can be compared with another environment's build. Neither touches the catalogue database.
`adopt-rebuild` (one-off, rebuild/adopt.py) drops the catalogue database and renames
eerc_rebuild to catalogue, so website and jobs read the build with their configuration.

`figures` refreshes the stored figures (start and sources pages, and the person and work
counts of the search, catalogue/figures.py). Every job that changes credits, person or work
links, discs or withdrawals ends with this refresh; the command fills the snapshot the first
time and repairs it by hand (e.g. after changing source.publishable).

`prerender` renders page 1 of the heaviest person and work pages into page_cache, which the
website serves (catalogue/prerender.py, #111). It runs after `figures` at the end of every
standard sequence; `--limit N` renders only the first N persons and works (runtime estimate)
and keeps the other stored pages.

`db-health` only reads: it reports sessions, locks, vacuum state and timings of the
database (catalogue/db_health.py) for the Diagnose workflow, takes no lock and exits 0
even when the database cannot be reached.

`import` downloads the named harvest folder from Blob Storage into a temporary
folder first and imports only when every file arrived. All commands that write
hold the pipeline lock, so a second job fails at once instead of interleaving.
`fetch-authorities` is the only command that asks lobid and Wikidata; it writes only
the authority store in Blob Storage, which `wikidata` and `person-names` read.
`fetch-gnd-works` is the only command that asks lobid for GND works; it writes the works
snapshot (works/ in the same container), which `load-works` reads.
Exit code 0 on success, 1 on a known failure (harvest unusable, lock held).
"""

import argparse
import logging
import os
import shlex
import sys
import tempfile
from pathlib import Path

from catalogue import harvest_store

log = logging.getLogger("catalogue.jobs")


def _migrate(_args) -> None:
    from catalogue.db import connect, database_url, pipeline_lock
    from catalogue.db.migrate import apply_migrations, ensure_database
    from catalogue.db.web_role import ensure_web_role_from_env

    url = database_url()
    ensure_database(url)   # the lock needs the database to exist
    # Under the pipeline lock, so a migration never changes the schema
    # under a running import (spec 5.4).
    with connect(url) as conn, pipeline_lock(conn):
        for name in apply_migrations(conn):
            log.info("applied %s", name)
        # The website's read-only role; the job gets its password from Key Vault.
        if ensure_web_role_from_env(conn):
            log.info("web role ok")


def _import(args) -> None:
    from catalogue.importers.__main__ import run

    client = harvest_store.container_client(os.environ.get("HARVEST_CONTAINER", "harvest"))
    with tempfile.TemporaryDirectory(prefix="harvest-") as tmp:
        paths = harvest_store.download_harvest(client, args.date, args.source, Path(tmp))
        log.info("downloaded %s", ", ".join(p.name for p in paths))
        run(args.source, Path(tmp), args.complete)


def _persons(_args) -> None:
    from catalogue import persons

    persons.main()


def _store_client():
    return harvest_store.container_client(os.environ.get("WIKIDATA_CACHE_CONTAINER", "wikidata-cache"))


def _fetch_authorities(args) -> None:
    from catalogue.authorities import __main__ as authorities

    with tempfile.TemporaryDirectory(prefix="authorities-") as tmp:
        authorities.run_fetch(_store_client(), Path(tmp), args.kinds, args.limit)


def _wikidata(_args) -> None:
    from catalogue import wikidata
    from catalogue.authorities import remote

    # Reads the authority store; asks no service and uploads nothing.
    with tempfile.TemporaryDirectory(prefix="authorities-") as tmp:
        remote.download(_store_client(), Path(tmp))
        wikidata.main(Path(tmp))


def _person_names(_args) -> None:
    from catalogue import person_names
    from catalogue.authorities import remote

    with tempfile.TemporaryDirectory(prefix="authorities-") as tmp:
        remote.download(_store_client(), Path(tmp))
        person_names.main(Path(tmp))


def _renormalize(args) -> None:
    from catalogue import renormalize

    argv = ["--batch-size", str(args.batch_size)] + (["--limit", str(args.limit)] if args.limit else [])
    renormalize.main(argv + (["--dry-run"] if args.dry_run else []))


def _rederive_credits(args) -> None:
    from catalogue import rederive_credits

    rederive_credits.run(args.sources)


def _rederive_sides(args) -> None:
    from catalogue import rederive_sides

    rederive_sides.main(["--batch-size", str(args.batch_size)] + (["--dry-run"] if args.dry_run else [])
                        + (["--limit", str(args.limit)] if args.limit is not None else []))


def _backfill_discs(_args) -> None:
    from catalogue import discs

    discs.main([])


def _link_unparsed(_args) -> None:
    from catalogue import link_unparsed

    link_unparsed.main([])


def _catalog_keys(_args) -> None:
    from catalogue import catalog_keys

    catalog_keys.main([])


def _disc_candidates(_args) -> None:
    from catalogue import disc_candidates

    disc_candidates.main([])


def _merge_discs(args) -> None:
    from catalogue import disc_merge

    disc_merge.main((["--dry-run"] if args.dry_run else []) + (["--limit", str(args.limit)] if args.limit is not None else []))


def _merge_recordings(args) -> None:
    from catalogue import merge_recordings

    merge_recordings.main(["--batch-size", str(args.batch_size)] + (["--dry-run"] if args.dry_run else [])
                          + (["--limit", str(args.limit)] if args.limit is not None else []))


def _fetch_gnd_works(_args) -> None:
    from catalogue.works import snapshot

    with tempfile.TemporaryDirectory(prefix="works-") as tmp:
        snapshot.fetch_gnd(Path(tmp))
        snapshot.upload(_store_client(), Path(tmp))


def _load_works(_args) -> None:
    from catalogue.db import connect, pipeline_lock
    from catalogue.figures import refresh_figures
    from catalogue.works import anchors, snapshot

    with tempfile.TemporaryDirectory(prefix="works-") as tmp:
        path = snapshot.download(_store_client(), Path(tmp))
        with connect() as conn, pipeline_lock(conn):
            anchors.run(conn, path)
            # Work pages show titles, GND links and parts from load-works: a new data version
            # lets prerender replace the stored pages (#111).
            refresh_figures(conn)


def _build_works(args) -> None:
    from catalogue.works import build

    build.main((["--sample", str(args.sample)] if args.sample else []) + (["--dry-run"] if args.dry_run else []))


def _figures(_args) -> None:
    from catalogue import figures

    figures.main()


def _prerender(args) -> None:
    from catalogue import prerender

    prerender.main(args.limit)


def _rebuild(args) -> None:
    from rebuild import job

    job.run_job(args)


def _rebuild_export(args) -> None:
    from rebuild import job

    job.run_export_job(args)


def _adopt_rebuild(args) -> None:
    from rebuild import adopt

    adopt.run_job(args)


def _db_health(_args) -> None:
    from catalogue import db_health

    db_health.run()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m catalogue.jobs")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate").set_defaults(func=_migrate)
    imp = commands.add_parser("import")
    imp.add_argument("source", choices=sorted(harvest_store.REQUIRED_FILES))
    imp.add_argument("date", help="harvest folder, YYYY-MM-DD")
    imp.add_argument("--complete", action="store_true", help="withdraw records missing from this harvest")
    imp.set_defaults(func=_import)
    commands.add_parser("persons").set_defaults(func=_persons)
    from catalogue.authorities.fetch import STEPS
    fetch = commands.add_parser("fetch-authorities")
    fetch.add_argument("--kinds", nargs="+", choices=STEPS, default=list(STEPS))
    fetch.add_argument("--limit", type=int)
    fetch.set_defaults(func=_fetch_authorities)
    commands.add_parser("wikidata").set_defaults(func=_wikidata)
    commands.add_parser("person-names").set_defaults(func=_person_names)
    renorm = commands.add_parser("renormalize")
    renorm.add_argument("--batch-size", type=int, default=2000, help="recordings per commit")
    renorm.add_argument("--limit", type=int, help="only N stale mentions (runtime estimate)")
    renorm.add_argument("--dry-run", action="store_true", help="roll every batch back, write nothing")
    renorm.set_defaults(func=_renormalize)
    rederive = commands.add_parser("rederive-credits")
    rederive.add_argument("sources", nargs="+", choices=["dnb", "discogs"])
    rederive.set_defaults(func=_rederive_credits)
    sides = commands.add_parser("rederive-sides")
    sides.add_argument("--batch-size", type=int, default=1000, help="records per commit")
    sides.add_argument("--limit", type=int, help="only the first N Discogs records by id (runtime estimate)")
    sides.add_argument("--dry-run", action="store_true", help="roll every batch back, write nothing")
    sides.set_defaults(func=_rederive_sides)
    commands.add_parser("backfill-discs").set_defaults(func=_backfill_discs)
    commands.add_parser("link-unparsed").set_defaults(func=_link_unparsed)
    commands.add_parser("catalog-keys").set_defaults(func=_catalog_keys)
    commands.add_parser("disc-candidates").set_defaults(func=_disc_candidates)
    merge_discs = commands.add_parser("merge-discs")
    merge_discs.add_argument("--dry-run", action="store_true", help="compute and report, write nothing")
    merge_discs.add_argument("--limit", type=int, help="only the first N records by id (runtime estimate; needs --dry-run)")
    merge_discs.set_defaults(func=_merge_discs)
    merge_recs = commands.add_parser("merge-recordings")
    merge_recs.add_argument("--dry-run", action="store_true", help="roll every batch back, write nothing")
    merge_recs.add_argument("--limit", type=int, help="only N candidate pairs (runtime estimate; needs --dry-run)")
    merge_recs.add_argument("--batch-size", type=int, default=5000, help="groups per commit")
    merge_recs.set_defaults(func=_merge_recordings)
    commands.add_parser("fetch-gnd-works").set_defaults(func=_fetch_gnd_works)
    commands.add_parser("load-works").set_defaults(func=_load_works)
    build_works = commands.add_parser("build-works")
    build_works.add_argument("--sample", type=int, help="only N random mentions (runtime estimate)")
    build_works.add_argument("--dry-run", action="store_true", help="compute, write nothing")
    build_works.set_defaults(func=_build_works)
    commands.add_parser("figures").set_defaults(func=_figures)
    pre = commands.add_parser("prerender")
    pre.add_argument("--limit", type=int, help="only the first N persons and works (runtime estimate)")
    pre.set_defaults(func=_prerender)
    commands.add_parser("db-health").set_defaults(func=_db_health)
    from rebuild.build import STEPS as REBUILD_STEPS
    rebuild = commands.add_parser("rebuild", help="build the whole catalogue from the harvests into eerc_rebuild")
    rebuild.add_argument("--build", type=int, required=True, help="build number (each number is used once)")
    rebuild.add_argument("--harvest", required=True, help="harvest folder YYYY-MM-DD of every source")
    rebuild.add_argument("--sbn-harvest", help="SBN's own harvest folder YYYY-MM-DD (default: --harvest)")
    rebuild.add_argument("--until", choices=REBUILD_STEPS, help="stop after this step (continue with --resume)")
    rebuild.add_argument("--resume", action="store_true", help="skip the steps of this build already done")
    rebuild.set_defaults(func=_rebuild)
    export = commands.add_parser("rebuild-export", help="the live build's grouping to Blob Storage")
    export.add_argument("--build", type=int, required=True, help="the live build's number")
    export.set_defaults(func=_rebuild_export)
    commands.add_parser("adopt-rebuild", help="one-off: eerc_rebuild replaces the catalogue database").set_defaults(
        func=_adopt_rebuild)
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # The Azure SDK logs every request (each download chunk, with all headers)
    # at INFO; only its warnings belong in the job log.
    logging.getLogger("azure").setLevel(logging.WARNING)
    if argv is None:
        argv = sys.argv[1:]
    # "az containerapp job start --args" cannot pass a value like "--complete"
    # (az reads it as its own option), so run_job.sh passes the whole command
    # line as one string: split it here.
    if len(argv) == 1 and " " in argv[0]:
        argv = shlex.split(argv[0])
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command in ("merge-discs", "merge-recordings") and args.limit is not None and not args.dry_run:
        parser.error(f"{args.command}: --limit needs --dry-run")
    log.info("command: %s", " ".join(argv))
    try:
        args.func(args)
    except harvest_store.HarvestError as exc:
        log.error("harvest unusable, nothing imported: %s", exc)
        return 1
    except RuntimeError as exc:   # e.g. the pipeline lock is held by another run
        log.error("%s", exc)
        return 1
    log.info("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
