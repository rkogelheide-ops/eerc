"""Command line for the authority store (uses HARVEST_ACCOUNT_URL and az login / managed identity).

    python -m catalogue.authorities pull [--dir D]
        download the store into D (default .cache/authorities) for local wikidata and
        person-names runs
    python -m catalogue.authorities fetch [--dir D] [--kinds K ...] [--limit N]
        ask lobid and Wikidata for what the store lacks and upload the answers (every
        10 minutes and at the end); needs CATALOGUE_DATABASE_URL. On the laptop only with
        the owner's OK (AGENTS.md); normally it runs as the fetch-authorities job.
    python -m catalogue.authorities takeover [--dir D] [--container] FOLDER ...
        one time: take the old caches (the folders, and with --container the old blobs
        gnd/ bnf/ isni/ discogs/ person-names/ of the container) into the store and upload it

The container is WIKIDATA_CACHE_CONTAINER (default wikidata-cache), prefix authorities/.
"""

import argparse
import logging
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from catalogue.authorities import remote
from catalogue.authorities.fetch import STEPS, fetch_authorities
from catalogue.authorities.store import KINDS, AuthorityStore
from catalogue.authorities.takeover import take_over

log = logging.getLogger("catalogue.authorities")
DEFAULT_STORE = Path(".cache/authorities")
OLD_PREFIXES = ("gnd/", "bnf/", "isni/", "discogs/", "person-names/")


def container_client():
    from catalogue import harvest_store
    return harvest_store.container_client(os.environ.get("WIKIDATA_CACHE_CONTAINER", "wikidata-cache"))


class _Uploader:
    """Uploads the store files that changed since the last download or upload."""

    def __init__(self, client, folder: Path, store_holder: dict):
        self.client, self.folder, self.holder = client, Path(folder), store_holder
        self.etags = remote.download(client, self.folder)
        self.sent = self._contents()

    def _contents(self) -> dict[str, bytes]:
        return {n: (self.folder / n).read_bytes() for n in remote.FILES if (self.folder / n).exists()}

    def __call__(self) -> None:
        now = self._contents()
        changed = [n for n, data in now.items() if self.sent.get(n) != data]
        if not changed:
            return
        self.etags = remote.upload(self.client, self.folder, self.etags, changed)
        self.sent = self._contents()
        # A conflict merged other writers' answers into the files: read them again.
        store = self.holder.get("store")
        if store is not None:
            for kind in KINDS:
                store.reload(kind)
        log.info("uploaded %s", ", ".join(changed))


def run_fetch(client, folder: Path, steps=STEPS, limit: int | None = None, conn=None) -> dict:
    holder: dict = {}
    upload = _Uploader(client, folder, holder)
    store = holder["store"] = AuthorityStore(folder)

    def fetch(c):
        return fetch_authorities(c, store, today=datetime.now(timezone.utc).date(), steps=list(steps),
                                 limit=limit, checkpoint=upload)

    if conn is not None:
        stats = fetch(conn)
    else:
        from catalogue.db import connect
        with connect() as c:
            stats = fetch(c)
    upload()
    print("fetch-authorities:", stats)
    return stats


def _download_old(client, dest: Path) -> None:
    """The old cache blobs, with each file dated like its blob."""
    for blob in client.list_blobs():
        if not blob.name.startswith(OLD_PREFIXES):
            continue
        target = dest / blob.name
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "wb") as stream:
            client.download_blob(blob.name).readinto(stream)
        stamp = blob.last_modified.timestamp()
        os.utime(target, (stamp, stamp))


def run_takeover(client, folder: Path, folders: list[Path], container: bool = False) -> dict:
    upload = _Uploader(client, folder, {})
    store = AuthorityStore(folder)
    with tempfile.TemporaryDirectory(prefix="authority-takeover-") as tmp:
        sources = list(folders)
        if container:
            _download_old(client, Path(tmp))
            sources.append(Path(tmp))
        counts = take_over(store, sources)
    upload()
    print("takeover:", counts)
    return counts


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m catalogue.authorities")
    commands = p.add_subparsers(dest="command", required=True)
    for name in ("pull", "fetch", "takeover"):
        sub = commands.add_parser(name)
        sub.add_argument("--dir", type=Path, default=DEFAULT_STORE, help="local store folder")
    fetch = commands.choices["fetch"]
    fetch.add_argument("--kinds", nargs="+", choices=STEPS, default=list(STEPS), help="steps to run")
    fetch.add_argument("--limit", type=int, help="ask at most N IDs per step (runtime measurement)")
    takeover = commands.choices["takeover"]
    takeover.add_argument("--container", action="store_true", help="also take the container's old cache blobs")
    takeover.add_argument("folders", nargs="*", type=Path, help="old local cache folders")
    return p


def main(argv: list[str] | None = None, client=None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("azure").setLevel(logging.WARNING)
    args = parser().parse_args(argv)
    client = client or container_client()
    if args.command == "pull":
        remote.download(client, args.dir)
        print(f"authority store downloaded to {args.dir}")
    elif args.command == "fetch":
        run_fetch(client, args.dir, args.kinds, args.limit)
    else:
        run_takeover(client, args.dir, args.folders, args.container)


if __name__ == "__main__":
    main()
