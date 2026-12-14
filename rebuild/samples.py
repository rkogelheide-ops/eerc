"""The prototype's samples: sets of record keys ("<source code>:<external id>").

S1 takes a random share of every source. S2 takes whole blocks: a record's block is the
matrix family of its first issue, else its registry label, else its cleaned raw label.
Today's cross-label merges (recording_link) join recordings of *different* families, so the
blocks whose records share a merged recording are joined into one block (join_blocks):
otherwise a sample would cut exactly the pairs stage B4 merges. Records without any issue
form no block; S2 takes the same share of them at random. S3 is every record in the blocks
that hold a label of the gate's dissertation tables, and S2 leaves those blocks out.
"""

import json
import logging
import random
from collections import defaultdict
from collections.abc import Iterable, Iterator
from pathlib import Path

from catalogue.db import connect
from catalogue.gate.rows import TABLES, read_table
from catalogue.importers.model import SourceRecord
from catalogue.labels import Registry, clean_label, default_registry
from rebuild.cli import command

log = logging.getLogger(__name__)

SEED = 195
NO_BLOCK = "none"


def block_key(family: str | None, label_id: int | None, label_raw: str | None) -> str:
    if family:
        return f"family:{family}"
    if label_id is not None:
        return f"label:{label_id}"
    clean = clean_label(label_raw)
    if label_raw is None or clean.placeholder or not clean.name:
        return NO_BLOCK
    return f"raw:{clean.scope_name}"


def draw_random(records_by_source: dict[str, list[str]], share: float, seed: int) -> set[str]:
    """round(share * n) keys of every source, drawn with seed."""
    rng = random.Random(seed)
    keys: set[str] = set()
    for source in sorted(records_by_source):
        population = sorted(records_by_source[source])
        keys.update(rng.sample(population, round(share * len(population))))
    return keys


def join_blocks(by_block: dict[str, set[str]], record_groups: Iterable[Iterable[str]]) -> dict[str, set[str]]:
    """Join the blocks whose records share a group (the records of one merged recording).
    A joined block is named by its member block keys, sorted and joined with "+". A record
    without a block that is in a group becomes a block of its own ("rec:<key>")."""
    block_of = {r: b for b, records in by_block.items() if b != NO_BLOCK for r in records}
    blocks = {b: set(r) for b, r in by_block.items() if b != NO_BLOCK}
    loose = set(by_block.get(NO_BLOCK, ()))
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for group in record_groups:
        keys = []
        for r in group:
            if r in block_of:
                keys.append(block_of[r])
            elif r in loose:
                loose.discard(r)
                blocks[f"rec:{r}"] = {r}
                block_of[r] = f"rec:{r}"
                keys.append(f"rec:{r}")
        for k in keys[1:]:
            parent[find(k)] = find(keys[0])
    members: dict[str, list[str]] = defaultdict(list)
    for b in blocks:
        members[find(b)].append(b)
    out = {"+".join(sorted(m)): set().union(*(blocks[b] for b in m)) for m in members.values()}
    if loose:
        out[NO_BLOCK] = loose
    return out


def draw_label_blocks(records_by_label: dict[str, set[str]], share: float, seed: int,
                      exclude: set[str]) -> set[str]:
    """Whole blocks in seeded random order until share of all records is reached."""
    target = share * sum(len(r) for r in records_by_label.values())
    order = sorted(b for b in records_by_label if b not in exclude)
    random.Random(seed).shuffle(order)
    keys: set[str] = set()
    for block in order:
        if len(keys) >= target:
            break
        keys |= records_by_label[block]
    return keys


def gate_labels(tables_dir: Path, registry: Registry, tables: Iterable[str] = tuple(TABLES)) -> set[str]:
    """The block keys of the labels the gate's tables look their rows up in."""
    keys = set()
    for table in tables:
        for row in read_table(table, tables_dir):
            match = registry.resolve(row.label)
            key = block_key(match.family, match.label_id, row.label)
            if key != NO_BLOCK:
                keys.add(key)
    return keys


def write_sample(path: Path, keys: set[str]) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("".join(f"{k}\n" for k in sorted(keys)), encoding="utf-8")


def read_sample(path: Path) -> set[str]:
    return {line for line in Path(path).read_text(encoding="utf-8").splitlines() if line}


def sampled_records(importer, data_dir: Path, keys: set[str]) -> Iterator[SourceRecord]:
    """The importer's records of data_dir whose keys are in the sample."""
    prefix = f"{importer.SOURCE_CODE}:"
    wanted = {k[len(prefix):] for k in keys if k.startswith(prefix)}
    return (r for r in importer.read(data_dir) if r.external_id in wanted)


BLOCKS_SQL = """
select s.code || ':' || r.external_id as key, s.code as source,
       i.family, i.label_id, i.label_raw
from source_record r
join source s on s.id = r.source_id
left join lateral (select family, label_id, label_raw from record_issue
                   where source_record_id = r.id order by position, id limit 1) i on true
where r.withdrawn_at is null
"""


MERGED_SQL = """
select m.recording_id, s.code || ':' || r.external_id as key
from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id
where r.withdrawn_at is null and m.recording_id in (select into_id from recording_link)
order by m.recording_id
"""


def merged_groups(conn) -> list[list[str]]:
    """The records of every merged recording in the catalogue."""
    groups: dict[int, list[str]] = defaultdict(list)
    with conn.cursor() as cur:
        cur.execute(MERGED_SQL)
        for row in cur:
            groups[row["recording_id"]].append(row["key"])
    return list(groups.values())


def read_blocks(conn) -> tuple[dict[str, list[str]], dict[str, set[str]]]:
    """Record keys per source and per block (joined through merged recordings), from the catalogue."""
    by_source: dict[str, list[str]] = defaultdict(list)
    by_block: dict[str, set[str]] = defaultdict(set)
    with conn.cursor() as cur:
        cur.execute(BLOCKS_SQL)
        for row in cur:
            by_source[row["source"]].append(row["key"])
            by_block[block_key(row["family"], row["label_id"], row["label_raw"])].add(row["key"])
    return by_source, join_blocks(by_block, merged_groups(conn))


def gate_blocks(by_block: dict[str, set[str]], gate: set[str]) -> set[str]:
    """The (joined) blocks that hold one of the gate's label blocks."""
    return {b for b in by_block if b != NO_BLOCK and set(b.split("+")) & gate}


def draw_block_sample(by_block: dict[str, set[str]], share: float, seed: int, exclude: set[str]) -> set[str]:
    """S2: whole blocks, plus the same share of the records without a block, at random."""
    loose = {"none": sorted(by_block.get(NO_BLOCK, ()))}
    return draw_label_blocks(by_block, share, seed, exclude | {NO_BLOCK}) | draw_random(loose, share, seed)


def _sizes(keys: set[str]) -> str:
    counts: dict[str, int] = defaultdict(int)
    for k in keys:
        counts[k.split(":", 1)[0]] += 1
    return ", ".join(f"{s} {n}" for s, n in sorted(counts.items()))


def run(args) -> None:
    """Read the catalogue (read-only) and write s1, s3, s2-05 and s2-10."""
    with connect(options="-c default_transaction_read_only=on -c statement_timeout=1800000"
                         " -c max_parallel_workers_per_gather=0") as conn:
        by_source, by_block = read_blocks(conn)
    total = sum(len(v) for v in by_source.values())
    gate = gate_blocks(by_block, gate_labels(args.tables, default_registry()))
    s3 = set().union(*(by_block[b] for b in gate))
    samples = {"s1": draw_random(by_source, 0.10, SEED), "s3": s3,
               "s2-05": draw_block_sample(by_block, 0.05, SEED, gate),
               "s2-10": draw_block_sample(by_block, 0.10, SEED, gate)}
    for name, keys in samples.items():
        write_sample(args.out / f"{name}.txt", keys)
        print(f"{name}: {len(keys)} records ({len(keys) / total:.1%} of {total}): {_sizes(keys)}")
    print(f"gate blocks: {len(gate)}; all records: {total}")
    full = Path(args.out) / "full_counts.json"
    full.write_text(json.dumps({"records": total, **{s: len(v) for s, v in by_source.items()}}), encoding="utf-8")


def _arguments(parser) -> None:
    parser.add_argument("--out", type=Path, default=Path("/data/rebuild/samples"))
    parser.add_argument("--tables", type=Path, default=Path("/data/reference/dissertation-tables"))


run.arguments = _arguments
command("draw-samples")(run)
