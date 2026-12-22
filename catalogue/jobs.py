"""Entry point of the Azure Container Apps Job: one pipeline command per execution.

    python -m catalogue.jobs migrate
    python -m catalogue.jobs fetch-authorities [--kinds K ...] [--limit N]
    python -m catalogue.jobs fetch-gnd-works
    python -m catalogue.jobs fetch-gnd-persons
    python -m catalogue.jobs rebuild --build N --harvest DATE [--sbn-harvest DATE] [--until STEP] [--resume]
    python -m catalogue.jobs rebuild-export --build N
    python -m catalogue.jobs figures
    python -m catalogue.jobs prerender [--limit N]
    python -m catalogue.jobs db-health

The catalogue is built as a whole from the raw harvests and the reference data (#195,
rebuild/): `rebuild` builds into a schema build_<N> of the catalogue database, in steps that
resume (rebuild/job.py), and at the end makes it the schema `live` the website reads; `--until`
splits it into several executions under the job's time limit. `rebuild-export` uploads the
live build's grouping, so it can be compared with another environment's build.

The reference data are fetched in steps of their own, never during a build:
`fetch-authorities` is the only command that asks lobid and Wikidata; it writes the authority
store in Blob Storage. `fetch-gnd-works` is the only command that asks lobid for GND works; it
writes the works snapshot (works/ in the same container). `fetch-gnd-persons` writes the
snapshot of the GND's music persons (persons/, catalogue.gnd_snapshots, #136). The build reads
all three.

`migrate` applies pending migrations to the live schema (the database's search path) and
keeps the website's read-only role.

`figures` refreshes the stored figures of the live build (start and sources pages, and the
person and work counts of the search, catalogue/figures.py); a build computes them itself, the
command repairs them by hand.

`prerender` renders page 1 of the heaviest person and work pages into page_cache, which the
website serves (catalogue/prerender.py, #111); `--limit N` renders only the first N persons
and works (runtime estimate) and keeps the other stored pages.

`db-health` only reads: it reports sessions, locks, vacuum state and timings of the
database (catalogue/db_health.py) for the Diagnose workflow, takes no lock and exits 0
even when the database cannot be reached.

Exit code 0 on success, 1 on a known failure (e.g. the pipeline lock is held).
"""

import argparse
import logging
import shlex
import sys
import tempfile
from pathlib import Path

log = logging.getLogger("catalogue.jobs")


def _migrate(_args) -> None:
    from catalogue.db import connect, database_url, pipeline_lock
    from catalogue.db.migrate import apply_migrations, ensure_database
    from catalogue.db.web_role import ensure_web_role_from_env

    url = database_url()
    ensure_database(url)   # the lock needs the database to exist
    # Under the pipeline lock, so a migration never changes the schema
    # under a running job (spec 5.4).
    with connect(url) as conn, pipeline_lock(conn):
        for name in apply_migrations(conn):
            log.info("applied %s", name)
        # The website's read-only role; the job gets its password from Key Vault.
        if ensure_web_role_from_env(conn):
            log.info("web role ok")


def _store_client():
    import os

    from catalogue import harvest_store

    return harvest_store.container_client(os.environ.get("WIKIDATA_CACHE_CONTAINER", "wikidata-cache"))


def _fetch_authorities(args) -> None:
    from catalogue.authorities import __main__ as authorities

    with tempfile.TemporaryDirectory(prefix="authorities-") as tmp:
        authorities.run_fetch(_store_client(), Path(tmp), args.kinds, args.limit)


def _fetch_gnd_works(_args) -> None:
    from catalogue.works import snapshot

    with tempfile.TemporaryDirectory(prefix="works-") as tmp:
        snapshot.fetch_gnd(Path(tmp))
        snapshot.upload(_store_client(), Path(tmp))


def _fetch_gnd_persons(_args) -> None:
    from catalogue import gnd_snapshots

    with tempfile.TemporaryDirectory(prefix="persons-") as tmp:
        gnd_snapshots.fetch(gnd_snapshots.PERSONS, Path(tmp))
        gnd_snapshots.upload(gnd_snapshots.PERSONS, _store_client(), Path(tmp))


def _rebuild(args) -> None:
    from rebuild import job

    job.run_job(args)


def _rebuild_export(args) -> None:
    from rebuild import job

    job.run_export_job(args)


def _figures(_args) -> None:
    from catalogue import figures

    figures.main()


def _prerender(args) -> None:
    from catalogue import prerender

    prerender.main(args.limit)


def _db_health(_args) -> None:
    from catalogue import db_health

    db_health.run()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m catalogue.jobs")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate").set_defaults(func=_migrate)
    from catalogue.authorities.fetch import STEPS
    fetch = commands.add_parser("fetch-authorities")
    fetch.add_argument("--kinds", nargs="+", choices=STEPS, default=list(STEPS))
    fetch.add_argument("--limit", type=int)
    fetch.set_defaults(func=_fetch_authorities)
    commands.add_parser("fetch-gnd-works").set_defaults(func=_fetch_gnd_works)
    commands.add_parser("fetch-gnd-persons").set_defaults(func=_fetch_gnd_persons)
    from rebuild.build import STEPS as REBUILD_STEPS
    rebuild = commands.add_parser("rebuild", help="build the whole catalogue from the harvests")
    rebuild.add_argument("--build", type=int, required=True, help="build number (each number is used once)")
    rebuild.add_argument("--harvest", required=True, help="harvest folder YYYY-MM-DD of every source")
    rebuild.add_argument("--sbn-harvest", help="SBN's own harvest folder YYYY-MM-DD (default: --harvest)")
    rebuild.add_argument("--until", choices=REBUILD_STEPS, help="stop after this step (continue with --resume)")
    rebuild.add_argument("--resume", action="store_true", help="skip the steps of this build already done")
    rebuild.set_defaults(func=_rebuild)
    export = commands.add_parser("rebuild-export", help="the live build's grouping to Blob Storage")
    export.add_argument("--build", type=int, required=True, help="the live build's number")
    export.set_defaults(func=_rebuild_export)
    commands.add_parser("figures").set_defaults(func=_figures)
    pre = commands.add_parser("prerender")
    pre.add_argument("--limit", type=int, help="only the first N persons and works (runtime estimate)")
    pre.set_defaults(func=_prerender)
    commands.add_parser("db-health").set_defaults(func=_db_health)
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # The Azure SDK logs every request (each download chunk, with all headers)
    # at INFO; only its warnings belong in the job log.
    logging.getLogger("azure").setLevel(logging.WARNING)
    if argv is None:
        argv = sys.argv[1:]
    # "az containerapp job start --args" cannot pass a value like "--resume"
    # (az reads it as its own option), so run_job.sh passes the whole command
    # line as one string: split it here.
    if len(argv) == 1 and " " in argv[0]:
        argv = shlex.split(argv[0])
    args = _parser().parse_args(argv)
    log.info("command: %s", " ".join(argv))
    try:
        args.func(args)
    except RuntimeError as exc:   # e.g. the pipeline lock is held by another run
        log.error("%s", exc)
        return 1
    log.info("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
