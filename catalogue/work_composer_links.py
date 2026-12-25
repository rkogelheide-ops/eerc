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

import time
from typing import NamedTuple

from catalogue.name_linking import _AUTHORED, _Index, _load_index, linkable, name_key
from catalogue.progress import Progress
from catalogue.roles import AUTHORING

METHOD = "work_composer"
ALLOWED_METHODS = ("composer_exact", "parent_part", "composer_variant", "composer_person", "composer_fuzzy")
FUZZY = "composer_fuzzy"
CHUNK = 20_000
# A merged-away work counts with its survivor's composer, a merged-away person as its survivor
# (as catalogue.works.build; not imported from there, which imports this module).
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


def link_by_work(conn, mention_ids: set[int] | None = None, commit: bool = True) -> dict[str, int | float]:
    """Re-evaluate rule W for the credits of these mentions (None: all credits).

    In scope are credits on mentions of a holding source, without authority hints, unlinked or
    linked by work_composer, whose derived category is an authoring one. Credits linked by
    authority or by name are never touched.

    Returns "work_composer": links held after the run, "changed": credits written with a new or
    different link, "cleared": work_composer links removed, "credits": credits decided, and the
    seconds spent loading the person index ("index_s") and deciding and writing ("decide_s").
    Runs in the caller's transaction; commits at the end unless commit is False.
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
    progress = Progress("B3b work composer links: credits decided", total)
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

    changed = conn.execute(
        "update mention_person mp set person_id = l.person_id, link_method = %s, role_category = l.role_category"
        " from _wc_link l where mp.mention_id = l.mention_id and mp.position = l.position"
        " and (mp.person_id, mp.link_method, mp.role_category)"
        "   is distinct from (l.person_id, %s, l.role_category)", (METHOD, METHOD)).rowcount
    cleared = conn.execute(
        f"update mention_person mp set person_id = null, link_method = null, role_category = {_AUTHORED}"
        " where mp.link_method = %s"
        " and not exists (select 1 from _wc_link l where l.mention_id = mp.mention_id and l.position = mp.position)"
        f"{scope}", (METHOD,)).rowcount
    held = conn.execute("select count(*) n from _wc_link").fetchone()["n"]
    counts = {METHOD: held, "changed": changed, "cleared": cleared, "credits": total,
              "index_s": round(loaded - started, 1), "decide_s": round(time.monotonic() - loaded, 1)}
    if commit:
        conn.commit()
    return counts
