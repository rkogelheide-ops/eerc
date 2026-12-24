"""Duplicate anchor works: the GND sometimes holds one work twice (#172).

plan_merges is a pure function over the anchor works; write_redirects (rebuild, stage B3) and
merge_all (incremental path) apply the plan. The plan uses only anchor data, so both paths and
every run give the same merges (#208).
"""

import logging
from collections import defaultdict
from dataclasses import dataclass, replace

from catalogue.works.build import RESOLVED
from catalogue.works.clustering import GENERIC_TITLES
from catalogue.works.matching import TEMPO_WORDS
from catalogue.works.signals import Signals, catalogue_conflict, work_signals
from catalogue.works.text import normalize

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Anchor:
    id: int
    gnd: str | None
    composer_key: str | None
    preferred: frozenset[str]          # normalised preferred titles
    titles: int                        # number of titles of any kind
    parent: int | None                 # the work this one is part of
    signals: Signals


def _mergeable_title(norm: str) -> bool:
    """A named work: not a form, not only tempo words, not a bare number."""
    words = norm.split()
    return bool(words) and norm not in GENERIC_TITLES and not set(words) <= TEMPO_WORDS and not norm.isdigit()


def _shared(a: Anchor, b: Anchor) -> bool:
    return any(_mergeable_title(t) for t in a.preferred & b.preferred)


def _compatible(a: Anchor, b: Anchor) -> bool:
    return (a.composer_key is not None and a.composer_key == b.composer_key and a.parent == b.parent
            and _shared(a, b) and not catalogue_conflict(a.signals, b.signals))


def _rank(a: Anchor) -> tuple:
    """The keeper sorts first: most titles, then lowest GND id (string order), then lowest id."""
    return (-a.titles, a.gnd is None, a.gnd or "", a.id)


def plan_merges(anchors: list[Anchor]) -> list[tuple[int, int]]:
    """(keep, drop) pairs, sorted by drop. A work is in at most one group; a group holds only
    works that meet the pair rule with every member. Parents are resolved through the merges
    planned so far and the plan repeats until nothing new appears, so the children of two
    duplicate parents merge too."""
    redirect: dict[int, int] = {}
    while True:
        def resolve(x):
            while x in redirect:
                x = redirect[x]
            return x
        live = [replace(a, parent=resolve(a.parent) if a.parent is not None else None)
                for a in anchors if a.id not in redirect]
        new = _plan_round(live)
        if not new:
            break
        redirect.update((drop, keep) for keep, drop in new)
    return sorted(((resolve(d), d) for d in redirect), key=lambda p: (p[1], p[0]))


def _plan_round(anchors: list[Anchor]) -> list[tuple[int, int]]:
    buckets: dict[tuple[str, str], list[Anchor]] = defaultdict(list)
    for a in anchors:
        if a.composer_key is None:
            continue
        for t in a.preferred:
            if _mergeable_title(t):
                buckets[(a.composer_key, t)].append(a)
    parent: dict[int, int] = {}

    def find(x: int) -> int:
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    by_id = {a.id: a for a in anchors}
    for members in buckets.values():
        for m in members[1:]:
            parent[find(m.id)] = find(members[0].id)
    components: dict[int, list[Anchor]] = defaultdict(list)
    for a in anchors:
        if a.id in parent:
            components[find(a.id)].append(by_id[a.id])
    pairs: list[tuple[int, int]] = []
    for component in components.values():
        remaining = sorted(component, key=_rank)
        while len(remaining) > 1:
            group = [remaining[0]]
            for a in remaining[1:]:
                if all(_compatible(a, m) for m in group):
                    group.append(a)
            if len(group) > 1:
                pairs += [(group[0].id, a.id) for a in group[1:]]
                taken = {a.id for a in group}
            else:
                taken = {group[0].id}      # no partner: out of the loop, the others may still pair
            remaining = [a for a in remaining if a.id not in taken]
    return sorted(pairs, key=lambda p: (p[1], p[0]))


def load_anchors(conn) -> list[Anchor]:
    """The anchor works without a redirect, with what plan_merges needs."""
    rows = conn.execute(
        "select w.id, w.gnd, w.composer_key, w.title, w.catalogue_no, w.work_type,"
        # the parent resolved through earlier merges, as load_index and plan_merges see it (#208)
        f" (select min({RESOLVED.format('r.to_work_id')}) from work_relation r"
        " where r.from_work_id = w.id and r.type = 'part_of') parent"
        " from work w where w.origin <> 'local' and not exists (select 1 from work_redirect rd where rd.old_id = w.id)"
        " order by w.id").fetchall()
    titles: dict[int, list[tuple[str, str]]] = defaultdict(list)
    for r in conn.execute("select work_id, title, kind from work_title where work_id in"
                          " (select id from work where origin <> 'local') order by work_id"):
        titles[r["work_id"]].append((r["title"], r["kind"]))
    anchors = []
    for r in rows:
        own = titles.get(r["id"], [])
        preferred = frozenset(normalize(t) for t, kind in own if kind == "preferred") | {normalize(r["title"])}
        # original case: single-letter catalogue patterns (D, K, B) depend on it
        sig = work_signals([r["title"]] + [t for t, _ in own], r["catalogue_no"], r["work_type"])
        anchors.append(Anchor(r["id"], r["gnd"], r["composer_key"], frozenset(p for p in preferred if p),
                              len(own), r["parent"], sig))
    return anchors


def write_redirects(conn, pairs: list[tuple[int, int]]) -> int:
    """Rebuild path: redirect rows only (load_index resolves titles and relations); no commit."""
    if not pairs:
        return 0
    cur = conn.execute("insert into work_redirect (old_id, new_id) select * from unnest(%s::bigint[], %s::bigint[])"
                       " on conflict (old_id) do nothing", ([d for _, d in pairs], [k for k, _ in pairs]))
    return cur.rowcount


def merge_all(conn, pairs: list[tuple[int, int]]) -> int:
    """Incremental path: build.merge_works (links and decisions move too) for each pair not merged yet."""
    from catalogue.works import build

    done = 0
    for keep, drop in pairs:
        if conn.execute("select 1 from work_redirect where old_id = %s", (drop,)).fetchone():
            continue
        # keep may have been merged away by an earlier run: follow the redirect
        target = conn.execute("select new_id from work_redirect where old_id = %s", (keep,)).fetchone()
        if target and target["new_id"] == drop:
            continue
        build.merge_works(conn, target["new_id"] if target else keep, drop)
        done += 1
    log.info("merged %d duplicate works", done)
    return done
