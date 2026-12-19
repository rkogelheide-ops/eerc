"""The frozen baseline: today's catalogue, restricted to each sample's records, saved in core.

python -m rebuild baseline --samples /data/rebuild/samples

Reads `catalogue` (CATALOGUE_DATABASE_URL) with a statement timeout, writing nothing there, and saves one snapshot per sample file as "baseline:<sample>" in eerc_rebuild's
schema core. It refuses to overwrite an existing baseline: every build is compared with the
same state of today's catalogue.
"""

import logging
from pathlib import Path

from catalogue.db import connect
from catalogue.db.migrate import ensure_database
from rebuild.cli import command
from rebuild.db import connect_build, rebuild_url
from rebuild.samples import read_sample
from rebuild.snapshot import CORE_DDL as SNAPSHOT_DDL, save_snapshot, snapshot
from rebuild.state import ensure_core

log = logging.getLogger(__name__)

TIMEOUT_MS = 30 * 60 * 1000


def baseline_name(sample: str) -> str:
    return f"baseline:{sample}"


def existing(conn) -> set[str]:
    return {r["name"] for r in conn.execute("select distinct name from core.snapshot_member")}


def freeze(catalogue_url: str | None, url: str, samples: list[Path]) -> dict[str, int]:
    """Snapshot the sample records of the catalogue into core; returns members per sample."""
    ensure_database(rebuild_url(url))
    with connect_build("core", url) as core:
        ensure_core(core)
        core.execute(SNAPSHOT_DDL)
        core.commit()
        taken = existing(core) & {baseline_name(s.stem) for s in samples}
    if taken:
        raise SystemExit(f"baseline exists already: {sorted(taken)}")
    out = {}
    for sample in samples:
        keys = read_sample(sample)
        # Not a read-only transaction: the restricted snapshot needs a temporary table. It writes
        # nothing else and ends with a rollback.
        with connect(catalogue_url) as cat:   # an `options` argument would replace one in the URL
            cat.execute(f"set statement_timeout = {TIMEOUT_MS}")
            cat.execute("set max_parallel_workers_per_gather = 0")   # 64 MB /dev/shm
            snap = snapshot(cat, keys)
        with connect_build("core", url) as core:
            save_snapshot(core, baseline_name(sample.stem), snap)
            core.commit()
        out[sample.stem] = len(snap.groups["disc"])
        log.info("baseline %s: %d records", sample.stem, out[sample.stem])
    return out


def run(args) -> None:
    samples = sorted(Path(args.samples).glob("*.txt"))
    print(freeze(None, rebuild_url(), samples))


def _arguments(parser) -> None:
    parser.add_argument("--samples", type=Path, default=Path("/data/rebuild/samples"))


run.arguments = _arguments
command("baseline")(run)
