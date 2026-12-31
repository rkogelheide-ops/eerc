"""Disc candidates: records of different sources that may describe the same disc.

docs/superpowers/specs/2026-12-02-label-catalog-normalization-design.md, "Matching".

A disc is identified by label + catalogue number. build() pairs public records of
different sources whose record_issue rows share a catalog_key (same label scope, same
normalised number), and records whose numbers are equal under a parent and a child label
("Victor" / "Victor Red Seal"). Each pair is scored by evaluate_pair() with the evidence
the records carry:

    support   shared_matrix (a recording in common), title (similarity >= TITLE_THRESHOLD),
              shared_person (a person ID in common); year_overlap is recorded, but as weak
              support it does not count
    against   matrices_disjoint (both have recordings with a parsed matrix, none shared:
              country issue, reissue or a rule error; a raw-key recording, keyed by a value no
              rule parses, counts only when shared, since two sources often write such a value
              differently), years_apart (more than 5 years between the year ranges)

    status    candidate if anything is against, or for parent/child labels;
              with an uncertain key or an unknown (generic) label: confirmed only with
              two supports; otherwise confirmed with one support; candidate without any.
              rejected only by hand. Hand decisions (disc_match_decision) override.

Same-source pairs are never built (DNB catalogues each side as its own record; merging
those is the disc-merge design's question). Merging discs is not done here.

Usage: python -m catalogue.disc_candidates   (uses CATALOGUE_DATABASE_URL; prints the report)
"""

import logging
from collections import Counter
from dataclasses import dataclass

from psycopg.types.json import Jsonb

from catalogue.recording_evidence import ENSEMBLE_NAME_LINK_EXCLUDED
from catalogue.catalog import catalog_normalizer_version
from catalogue.labels import default_registry
from catalogue.linking import TITLE_THRESHOLD, title_similarity

log = logging.getLogger("catalogue.disc_candidates")

PUBLIC = "s.publishable and r.withdrawn_at is null"
YEARS_APART = 5
SUPPORTS = ("shared_matrix", "title", "shared_person")


@dataclass(frozen=True)
class PairSide:
    record_id: int
    source_id: int
    title: str | None
    recordings: frozenset[int]
    persons: frozenset[int]
    year_from: int | None
    year_to: int | None
    uncertain: bool        # the shared key is uncertain on this side
    generic: bool          # the label is not in the registry on this side
    raw: frozenset[int] = frozenset()   # the recordings keyed by an unparsed (raw) matrix value


@dataclass(frozen=True)
class PairResult:
    status: str
    evidence: dict[str, str]


def _years(s: PairSide) -> tuple[int, int] | None:
    lo = s.year_from if s.year_from is not None else s.year_to
    hi = s.year_to if s.year_to is not None else s.year_from
    return (lo, hi) if lo is not None else None


def evaluate_pair(a: PairSide, b: PairSide, relation: str) -> PairResult:
    """Status and evidence of one pair (see top of file). Pure function."""
    evidence: dict[str, str] = {}
    shared = a.recordings & b.recordings
    if shared:
        evidence["shared_matrix"] = str(len(shared))
    elif (parsed_a := a.recordings - a.raw) and (parsed_b := b.recordings - b.raw):
        evidence["matrices_disjoint"] = f"{len(parsed_a)}/{len(parsed_b)}"
    similarity = title_similarity(a.title, b.title)
    if similarity >= TITLE_THRESHOLD:
        evidence["title"] = f"{similarity:.2f}"
    persons = a.persons & b.persons
    if persons:
        evidence["shared_person"] = str(len(persons))
    ya, yb = _years(a), _years(b)
    if ya and yb:
        gap = max(ya[0], yb[0]) - min(ya[1], yb[1])
        if gap > YEARS_APART:
            evidence["years_apart"] = str(gap)
        elif gap <= 0:
            evidence["year_overlap"] = f"{max(ya[0], yb[0])}"
    supports = sum(name in evidence for name in SUPPORTS)
    if "matrices_disjoint" in evidence or "years_apart" in evidence or relation == "parent_child":
        status = "candidate"
    elif a.uncertain or b.uncertain or a.generic or b.generic:
        status = "confirmed" if supports >= 2 else "candidate"
    else:
        status = "confirmed" if supports >= 1 else "candidate"
    return PairResult(status, evidence)


# --- Building -----------------------------------------------------------------

ISSUES_SQL = f"""
  select i.source_record_id rid, r.source_id, i.catalog_key, i.catalog_body, i.label_id, i.parent_label_id,
         bool_or(i.uncertain) uncertain
  from record_issue i join source_record r on r.id = i.source_record_id join source s on s.id = r.source_id
  where {PUBLIC} and i.catalog_key is not null
  group by 1, 2, 3, 4, 5, 6"""


def _pairs(conn, max_group: int) -> tuple[dict[tuple[int, int], dict], int]:
    """(record_a, record_b) -> key and per-side flags; and the number of skipped key groups."""
    skipped = conn.execute(f"""
        with iss as ({ISSUES_SQL})
        select count(*) n from (select catalog_key from iss group by 1
          having count(distinct source_id) > 1 and count(distinct rid) > %s) g""", (max_group,)).fetchone()["n"]
    same = conn.execute(f"""
        with iss as ({ISSUES_SQL}),
        grp as (select catalog_key from iss group by 1
                having count(distinct source_id) > 1 and count(distinct rid) <= %s)
        select distinct on (a.rid, b.rid) a.rid ra, b.rid rb, a.catalog_key key,
               a.uncertain ua, b.uncertain ub, a.label_id is null ga, b.label_id is null gb
        from iss a join iss b on b.catalog_key = a.catalog_key and b.rid > a.rid and b.source_id <> a.source_id
        where a.catalog_key in (select catalog_key from grp)
        order by a.rid, b.rid, a.catalog_key""", (max_group,)).fetchall()
    family = conn.execute(f"""
        with iss as ({ISSUES_SQL})
        select distinct on (least(c.rid, p.rid), greatest(c.rid, p.rid)) c.rid child, p.rid parent,
               c.catalog_key key, c.uncertain uc, p.uncertain up
        from iss c join iss p on p.catalog_body = c.catalog_body and p.label_id = c.parent_label_id
        where p.source_id <> c.source_id
        order by least(c.rid, p.rid), greatest(c.rid, p.rid), c.catalog_key""").fetchall()
    pairs: dict[tuple[int, int], dict] = {}
    for r in same:
        pairs[(r["ra"], r["rb"])] = {"key": r["key"], "relation": "same_label", "flags": {
            r["ra"]: (r["ua"], r["ga"]), r["rb"]: (r["ub"], r["gb"])}}
    for r in family:
        ab = (min(r["child"], r["parent"]), max(r["child"], r["parent"]))
        pairs.setdefault(ab, {"key": r["key"], "relation": "parent_child", "flags": {
            r["child"]: (r["uc"], False), r["parent"]: (r["up"], False)}})
    return pairs, skipped


# A work_composer link comes from a work link and a dominant_name link from the statistics of the
# name, not from the record: no shared_person evidence (#299, #364). A title_person link was found
# through the title, and discs are compared by title already: no second piece of evidence (#380). A
# disc_side link was made from the disc merge itself (#381). An ensemble linked by name is no evidence
# either (#266); only its authority link is.
_PERSON_SQL = (
    "select distinct m.source_record_id rid, mp.person_id from mention m"
    " join mention_person mp on mp.mention_id = m.id"
    " where m.source_record_id = any(%s) and mp.person_id is not null"
    " and (mp.link_method is null or mp.link_method not in"
    "   ('work_composer', 'dominant_name', 'title_person', 'disc_side'))"
    " and " + ENSEMBLE_NAME_LINK_EXCLUDED)


def _sides(conn, record_ids: list[int]) -> dict[int, dict]:
    """Title, recordings, persons and years per record."""
    out: dict[int, dict] = {}
    for start in range(0, len(record_ids), 5000):
        chunk = record_ids[start:start + 5000]
        for r in conn.execute(
                "select r.id, r.source_id, coalesce(r.title, (array_agg(m.title order by m.id))[1]) title,"
                " coalesce(array_agg(distinct m.recording_id) filter (where m.recording_id is not null), '{}') recs,"
                " coalesce(array_agg(distinct m.recording_id) filter (where rec.number = ''), '{}') raw,"
                " min(m.year_from) year_from, max(coalesce(m.year_to, m.year_from)) year_to"
                " from source_record r left join mention m on m.source_record_id = r.id"
                " left join recording rec on rec.id = m.recording_id"
                " where r.id = any(%s) group by r.id", (chunk,)):
            out[r["id"]] = {**r, "persons": set()}
        for r in conn.execute(_PERSON_SQL, (chunk,)):
            out[r["rid"]]["persons"].add(r["person_id"])
    return out


def _side(info: dict, flags: tuple[bool, bool]) -> PairSide:
    return PairSide(info["id"], info["source_id"], info["title"], frozenset(info["recs"]),
                    frozenset(info["persons"]), info["year_from"], info["year_to"], flags[0], flags[1],
                    frozenset(info["raw"]))


def build(conn, max_group: int = 50) -> dict:
    """Rebuild disc_candidate from record_issue, then apply the hand decisions; commits.

    Key groups with more than max_group records (numbers used by many records) are
    skipped and counted. Returns counts.
    """
    version = catalog_normalizer_version(default_registry())
    pairs, skipped = _pairs(conn, max_group)
    sides = _sides(conn, sorted({rid for ab in pairs for rid in ab}))
    rows = []
    for (ra, rb), p in pairs.items():
        result = evaluate_pair(_side(sides[ra], p["flags"][ra]), _side(sides[rb], p["flags"][rb]), p["relation"])
        rows.append((ra, rb, p["key"], p["relation"], result.status, Jsonb(result.evidence), version))
    conn.execute("delete from disc_candidate")
    if rows:
        with conn.cursor() as cur:
            cur.executemany("insert into disc_candidate (record_a, record_b, catalog_key, relation, status,"
                            " evidence, normalizer_version) values (%s, %s, %s, %s, %s, %s, %s)", rows)
    _apply_decisions(conn, version)
    counts = Counter(r["status"] for r in conn.execute("select status from disc_candidate"))
    conn.commit()
    return {"pairs": sum(counts.values()), **counts, "skipped_groups": skipped}


def _apply_decisions(conn, version: str) -> None:
    """Hand decisions on pairs of different sources; same-source ones belong to the disc merge."""
    decisions = conn.execute(f"""
        select least(ra.id, rb.id) a, greatest(ra.id, rb.id) b, d.status, d.reason, d.decided_by
        from disc_match_decision d
        join source_record ra on ra.source_id = d.source_a and ra.external_id = d.external_a
        join source_record rb on rb.source_id = d.source_b and rb.external_id = d.external_b
        join source s on s.id = ra.source_id join source s2 on s2.id = rb.source_id
        where ra.source_id <> rb.source_id and s.publishable and s2.publishable and ra.withdrawn_at is null and rb.withdrawn_at is null""").fetchall()
    for d in decisions:
        hand = Jsonb({"hand": d["reason"] or d["status"], "decided_by": d["decided_by"]})
        updated = conn.execute("update disc_candidate set status = %s, evidence = evidence || %s"
                               " where record_a = %s and record_b = %s", (d["status"], hand, d["a"], d["b"]))
        if updated.rowcount == 0 and d["status"] == "confirmed":
            conn.execute("insert into disc_candidate (record_a, record_b, relation, status, evidence,"
                         " normalizer_version) values (%s, %s, 'hand', 'confirmed', %s, %s)",
                         (d["a"], d["b"], hand, version))


def record_disc_decision(conn, record_a: int, record_b: int, status: str, decided_by: str,
                         reason: str | None = None) -> None:
    """Store a hand decision on a record pair (kept across rebuilds and re-imports); commits."""
    if status not in ("confirmed", "rejected"):
        raise ValueError(f"status must be confirmed or rejected, not {status!r}")
    rows = conn.execute(
        "select r.id, r.source_id, r.external_id, i.label_raw, i.catalog_raw from source_record r"
        " left join lateral (select label_raw, catalog_raw from record_issue where source_record_id = r.id"
        "   order by position limit 1) i on true where r.id = any(%s)", ([record_a, record_b],)).fetchall()
    if len(rows) != 2:
        raise ValueError("both records must exist and differ")
    a, b = sorted(rows, key=lambda r: (r["source_id"], r["external_id"]))
    conn.execute(
        "insert into disc_match_decision (source_a, external_a, source_b, external_b, status, label_a, catalog_a,"
        " label_b, catalog_b, reason, decided_by) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
        " on conflict (source_a, external_a, source_b, external_b) do update set status = excluded.status,"
        " label_a = excluded.label_a, catalog_a = excluded.catalog_a, label_b = excluded.label_b,"
        " catalog_b = excluded.catalog_b, reason = excluded.reason, decided_by = excluded.decided_by,"
        " decided_at = now()",
        (a["source_id"], a["external_id"], b["source_id"], b["external_id"], status, a["label_raw"],
         a["catalog_raw"], b["label_raw"], b["catalog_raw"], reason, decided_by))
    _apply_decisions(conn, catalog_normalizer_version(default_registry()))
    conn.commit()


# --- Report -------------------------------------------------------------------

def _cell(value) -> str:
    return str(value if value is not None else "").replace("|", "\\|").replace("\n", " ")


def report(conn, examples: int = 20) -> str:
    """Counts per source pair and status, and conflict examples with real rows (Markdown)."""
    counts = conn.execute("""
        select least(sa.code, sb.code) x, greatest(sa.code, sb.code) y, c.relation, c.status, count(*) n
        from disc_candidate c join source_record a on a.id = c.record_a join source sa on sa.id = a.source_id
        join source_record b on b.id = c.record_b join source sb on sb.id = b.source_id
        group by 1, 2, 3, 4 order by 1, 2, 3, 4""").fetchall()
    conflicts = conn.execute("""
        select c.catalog_key, c.evidence, sa.code sa, a.external_id ea, a.title ta, sb.code sb,
               b.external_id eb, b.title tb,
               (select label_raw || ' / ' || catalog_raw from record_issue where source_record_id = a.id
                and catalog_key = c.catalog_key limit 1) raw_a,
               (select label_raw || ' / ' || catalog_raw from record_issue where source_record_id = b.id
                and catalog_key = c.catalog_key limit 1) raw_b
        from disc_candidate c join source_record a on a.id = c.record_a join source sa on sa.id = a.source_id
        join source_record b on b.id = c.record_b join source sb on sb.id = b.source_id
        where c.evidence ?| array['matrices_disjoint', 'years_apart']
        order by c.record_a, c.record_b limit %s""", (examples,)).fetchall()
    out = ["# Disc candidates", "", "| Sources | Relation | Status | Pairs |", "|---|---|---|---:|"]
    out += [f"| {r['x']} / {r['y']} | {r['relation']} | {r['status']} | {r['n']:,} |" for r in counts]
    out += ["", "## Conflicts (evidence against)", "",
            "| Key | Record A | Label / no. A | Title A | Record B | Label / no. B | Title B | Evidence |",
            "|---|---|---|---|---|---|---|---|"]
    out += [f"| `{_cell(r['catalog_key'])}` | {r['sa']} {_cell(r['ea'])} | {_cell(r['raw_a'])} | {_cell(r['ta'])} "
            f"| {r['sb']} {_cell(r['eb'])} | {_cell(r['raw_b'])} | {_cell(r['tb'])} "
            f"| {_cell(', '.join(f'{k}={v}' for k, v in sorted(r['evidence'].items())))} |" for r in conflicts]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> None:
    import argparse

    from catalogue.db import connect, pipeline_lock

    parser = argparse.ArgumentParser(prog="python -m catalogue.disc_candidates")
    parser.add_argument("--max-group", type=int, default=50)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    with connect() as conn, pipeline_lock(conn):
        counts = build(conn, args.max_group)
        log.info("%s", counts)
        print(report(conn))


if __name__ == "__main__":
    main()
