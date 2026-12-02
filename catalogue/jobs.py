"""Entry point of the Azure Container Apps Job: one pipeline command per execution.

    python -m catalogue.jobs migrate
    python -m catalogue.jobs import <source> <YYYY-MM-DD> [--complete]
    python -m catalogue.jobs persons
    python -m catalogue.jobs wikidata
    python -m catalogue.jobs person-names
    python -m catalogue.jobs renormalize
    python -m catalogue.jobs rederive-credits <dnb|discogs> [...]

`import` downloads the named harvest folder from Blob Storage into a temporary
folder first and imports only when every file arrived. All commands that write
hold the pipeline lock, so a second job fails at once instead of interleaving.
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

    url = database_url()
    ensure_database(url)   # the lock needs the database to exist
    # Under the pipeline lock, so a migration never changes the schema
    # under a running import (spec 5.4).
    with connect(url) as conn, pipeline_lock(conn):
        for name in apply_migrations(conn):
            log.info("applied %s", name)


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


def _wikidata(_args) -> None:
    from catalogue import wikidata

    client = harvest_store.container_client(os.environ.get("WIKIDATA_CACHE_CONTAINER", "wikidata-cache"))
    with tempfile.TemporaryDirectory(prefix="wikidata-cache-") as tmp:
        cache = Path(tmp)
        log.info("cache files downloaded: %d", harvest_store.sync_down(client, cache, exclude_prefix="person-names/"))
        try:
            wikidata.main(cache)
        finally:
            # Keep what was fetched even if the run failed halfway; the cache only grows.
            log.info("cache files uploaded: %d", harvest_store.sync_up(client, cache, exclude_prefix="person-names/"))


def _person_names(_args) -> None:
    from catalogue import person_names

    # Same Blob container as the Wikidata cache, in its own folder.
    prefix = "person-names/"
    name_map = prefix + person_names.GND_MAP
    client = harvest_store.container_client(os.environ.get("WIKIDATA_CACHE_CONTAINER", "wikidata-cache"))
    # Once the GND answers are in the map file, the per-ID files of the first version
    # (gnd-<id>.json, about 17,000) are not needed any more: leave them in the container.
    has_map = any(b.name == name_map for b in client.list_blobs(name_starts_with=name_map))
    per_id = (lambda name: name.startswith(prefix + "gnd-") and name != name_map) if has_map else None
    with tempfile.TemporaryDirectory(prefix="person-names-") as tmp:
        log.info("cache files downloaded: %d", harvest_store.sync_down(client, Path(tmp), prefix, skip=per_id))
        try:
            person_names.main(Path(tmp) / "person-names")
        finally:
            log.info("cache files uploaded: %d",
                     harvest_store.sync_up(client, Path(tmp), prefix, replace={name_map}))


def _renormalize(_args) -> None:
    from catalogue import renormalize

    renormalize.main()


def _rederive_credits(args) -> None:
    from catalogue import rederive_credits

    rederive_credits.run(args.sources)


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
    commands.add_parser("wikidata").set_defaults(func=_wikidata)
    commands.add_parser("person-names").set_defaults(func=_person_names)
    commands.add_parser("renormalize").set_defaults(func=_renormalize)
    rederive = commands.add_parser("rederive-credits")
    rederive.add_argument("sources", nargs="+", choices=["dnb", "discogs"])
    rederive.set_defaults(func=_rederive_credits)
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
    args = _parser().parse_args(argv)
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
