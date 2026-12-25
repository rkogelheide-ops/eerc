"""The anchor work index the works match reads (stage B3, the works reports).

A merged work keeps its row and resolves to its survivor through work_redirect; a merged
person through person_redirect.
"""

from typing import Sequence

from catalogue.works.matching import WorkIndex

# A merged work keeps its row (so a reload or rebuild finds it again) and resolves to the
# surviving work through work_redirect.
RESOLVED = "coalesce((select rd.new_id from work_redirect rd where rd.old_id = {0}), {0})"
PERSON = "coalesce((select pr.new_id from person_redirect pr where pr.old_id = {0}), {0})"


def load_index(conn, learned: Sequence[tuple[int, str, str]] = ()) -> tuple[WorkIndex, str]:
    """The index of the anchor works and its version (changes when any anchor work changes).

    Local works stay out: they are found by their key in clustering, so a GND work that a
    later load adds is matched instead of being hidden by an earlier local work. Titles and
    relations of merged works count for the work they were merged into.

    learned: extra (work_id, normalized title, composer key) rows with kind 'learned', in
    memory only (the rematch report tries a variants table before it is loaded).
    """
    with conn.cursor() as cur:
        cur.execute(f"select {RESOLVED.format('w.id')} work_id, wt.normalized, wt.kind, w.composer_key"
                    " from work_title wt join work w on w.id = wt.work_id where w.origin <> 'local'"
                    " order by w.id, wt.normalized, wt.kind")   # a fixed order: the index's lists decide ties (#208)
        rows = [(r["work_id"], r["normalized"], r["kind"], r["composer_key"]) for r in cur]
    rows += [(w, norm, "learned", key) for w, norm, key in learned]
    parents: dict[int, int] = {}
    for r in conn.execute(f"select {RESOLVED.format('from_work_id')} child, {RESOLVED.format('to_work_id')} parent"
                          " from work_relation where type = 'part_of' order by from_work_id"):
        if r["child"] != r["parent"]:
            parents.setdefault(r["child"], r["parent"])
    persons = {r["work_id"]: r["person_id"] for r in conn.execute(
        f"select {RESOLVED.format('id')} work_id, {PERSON.format('composer_person_id')} person_id from work"
        " where origin <> 'local' and composer_person_id is not null")}
    version = conn.execute("select coalesce(max(updated_at)::text, '') || '|' || count(*) v from work"
                           " where origin <> 'local'").fetchone()["v"]
    info: dict[int, tuple[str | None, str | None, str | None]] = {}
    # Every non-local work: the original-case title carries numbers ("Scherzo, D 845") the normalised one loses.
    # A merged work resolves to its survivor: the survivor's own row first, then by id (a fixed order, #208).
    for r in conn.execute(f"select {RESOLVED.format('id')} work_id, catalogue_no, work_type, title from work"
                          f" where origin <> 'local' order by id <> {RESOLVED.format('id')}, id"):
        info.setdefault(r["work_id"], (r["catalogue_no"], r["work_type"], r["title"]))
    return WorkIndex.from_rows(rows, parents, persons, info), version
