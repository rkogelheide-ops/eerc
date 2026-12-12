"""What the matrix key rules of issue #104 would change, read-only.

Builds the new key of every mention (catalogue.matrix_keys.derive_key, as the re-key job
would) and compares it with the recording the mention has today. Nothing is written to
the database. The files are for the owner's review before the full re-key run
(docs/superpowers/plans/2026-12-12-matrix-keys.md, Task 7):

    summary.csv               recordings before/after, per key kind, rule hits
    cases.csv                 Caruso "E lucevan le stelle", Die tote Stadt (Lehmann/Tauber)
    new_merges_sample.csv     50 random new keys that join mentions of >= 2 recordings today
    label_candidates.csv      registry labels without a matrix family, by mentions
    catno_prefix_letters.csv  letters printed before the own catalogue number ("D16358B")

Recordings are counted by mentions only: hand decisions, which can pin a mention to
another recording, are not applied (they touch few mentions).

Usage: python -m catalogue.matrix_keys_report OUT_DIR [--limit N]   (uses CATALOGUE_DATABASE_URL)
"""

import argparse
import csv
import logging
import random
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from catalogue.db import connect
from catalogue.labels import default_registry
from catalogue.progress import Progress
from catalogue.renormalize import STALE_COLUMNS, stored_key_for

log = logging.getLogger("catalogue.matrix_keys_report")

SAMPLE_SIZE = 50
SEED = 104

CASES = {
    "caruso_e_lucevan": "m.title ilike '%%lucevan le stelle%%' and exists (select 1 from mention_person mp"
                        " join person p on p.id = mp.person_id where mp.mention_id = m.id and p.name ilike '%%caruso%%')",
    "tote_stadt_lehmann_tauber": "m.title ilike '%%tote stadt%%' and m.matrix_raw ~* 'B[ .]*699[35]'",
}


def _kind(key: str | None) -> str:
    if key is None:
        return "none"
    scope, rest = key.split("|", 1)
    kind = scope.split(":", 1)[0] if ":" in scope else "family"
    return f"{kind}/raw" if rest.startswith("raw:") else kind


def _write(path: Path, header: list[str], rows) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def _prefix_letters(raw: str, catalog_no: str | None) -> str | None:
    """Letters printed right before the own catalogue number ("D16358B" -> "d"), else None."""
    number = "".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", catalog_no or "").casefold()))
    if sum(c.isdigit() for c in number) < 3:
        return None
    joined = "".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", raw).casefold()))
    m = re.fullmatch(rf"([a-z]{{1,2}}){re.escape(number)}[ab]?", joined)
    return m.group(1) if m else None


def write_report(conn, out_dir: Path, limit: int | None = None) -> dict:
    """Write the report files; the connection is read-only meanwhile."""
    conn.rollback()
    conn.read_only = True
    try:
        return _report(conn, Path(out_dir), limit)
    finally:
        conn.rollback()
        conn.read_only = False


def _report(conn, out_dir: Path, limit: int | None) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    registry = default_registry()
    key_for = stored_key_for(registry)
    total = conn.execute("select count(*) n from mention").fetchone()["n"]
    total = min(total, limit) if limit else total
    progress = Progress("matrix-keys-report", total)

    old_key_of: dict[int, str] = {r["id"]: r["matrix_key"] for r in conn.execute("select id, matrix_key from recording")}
    members: dict[str, set[int]] = defaultdict(set)      # new key -> old recording ids
    by_new: dict[str, list[int]] = defaultdict(list)     # new key -> mention ids
    new_key_of: dict[int, str | None] = {}
    before, kinds_before, kinds_after, hits = set(), Counter(), Counter(), Counter()
    label_mentions, label_examples, prefixes = Counter(), defaultdict(list), Counter()
    prefix_examples = defaultdict(list)
    lost = 0

    sql = (f"select {STALE_COLUMNS} from mention m join source_record r on r.id = m.source_record_id order by m.id"
           + (f" limit {int(limit)}" if limit else ""))
    with conn.cursor(name="matrix_keys_report") as cur:
        cur.itersize = 10_000
        cur.execute(sql)
        for n, row in enumerate(cur, 1):
            k = key_for(row)
            new = k.key if k.linkable else None
            old_rid = row["recording_id"]
            old = old_key_of.get(old_rid) if old_rid is not None else None
            new_key_of[row["id"]] = new
            if old_rid is not None:
                before.add(old_rid)
                kinds_before[_kind(old)] += 1
                if new is None:
                    lost += 1
            if new is not None:
                kinds_after[_kind(new)] += 1
                by_new[new].append(row["id"])
                if old_rid is not None:
                    members[new].add(old_rid)
                if new.startswith("label:"):
                    lid = int(new.split("|", 1)[0].split(":", 1)[1])
                    label_mentions[lid] += 1
                    if len(label_examples[lid]) < 3:
                        label_examples[lid].append(row["matrix_raw"])
            if k.not_matrix or (k.raw != row["matrix_raw"]):
                hits["rule1_catalogue_number"] += 1
            if old and "|raw:" in old and new and "|raw:" not in new:
                hits["rule3_raw_key_now_parsed"] += 1
            if old and new and old.split("|", 1)[0] != new.split("|", 1)[0]:
                hits["scope_changed"] += 1
            letters = _prefix_letters(row["matrix_raw"], row["catalog_no"])
            if letters:
                prefixes[(row["label"], letters)] += 1
                if len(prefix_examples[(row["label"], letters)]) < 3:
                    prefix_examples[(row["label"], letters)].append(f'{row["matrix_raw"]} / {row["catalog_no"]}')
            if n % 10_000 == 0:
                progress.advance(10_000)
                log.info("%s", progress.line())

    merged = sorted(key for key, rids in members.items() if len(rids) >= 2)
    summary = {
        "mentions": total,
        "recordings_before": len(before),
        "recordings_after": len(by_new),
        "mentions_losing_recording": lost,
        "new_keys_joining_recordings": len(merged),
        **{f"mentions_before_{k}": v for k, v in sorted(kinds_before.items())},
        **{f"mentions_after_{k}": v for k, v in sorted(kinds_after.items())},
        **dict(sorted(hits.items())),
    }
    _write(out_dir / "summary.csv", ["metric", "value"], summary.items())

    sample = random.Random(SEED).sample(merged, min(SAMPLE_SIZE, len(merged)))
    ids = [mid for key in sample for mid in by_new[key]]
    rows = {r["id"]: r for r in conn.execute(
        "select m.id, s.code source, r.external_id, m.label, m.catalog_no, m.matrix_raw, m.title, m.recording_id"
        " from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
        " where m.id = any(%s)", (ids,))}
    _write(out_dir / "new_merges_sample.csv",
           ["new_key", "old_key", "source", "external_id", "label", "catalog_no", "matrix_raw", "title"],
           [(key, old_key_of.get(rows[mid]["recording_id"]), rows[mid]["source"], rows[mid]["external_id"],
             rows[mid]["label"], rows[mid]["catalog_no"], rows[mid]["matrix_raw"], rows[mid]["title"])
            for key in sample for mid in sorted(by_new[key], key=lambda i: (rows[i]["recording_id"] or 0, i))])

    case_rows = []
    for case, where in CASES.items():
        for r in conn.execute("select m.id, m.label, m.catalog_no, m.matrix_raw, m.recording_id from mention m"
                              f" where {where} order by m.id"):
            case_rows.append((case, r["id"], r["label"], r["catalog_no"], r["matrix_raw"],
                              old_key_of.get(r["recording_id"]), new_key_of.get(r["id"], "(not in limit)")))
    _write(out_dir / "cases.csv", ["case", "mention_id", "label", "catalog_no", "matrix_raw", "old_key", "new_key"],
           case_rows)

    _write(out_dir / "label_candidates.csv", ["label_id", "name", "mentions", "examples"],
           [(lid, registry.labels[lid].name, n, " ; ".join(label_examples[lid]))
            for lid, n in label_mentions.most_common()])
    _write(out_dir / "catno_prefix_letters.csv", ["label", "letters", "mentions", "examples"],
           [(label, letters, n, " ; ".join(prefix_examples[(label, letters)]))
            for (label, letters), n in prefixes.most_common()])
    return summary


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="catalogue.matrix_keys_report")
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    with connect() as conn:
        summary = write_report(conn, args.out_dir, args.limit)
    for k, v in summary.items():
        print(f"{k}: {v}")


if __name__ == "__main__":
    main()
