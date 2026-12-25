"""Review files for the evidence merge of recordings (issue #104 part a), read-only.

Spec docs/superpowers/specs/2026-12-12-matrix-series-design.md, "Reports". Nothing is
written to the database. The files are for the owner's review and the input of a later
review UI (#128):

    weak_pairs.csv        every weak pair and every pair of a held-back group, with the reason
    strong_sample.csv     random strong pairs, one row per mention of both keys, side by side
    conflicting_keys.csv  keys whose mentions fall into label groups with no evidence between
                          them (no similar title, no shared performer, no shared work)

Usage: python -m catalogue.merge_recordings_report --out DIR [--sample 50] [--seed N] [--limit N]
       (uses CATALOGUE_DATABASE_URL; --limit caps the candidate pairs and the keys looked at)
"""

import argparse
import csv
import logging
import random
from collections import defaultdict
from itertools import combinations
from pathlib import Path

from catalogue.db import connect
from catalogue.linking import TITLE_THRESHOLD, title_similarity
from catalogue.progress import Progress
from catalogue.recording_evidence import (
    ENSEMBLE_NAME_LINK_EXCLUDED, EVIDENCE_BATCH, EVIDENCE_PERSON_METHODS, PERFORMER_ROLES, PairEvidence,
    candidate_pairs, classify, hold_reason, pair_evidence, plan_groups,
)

log = logging.getLogger("catalogue.merge_recordings_report")

SAMPLE_SIZE = 50
SEED = 104
# Per label group of one key: titles compared and shown (bounds the pairwise comparison).
MAX_TITLES = 30
SHOWN_TITLES = 3
KEY_CHUNK = 500


def _mention_counts(conn, keys: list[int]) -> dict[int, int]:
    """Mentions per key: those whose own recording (coalesce(own_recording_id, recording_id)) it is."""
    rows = conn.execute(
        "select k.id, (select count(*) from mention m where m.recording_id = k.id and m.own_recording_id is null)"
        " + (select count(*) from mention m where m.own_recording_id = k.id) n"
        " from unnest(%s::bigint[]) k(id)", (keys,))
    return {r["id"]: r["n"] for r in rows}


def _write(path: Path, header: list[str], rows) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def _keys_of(conn, ids: set[int]) -> dict[int, str]:
    return {r["id"]: r["matrix_key"] for r in conn.execute(
        "select id, matrix_key from recording where id = any(%s)", (sorted(ids),))}


def _weak_reason(e: PairEvidence) -> str:
    if e.title >= TITLE_THRESHOLD:
        return "similar title only"
    return "shared performer and work, no similar title"


def _weak_rows(weak: list[PairEvidence], held_back, keys: dict[int, str]) -> list[tuple]:
    rows = [(keys[e.a], keys[e.b], f"{e.scope_a} / {e.scope_b}", round(e.title, 3), e.performer, e.work,
             _weak_reason(e)) for e in weak]
    for g in held_back:
        reason = f"held back: {hold_reason(g)}"
        rows += [(keys[e.a], keys[e.b], f"{e.scope_a} / {e.scope_b}", round(e.title, 3), e.performer, e.work,
                  reason) for e in g.pairs]
    return rows


def _strong_rows(conn, sample: list[PairEvidence], keys: dict[int, str]) -> list[tuple]:
    ids = sorted({k for e in sample for k in (e.a, e.b)})
    by_key: dict[int, list] = defaultdict(list)
    for r in conn.execute(
            "select coalesce(m.own_recording_id, m.recording_id) as rid, s.code as source, r.external_id, m.label,"
            " m.catalog_no, m.matrix_raw, m.title,"
            " (select string_agg(mp.name_as_credited, '; ' order by mp.position) from mention_person mp"
            "   where mp.mention_id = m.id) as performers"
            " from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
            " where m.recording_id = any(%(ids)s) or m.own_recording_id = any(%(ids)s) order by m.id", {"ids": ids}):
        by_key[r["rid"]].append(r)
    rows = []
    for n, e in enumerate(sample, 1):
        for rid in (e.a, e.b):
            rows += [(n, keys[rid], m["source"], m["external_id"], m["label"], m["catalog_no"], m["matrix_raw"],
                      m["title"], m["performers"]) for m in by_key[rid]]
    return rows


def _conflict_mentions(conn, limit: int | None) -> list[dict]:
    """Keys (by own recording) with mentions of at least two labels, most mentions first."""
    sql = ("select k from (select coalesce(own_recording_id, recording_id) k, count(*) n,"
           " count(distinct lower(label)) labels from mention where recording_id is not null"
           " and label is not null and label <> '' group by 1) t where labels >= 2 order by n desc, k"
           + (f" limit {int(limit)}" if limit else ""))
    return [r["k"] for r in conn.execute(sql)]


def _group_evidence(a: dict, b: dict) -> bool:
    if a["people"] & b["people"] or a["works"] & b["works"]:
        return True
    return any(title_similarity(x, y) >= TITLE_THRESHOLD for x in a["titles"] for y in b["titles"])


def _conflicting_rows(conn, keys: list[int]) -> list[tuple]:
    rows = []
    for start in range(0, len(keys), KEY_CHUNK):
        chunk = keys[start:start + KEY_CHUNK]
        groups: dict[int, dict[str, dict]] = defaultdict(dict)
        for r in conn.execute(
                "select coalesce(m.own_recording_id, m.recording_id) as rid, lower(m.label) as label, m.title,"
                " coalesce((select array_agg(distinct mp.person_id) from mention_person mp"
                "   where mp.mention_id = m.id and mp.person_id is not null and mp.role_category = any(%(roles)s)"
                "     and mp.link_method = any(%(methods)s) and " + ENSEMBLE_NAME_LINK_EXCLUDED + "), '{}') as people,"
                " coalesce((select array_agg(distinct mw.work_id) from mention_work mw"
                "   where mw.mention_id = m.id and mw.status <> 'rejected'), '{}') as works"
                " from mention m where m.label is not null and m.label <> ''"
                " and (m.recording_id = any(%(k)s) or m.own_recording_id = any(%(k)s)) order by m.id",
                {"k": chunk, "roles": list(PERFORMER_ROLES), "methods": list(EVIDENCE_PERSON_METHODS)}):
            if r["rid"] not in chunk:
                continue
            g = groups[r["rid"]].setdefault(r["label"], {"n": 0, "titles": [], "people": set(), "works": set()})
            g["n"] += 1
            g["people"].update(r["people"])
            g["works"].update(r["works"])
            if r["title"] and r["title"] not in g["titles"] and len(g["titles"]) < MAX_TITLES:
                g["titles"].append(r["title"])
        info = {r["id"]: r for r in conn.execute(
            "select id, matrix_key from recording where id = any(%s)", (chunk,))}
        for rid in chunk:
            labels = groups.get(rid, {})
            if len(labels) < 2:
                continue
            if all(_group_evidence(labels[x], labels[y]) for x, y in combinations(labels, 2)):
                continue
            key = info[rid]["matrix_key"]
            ordered = sorted(labels, key=lambda lab: (-labels[lab]["n"], lab))
            rows.append((sum(g["n"] for g in labels.values()), key, key.split("|", 1)[0],
                         " ; ".join(ordered), " ; ".join(str(labels[x]["n"]) for x in ordered),
                         " ; ".join(f"{x}: " + " / ".join(labels[x]["titles"][:SHOWN_TITLES]) for x in ordered)))
    rows.sort(key=lambda r: (-r[0], r[1]))
    return [(key, scope, groups_, counts, titles, total) for total, key, scope, groups_, counts, titles in rows]


def write_report(conn, out_dir: Path, *, sample: int = SAMPLE_SIZE, seed: int = SEED,
                 limit: int | None = None) -> dict:
    """Write the report files; the connection is read-only meanwhile."""
    conn.rollback()
    conn.read_only = True
    try:
        return _report(conn, Path(out_dir), sample, seed, limit)
    finally:
        conn.rollback()
        conn.read_only = False


def _report(conn, out_dir: Path, sample: int, seed: int, limit: int | None) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    pairs = candidate_pairs(conn, limit=limit)
    progress = Progress("merge-recordings-report evidence", len(pairs))
    weak: list[PairEvidence] = []
    strong: list[PairEvidence] = []
    for start in range(0, len(pairs), EVIDENCE_BATCH):
        chunk = pairs[start:start + EVIDENCE_BATCH]
        for e in pair_evidence(conn, chunk):
            kind = classify(e)
            if kind == "strong":
                strong.append(e)
            elif kind == "weak":
                weak.append(e)
        progress.advance(len(chunk))
        log.info("%s", progress.line())

    ids = {k for p in strong for k in (p.a, p.b)}
    _, held_back = plan_groups(strong, _mention_counts(conn, sorted(ids)))
    picked = sorted(random.Random(seed).sample(strong, min(sample, len(strong))), key=lambda e: (e.a, e.b))
    keys = _keys_of(conn, {k for e in weak for k in (e.a, e.b)} | {k for g in held_back for e in g.pairs
                                                                    for k in (e.a, e.b)}
                    | {k for e in picked for k in (e.a, e.b)})

    _write(out_dir / "weak_pairs.csv", ["key_a", "key_b", "scopes", "title", "performer", "work", "reason"],
           _weak_rows(weak, held_back, keys))
    _write(out_dir / "strong_sample.csv",
           ["pair", "key", "source", "external_id", "label", "catalog_no", "matrix_raw", "title", "performers"],
           _strong_rows(conn, picked, keys))

    conflicts = _conflicting_rows(conn, _conflict_mentions(conn, limit))
    _write(out_dir / "conflicting_keys.csv",
           ["key", "scope", "label_groups", "mentions_per_group", "sample_titles", "mentions"], conflicts)
    return {"weak_pairs": len(weak), "strong_pairs": len(strong), "strong_sampled": len(picked),
            "conflicting_keys": len(conflicts)}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="catalogue.merge_recordings_report")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--sample", type=int, default=SAMPLE_SIZE, help="strong pairs in strong_sample.csv")
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--limit", type=int, default=None, help="only N candidate pairs and N keys")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    with connect() as conn:
        summary = write_report(conn, args.out, sample=args.sample, seed=args.seed, limit=args.limit)
    for k, v in summary.items():
        print(f"{k}: {v}")


if __name__ == "__main__":
    main()
