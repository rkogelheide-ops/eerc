"""Decide which recordings with the same matrix in different label scopes are one recording.

Issue #104 part (a). A matrix number is only unique inside a series (a "scope":
"gramophone", "label:14", "decca", ...). Two recordings with the same matrix in
different scopes are merged only when the records' own facts agree.

Evidence per pair (all of it taken from source facts; derived facts never count
as evidence, which the DB queries of the later task enforce):

- title:     title similarity (trigram), compared with TITLE_THRESHOLD
- performer: a shared performer credit, matched only by the methods in
             EVIDENCE_PERSON_METHODS and the roles in PERFORMER_ROLES
- work:      a shared work

Classes:

- strong: similar title AND (shared performer OR shared work). Merged.
- weak:   a similar title alone, or performer AND work without a similar title.
          Not merged; only reported.
- None:   anything else, e.g. a shared performer alone.

Why a shared person alone is not enough: the control with the same scope pairs
but the number shifted by one (n vs n+1, 3,000 pairs; spec "Findings") shows
similar title in 19 % and a shared person in 44 %. Neighbouring matrices are
often the same artist, so a person says little. A false merge is worse than a
missed one, so only the strong class is merged.

Strong pairs are united transitively into groups. A group that spans more than
MAX_GROUP_SCOPES distinct scopes is held back for review instead of merged, and so
is a group with two members of one family (the scope's part before "/"): pairs never
join sub-scopes of one family, and a third label must not either, because a split
rule of part 1 is never undone by evidence.
"""

from collections import defaultdict
from dataclasses import dataclass
from typing import Literal

from catalogue.linking import TITLE_THRESHOLD

PERFORMER_ROLES = ("performer", "vocal", "instrumental", "ensemble", "conductor", "accompanist")
EVIDENCE_PERSON_METHODS = ("authority", "unique_name")
# #266: an ensemble linked by name is no evidence; only its authority link is (alias mp).
ENSEMBLE_NAME_LINK_EXCLUDED = (
    "(mp.role_category is distinct from 'ensemble' or mp.link_method is not distinct from 'authority')")
MAX_GROUP_SCOPES = 4
# pair_evidence's cost grows with the square of its batch: keep batches small.
EVIDENCE_BATCH = 1000


@dataclass(frozen=True)
class PairEvidence:
    a: int  # recording id, a < b
    b: int
    scope_a: str
    scope_b: str
    title: float
    performer: bool
    work: bool


@dataclass(frozen=True)
class Group:
    members: tuple[int, ...]
    target: int
    pairs: tuple[PairEvidence, ...]


def classify(e: PairEvidence, title_threshold: float = TITLE_THRESHOLD) -> Literal["strong", "weak"] | None:
    similar = e.title >= title_threshold
    if similar and (e.performer or e.work):
        return "strong"
    if similar or (e.performer and e.work):
        return "weak"
    return None


# Recordings with a parsed key that has mentions of its own. A key's mentions are those
# with coalesce(own_recording_id, recording_id) = its id, so a recording merged away
# keeps its mentions (and its evidence). Written as two exists so both use an index.
_KEYED = """
    select r.id, r.prefix, r.number, r.suffix,
           split_part(split_part(r.matrix_key, '|', 1), '/', 1) as family_scope
      from recording r
     where r.prefix <> '' and r.number <> ''
       and (exists (select 1 from mention m where m.recording_id = r.id and m.own_recording_id is null)
            or exists (select 1 from mention m where m.own_recording_id = r.id))
"""

_CANDIDATE_PAIRS = f"""
    with keyed as ({_KEYED}),
    pairs as (
      select x.id as a, y.id as b
        from keyed x
        join keyed y on y.prefix = x.prefix and y.number = x.number and y.suffix = x.suffix
                    and y.id > x.id and y.family_scope <> x.family_scope
       where x.id > %(after)s)
    select a, b from pairs
"""
# A page ends after the a of its limit-th pair (soft cap, see candidate_pairs).
_PAGE_END = """
     where a <= coalesce((select a from pairs order by a, b offset %(offset)s limit 1), a)
"""


def candidate_pairs(conn, *, after: int = 0, limit: int | None = None) -> list[tuple[int, int]]:
    """Recordings (a, b), a < b, with the same prefix|number|suffix in different families.

    The family of a scope is its part before "/": sub-scopes of one family
    ("gramophone", "gramophone/zonophone") never pair. Raw keys and keys without
    a prefix never pair. Ordered by (a, b); only a > after.

    limit is a soft cap: a page holds at least `limit` pairs (if there are that
    many) and always all pairs of its last a, so the next page resumes losslessly
    with after = the last a.
    """
    sql = _CANDIDATE_PAIRS + ("" if limit is None else _PAGE_END) + " order by a, b"
    rows = conn.execute(sql, {"after": after, "offset": max(limit or 1, 1) - 1})
    return [(r["a"], r["b"]) for r in rows]


# Evidence for a batch of pairs in one query. km: every mention of each key (by its own
# recording); titles are split into " / " parts and unaccented like
# catalogue.linking.title_similarity. Persons count only with a performer role and a
# link method that is a source fact (never 'recording_context').
_PAIR_EVIDENCE = f"""
    with p as (select * from unnest(%(a)s::bigint[], %(b)s::bigint[]) as p(a, b)),
    k as (select a as id from p union select b from p),
    km as (select k.id as key, m.id as mention_id, m.title
             from k join mention m on m.recording_id = k.id and m.own_recording_id is null
           union all
           select k.id, m.id, m.title
             from k join mention m on m.own_recording_id = k.id),
    kt as (select distinct km.key, catalogue_unaccent(part) as part
             from km cross join lateral unnest(string_to_array(km.title, ' / ')) as part
            where km.title is not null and part ~ '[[:alnum:]]'),
    kp as (select distinct km.key, mp.person_id
             from km join mention_person mp on mp.mention_id = km.mention_id
            where mp.person_id is not null
              and mp.role_category = any(%(roles)s) and mp.link_method = any(%(methods)s)
              and {ENSEMBLE_NAME_LINK_EXCLUDED}),
    kw as (select distinct km.key, mw.work_id
             from km join mention_work mw on mw.mention_id = km.mention_id
            where mw.status <> 'rejected')
    select p.a, p.b,
           split_part(ra.matrix_key, '|', 1) as scope_a,
           split_part(rb.matrix_key, '|', 1) as scope_b,
           coalesce((select max(similarity(x.part, y.part))
                       from kt x join kt y on y.key = p.b
                      where x.key = p.a), 0) as title,
           exists (select 1 from kp x join kp y on y.person_id = x.person_id
                    where x.key = p.a and y.key = p.b) as performer,
           exists (select 1 from kw x join kw y on y.work_id = x.work_id
                    where x.key = p.a and y.key = p.b) as work
      from p
      join recording ra on ra.id = p.a
      join recording rb on rb.id = p.b
     order by p.a, p.b
"""


def pair_evidence(conn, pairs: list[tuple[int, int]]) -> list[PairEvidence]:
    """Evidence for each pair (a < b), from the mentions of each key: one query per call."""
    if not pairs:
        return []
    rows = conn.execute(_PAIR_EVIDENCE, {
        "a": [a for a, _ in pairs], "b": [b for _, b in pairs],
        "roles": list(PERFORMER_ROLES), "methods": list(EVIDENCE_PERSON_METHODS)})
    return [PairEvidence(r["a"], r["b"], r["scope_a"], r["scope_b"], float(r["title"]),
                         r["performer"], r["work"]) for r in rows]


def plan_groups(strong: list[PairEvidence], mention_counts: dict[int, int]) -> tuple[list[Group], list[Group]]:
    """Union the strong pairs; return (merged, held_back) groups."""
    parent: dict[int, int] = {}

    def find(x: int) -> int:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for p in strong:
        parent[find(p.a)] = find(p.b)

    pairs_by_root: dict[int, list[PairEvidence]] = defaultdict(list)
    members_by_root: dict[int, set[int]] = defaultdict(set)
    for p in strong:
        root = find(p.a)
        pairs_by_root[root].append(p)
        members_by_root[root].update((p.a, p.b))

    merged: list[Group] = []
    held_back: list[Group] = []
    for root in sorted(members_by_root, key=lambda r: min(members_by_root[r])):
        members = tuple(sorted(members_by_root[root]))
        target = min(members, key=lambda m: (-mention_counts.get(m, 0), m))
        pairs = tuple(pairs_by_root[root])
        group = Group(members, target, pairs)
        (held_back if hold_reason(group) else merged).append(group)
    return merged, held_back


def hold_reason(group: Group) -> str | None:
    """Why this group is held back instead of merged, or None."""
    scopes = {s for p in group.pairs for s in (p.scope_a, p.scope_b)}
    if len(scopes) > MAX_GROUP_SCOPES:
        return f"strong group of {len(group.members)} keys over {len(scopes)} scopes"
    scope_of = {m: s for p in group.pairs for m, s in ((p.a, p.scope_a), (p.b, p.scope_b))}
    if len({_family(s) for s in scope_of.values()}) < len(group.members):
        return f"strong group of {len(group.members)} keys with two keys of one family"
    return None


def _family(scope: str) -> str:
    """A scope's family: its part before "/" ("gramophone/zonophone" -> "gramophone")."""
    return scope.split("/", 1)[0]


def _pair_json(p: PairEvidence) -> dict:
    return {"a": p.a, "b": p.b, "title": round(p.title, 3), "performer": p.performer, "work": p.work}


def desired_links(groups: list[Group]) -> dict[int, tuple[int, dict]]:
    """{from_id: (into_id, evidence)} for every member other than its group's target."""
    links = {}
    for g in groups:
        for m in g.members:
            if m != g.target:
                pairs = [_pair_json(p) for p in g.pairs if m in (p.a, p.b)]
                links[m] = (g.target, {"pairs": pairs})
    return links
