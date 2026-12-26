"""Link surname-only credits to the composer of the linked work (rule W, issue #299).

Spec: docs/superpowers/specs/2026-12-25-surname-linking-299.md (approved by the owner 2026-12-25).

A library credit that names only a surname ("Wagner", "von Wagner", "Strauß") in an authoring
role (author, composer, lyricist, arranger) links to person P when the credit's mention has a
non-rejected work link found from the side's own credits (composer_exact, parent_part,
composer_variant, composer_person or composer_fuzzy), the composer of that work is P, P's name
variants have the credit's surname, and P is the only person that fits across all such work
links of the mention. An `author` credit linked this way is shown as `composer`. The recording
is not looked at.

Decision 2: for a shared surname - one that at least two persons with a GND or Wikidata ID who
are known in an authoring role have in common (Wagner, Mozart, Strauss, Bach) - a work link
that only composer_fuzzy found does not count.

Rule W is an owner decision of 2026-12-25 and an exception to decision V2 of
catalogue.name_linking (a surname alone links only to the one identified author in the whole
catalogue): here the linked work picks the person. The links are marked
link_method = 'work_composer'. Like name links they are never sticky: each run re-evaluates
the ones in scope and removes those that no longer hold. Only rows whose link changes are
written.
"""

import argparse
import logging
import sys
import time
from pathlib import Path
from typing import NamedTuple

from catalogue.check_credit_sample import ROWS, check_sample
from catalogue.db import connect
from catalogue.name_linking import _AUTHORED, _Index, _load_index, linkable, name_key
from catalogue.progress import Progress
from catalogue.roles import AUTHORING

METHOD = "work_composer"
ALLOWED_METHODS = ("composer_exact", "parent_part", "composer_variant", "composer_person", "composer_fuzzy")
FUZZY = "composer_fuzzy"
log = logging.getLogger(__name__)
CHUNK = 20_000
# A merged-away work counts with its survivor's composer, a merged-away person as its survivor
# (as catalogue.works.index; not imported from there, to keep this module free of the works package).
_WORK = "coalesce((select rd.new_id from work_redirect rd where rd.old_id = mw.work_id), mw.work_id)"
_COMPOSER = ("coalesce((select pr.new_id from person_redirect pr where pr.old_id = w.composer_person_id),"
             " w.composer_person_id)")


class WorkLink(NamedTuple):
    """One counting work link of a mention: the work's composer and how the link was found."""
    composer_id: int
    method: str


def shared_surname(surname: str, index: _Index) -> bool:
    """At least two persons with this surname have a GND or Wikidata ID and an authoring role."""
    identified = [p for p in index.by_surname.get(surname, {})
                  if p in index.has_id and index.categories.get(p, set()) & AUTHORING]
    return len(identified) >= 2


def decide(name: str, category: str | None, links: list[WorkLink], index: _Index) -> tuple[int, str] | None:
    """(person_id, role_category) for a credit under rule W, or None."""
    category = category or "author"
    if category not in AUTHORING or not linkable(name):
        return None
    key = name_key(name)
    if key.given:
        return None
    groups = index.by_surname.get(key.surname, {})
    methods: dict[int, set[str]] = {}
    for link in links:
        group = groups.get(link.composer_id)
        if link.method in ALLOWED_METHODS and group is not None and group.fits(key) is not None:
            methods.setdefault(link.composer_id, set()).add(link.method)
    if methods and shared_surname(key.surname, index):
        methods = {p: m for p, m in methods.items() if m != {FUZZY}}
    if len(methods) != 1:
        return None
    (person_id,) = methods
    return person_id, "composer" if category == "author" else category


def _work_links(conn, mention_ids: list[int]) -> dict[int, list[WorkLink]]:
    """The counting work links per mention: non-rejected, allowed method, work with a composer person."""
    out: dict[int, list[WorkLink]] = {}
    for r in conn.execute(
            f"select mw.mention_id, mw.method, {_COMPOSER} composer_id"
            f" from mention_work mw join work w on w.id = {_WORK}"
            " where mw.mention_id = any(%s) and mw.status <> 'rejected' and mw.method = any(%s)"
            " and w.composer_person_id is not null", (mention_ids, list(ALLOWED_METHODS))):
        out.setdefault(r["mention_id"], []).append(WorkLink(r["composer_id"], r["method"]))
    return out


def link_by_work(conn, mention_ids: set[int] | None = None, commit: bool = True,
                 write: bool = True) -> dict[str, int | float]:
    """Re-evaluate rule W for the credits of these mentions (None: all credits).

    In scope are credits on mentions of a holding source, without authority hints, unlinked or
    linked by work_composer, whose derived category is an authoring one. Credits linked by
    authority or by name are never touched.

    Returns "work_composer": links held after the run, "changed": credits written with a new or
    different link, "cleared": work_composer links removed, "credits": credits decided, and the
    seconds spent loading the person index ("index_s") and deciding and writing ("decide_s").
    Runs in the caller's transaction; commits at the end unless commit is False. With write
    False nothing in mention_person changes: "changed" and "cleared" count what a run would
    write, and the decisions stay in the temp table _wc_link until the transaction ends.
    """
    scope = ""
    if mention_ids is not None:
        conn.execute("create temp table _wc_scope (id bigint primary key) on commit drop")
        with conn.cursor().copy("copy _wc_scope (id) from stdin") as copy:
            for one in mention_ids:
                copy.write_row((one,))
        scope = " and mp.mention_id in (select id from _wc_scope)"

    conn.execute(
        "create temp table _wc_credit on commit drop as"
        " select row_number() over (order by mp.mention_id, mp.position) n,"
        f"   mp.mention_id, mp.position, mp.name_as_credited name, {_AUTHORED} category"
        " from mention_person mp join mention m on m.id = mp.mention_id"
        " join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
        " where s.kind = 'holding' and cardinality(mp.authority_hints) = 0"
        "   and (mp.person_id is null or mp.link_method = %(method)s)"
        f"   and {_AUTHORED} = any(%(authoring)s){scope}",
        {"method": METHOD, "authoring": sorted(AUTHORING)})
    conn.execute("alter table _wc_credit add primary key (n)")
    conn.execute("create temp table _wc_link (mention_id bigint, position smallint, person_id bigint,"
                 " role_category text, primary key (mention_id, position)) on commit drop")

    started = time.monotonic()
    index = _load_index(conn)
    loaded = time.monotonic()
    total = conn.execute("select count(*) n from _wc_credit").fetchone()["n"]
    progress = Progress("B3b work composer links: credits decided", total, logger=log)
    for start in range(1, total + 1, CHUNK):
        rows = conn.execute("select * from _wc_credit where n between %s and %s",
                            (start, start + CHUNK - 1)).fetchall()
        links = _work_links(conn, sorted({r["mention_id"] for r in rows}))
        with conn.cursor().copy("copy _wc_link from stdin") as copy:
            for row in rows:
                decision = decide(row["name"], row["category"], links.get(row["mention_id"], []), index)
                if decision:
                    copy.write_row((row["mention_id"], row["position"], *decision))
        progress.advance(len(rows))

    differ = (" from _wc_link l where mp.mention_id = l.mention_id and mp.position = l.position"
              " and (mp.person_id, mp.link_method, mp.role_category)"
              "   is distinct from (l.person_id, %s, l.role_category)")
    gone = (" where mp.link_method = %s"
            " and not exists (select 1 from _wc_link l where l.mention_id = mp.mention_id and l.position = mp.position)"
            f"{scope}")
    if write:
        changed = conn.execute("update mention_person mp set person_id = l.person_id, link_method = %s,"
                               " role_category = l.role_category" + differ, (METHOD, METHOD)).rowcount
        cleared = conn.execute("update mention_person mp set person_id = null, link_method = null,"
                               f" role_category = {_AUTHORED}" + gone, (METHOD,)).rowcount
    else:
        changed = conn.execute("select count(*) n from mention_person mp, _wc_link l"
                               + differ.replace(" from _wc_link l where", " where"), (METHOD,)).fetchone()["n"]
        cleared = conn.execute("select count(*) n from mention_person mp" + gone, (METHOD,)).fetchone()["n"]
    held = conn.execute("select count(*) n from _wc_link").fetchone()["n"]
    counts = {METHOD: held, "changed": changed, "cleared": cleared, "credits": total,
              "index_s": round(loaded - started, 1), "decide_s": round(time.monotonic() - loaded, 1)}
    if commit:
        conn.commit()
    return counts


# ------------------------------------------------------------------ dry run

# The credit rows as they would be after the run: the decisions of the temp table over mention_person
# (_wc_link here, _dn_link for catalogue.dominant_name_links).
# check_credit_sample reads mention_person; with this overlay it checks the new links without
# writing them (the live schema may not allow work_composer yet).
_OVERLAY = ("from (select mp0.mention_id, mp0.position, mp0.name_as_credited, mp0.source_text,"
            "   case when l.person_id is not null then l.person_id"
            "        when mp0.link_method = '{method}' then null else mp0.person_id end person_id,"
            "   case when l.person_id is not null then '{method}'"
            "        when mp0.link_method = '{method}' then null else mp0.link_method end link_method"
            " from mention_person mp0 left join {table} l"
            "   on l.mention_id = mp0.mention_id and l.position = mp0.position) mp")


class _Overlaid:
    """A connection whose credit-sample query sees the decisions of the dry run."""

    def __init__(self, conn, table: str = "_wc_link", method: str = METHOD):
        self.conn = conn
        self.overlay = _OVERLAY.format(table=table, method=method)

    def execute(self, query, params=None):
        if query == ROWS:
            query = query.replace("from mention_person mp", self.overlay)
        return self.conn.execute(query, params)


def _sample_mentions(conn, n: int, seed: int) -> set[int]:
    """n mentions picked at random (fixed by the seed) among holding mentions with an unlinked,
    hint-less authoring credit."""
    return {r["mention_id"] for r in conn.execute(
        "select mention_id from (select distinct mp.mention_id from mention_person mp"
        " join mention m on m.id = mp.mention_id join source_record r on r.id = m.source_record_id"
        " join source s on s.id = r.source_id"
        " where s.kind = 'holding' and mp.person_id is null and cardinality(mp.authority_hints) = 0"
        f"   and {_AUTHORED} = any(%s)) c order by md5(mention_id::text || %s::text) limit %s",
        (sorted(AUTHORING), seed, n))}


def _sample_file_mentions(conn, lines: list[str]) -> set[int]:
    import json
    idns = sorted({json.loads(line)["idn"] for line in lines if line.strip()})
    return {r["id"] for r in conn.execute(
        "select m.id from mention m join source_record sr on sr.id = m.source_record_id"
        " join source s on s.id = sr.source_id and s.code = 'dnb' where sr.external_id = any(%s)", (idns,))}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m catalogue.work_composer_links",
                                     description="Dry run of rule W (#299): decide, count, roll back.")
    parser.add_argument("--dry-run", action="store_true", help="required: nothing is written")
    parser.add_argument("--sample", type=int, help="limit the scope to N random mentions")
    parser.add_argument("--seed", type=int, default=299)
    parser.add_argument("--check-sample", type=Path, help="hand-labelled DNB credit sample (JSON lines)")
    args = parser.parse_args(argv)
    if not args.dry_run:
        print("Only --dry-run is supported; the links are written by the rebuild step B3b"
              " (rebuild/stage_b_work_persons.py).", file=sys.stderr)
        return 2
    lines = args.check_sample.read_text(encoding="utf-8").splitlines() if args.check_sample else None
    started = time.monotonic()
    with connect() as conn:
        try:
            if lines is not None:
                scope = _sample_file_mentions(conn, lines)
            elif args.sample is not None:
                scope = _sample_mentions(conn, args.sample, args.seed)
            else:
                scope = None
            picked = time.monotonic()
            counts = link_by_work(conn, scope, commit=False, write=False)
            print(f"mentions in scope {'all' if scope is None else len(scope)} (picked in {picked - started:.1f} s)")
            print(" ".join(f"{k} {v}" for k, v in counts.items()))
            print(f"wall time {time.monotonic() - started:.1f} s")
            wrong = False
            if lines is not None:
                result = check_sample(_Overlaid(conn), lines)
                wrong = bool(result["wrong"])
                print(f"credit sample: wrong {len(result['wrong'])} missed {len(result['missed'])}"
                      f" not_found {len(result['not_found'])} checked {result['checked']}")
                for message in result["wrong"]:
                    print("  WRONG", message)
        finally:
            conn.rollback()
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
