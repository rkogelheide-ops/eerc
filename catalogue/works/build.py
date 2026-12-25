"""build-works: link every public side (mention) to the work(s) it carries.

docs/superpowers/specs/2026-12-02-work-level-design.md, "Passes" 2-4; plan
docs/superpowers/plans/2026-12-05-work-level-v1.md, Task 6.

Per side: parse the title (titles), take the composer keys of its authoring credits,
match against the work index (matching), else note its local-work key; non-musical
sides get mention_no_work. After all batches, sides that share a local-work key form
local works (clustering). Hand decisions (work_link_decision) always win: rejected links
are never written, confirmed ones are written with method 'decision'.

Cheap repeat runs: each side's inputs (title, side, source, composer keys, credited persons, build version,
anchor index version) are hashed into mention_work_state.digest; unchanged sides are
skipped, and only rows that differ are written. A re-import recreates changed mentions
(new ids, no state), so the next build handles exactly those.

A full build also works through work_recheck (records whose mentions rederive-sides rewrote,
#77): their keys are re-clustered and their local works redirected where possible; a row is
removed once each of its works has a link or a redirect, the others stay for a later build.

Usage: python -m catalogue.works build [--sample N] [--dry-run]
"""

import hashlib
import json
import logging
from collections import defaultdict
from dataclasses import asdict, dataclass
from typing import Sequence

from catalogue.figures import refresh_figures
from catalogue.progress import Progress
from catalogue.roles import AUTHORING
from catalogue.work_composer_links import METHOD as WORK_COMPOSER
from catalogue.works import clustering
from catalogue.works.clustering import (UnmatchedSide, is_non_musical, local_work_key, plan_local_works,
                                        split_key)
from catalogue.works.matching import WorkIndex, match, select_segments
from catalogue.works.text import composer_key, normalize
from catalogue.works.titles import parse_title

log = logging.getLogger("catalogue.works.build")

BUILD_VERSION = "works-6"   # works-2..4: parts before the whole, parent without composer (#105)
                            # works-5: composer keys skip phrases, particle fallback, person match (#163, #121)
                            # works-6: signals, duplicates (#180 #172)
BATCH = 10_000
KEY_CHUNK = 10_000
PUBLIC = ("from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
          " where s.publishable and r.withdrawn_at is null")
_LINK_COLUMNS = ("status", "method", "confidence", "segment", "title_kind", "side_uncertain")
# A merged work keeps its row (so a reload or rebuild finds it again) and resolves to the
# surviving work through work_redirect.
RESOLVED = "coalesce((select rd.new_id from work_redirect rd where rd.old_id = {0}), {0})"
PERSON = "coalesce((select pr.new_id from person_redirect pr where pr.old_id = {0}), {0})"


@dataclass(frozen=True)
class BuildStats:
    mentions: int
    skipped_unchanged: int
    linked: int
    candidates: int
    local_works_created: int
    no_work: int
    unmatched: int
    rows_written: int
    local_works_redirected: int = 0
    emptied_without_successor: int = 0   # rechecked local works left with no link and no redirect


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


def _persons(conn, ids: list[int]) -> dict[int, tuple[frozenset[int], frozenset[int]]]:
    """mention -> (persons it credits in any role, those credited as accompanist), merged persons
    resolved, for the person match."""
    found: dict[int, tuple[set[int], set[int]]] = defaultdict(lambda: (set(), set()))
    # A work_composer link was made from a work link: never feed it back (#299, as recording_composer).
    for r in conn.execute(f"select mention_id, {PERSON.format('person_id')} person_id, role_category"
                          " from mention_person where mention_id = any(%s) and person_id is not null"
                          " and link_method is distinct from %s", (ids, WORK_COMPOSER)):
        every, accompanists = found[r["mention_id"]]
        every.add(r["person_id"])
        if r["role_category"] == "accompanist":
            accompanists.add(r["person_id"])
    return {mid: (frozenset(e), frozenset(a)) for mid, (e, a) in found.items()}


def formed_local_keys(conn, keys: Sequence[str]) -> set[str]:
    """The keys among these that have a local work (a key without one has nothing to dissolve)."""
    return {r["work_key"] for r in conn.execute("select work_key from work where work_key = any(%s)", (list(keys),))}


# A work_composer link was made from a work link (#299): the works build sees the credit as it was
# before the link, without the person's name and with the category B3b had (an `author` credit it
# showed as `composer` is `author` again, as catalogue.name_linking._AUTHORED restores it).
_BEFORE_WORK_COMPOSER = (f"(case when mp.link_method = '{WORK_COMPOSER}' and mp.role is null and mp.role_term is null"
                         " and mp.role_category in ('composer', 'lyricist') then 'author' else mp.role_category end)")


def _credits(conn, ids: list[int]) -> dict[int, tuple[set[str], str | None, set[str]]]:
    """mention -> (all composer keys, primary key, role categories) from its authoring credits."""
    found: dict[int, tuple[set, set, set]] = defaultdict(lambda: (set(), set(), set()))
    for r in conn.execute(
            f"select mp.mention_id, mp.name_as_credited, {_BEFORE_WORK_COMPOSER} role_category, p.name person_name"
            " from mention_person mp left join person p on p.id = mp.person_id and mp.link_method is distinct from %s"
            f" where mp.mention_id = any(%s) and {_BEFORE_WORK_COMPOSER} = any(%s)",
            (WORK_COMPOSER, ids, sorted(AUTHORING))):
        keys, composer_keys, categories = found[r["mention_id"]]
        categories.add(r["role_category"])
        for name in (r["person_name"], r["name_as_credited"]):
            key = composer_key(name or "")
            if key:
                keys.add(key)
                if r["role_category"] == "composer":
                    composer_keys.add(key)
    return {mid: (keys, min(composer_keys or keys) if keys else None, categories)
            for mid, (keys, composer_keys, categories) in found.items()}


def _digest(index_version: str, m: dict, keys: set[str], primary: str | None,
            persons: tuple[frozenset[int], frozenset[int]]) -> str:
    data = [BUILD_VERSION, index_version, m["code"], m["title"], m["side"], sorted(keys), primary,
            sorted(persons[0]), sorted(persons[1])]
    return hashlib.sha1(json.dumps(data, ensure_ascii=False).encode()).hexdigest()


def _rejected(conn, ids: list[int]) -> set[tuple[int, int]]:
    # Decisions are keyed by matrix_raw: on a record with several mentions with matrix_raw = '' (Discogs sides without a matrix, #77) a decision applies to all of them.
    return {(r["mention_id"], r["work_id"]) for r in conn.execute(
        "select m.id mention_id, d.work_id from work_link_decision d"
        " join source_record r on r.source_id = d.source_id and r.external_id = d.external_id"
        " join mention m on m.source_record_id = r.id and m.matrix_raw = d.matrix_raw"
        " where d.status = 'rejected' and m.id = any(%s)", (ids,))}


def _sync_links(conn, mention_ids: list[int], wanted: dict[tuple[int, int], tuple], condition: str,
                params: tuple = ()) -> int:
    """Make the mention_work rows of these mentions that meet condition equal to wanted."""
    stored = {(r["mention_id"], r["work_id"]): tuple(r[c] for c in _LINK_COLUMNS) for r in conn.execute(
        f"select mention_id, work_id, {', '.join(_LINK_COLUMNS)} from mention_work"
        f" where mention_id = any(%s) and {condition}", (mention_ids, *params))}
    drop = [k for k in stored if k not in wanted]
    put = [(*k, *v) for k, v in wanted.items() if stored.get(k) != _normalised(v)]
    with conn.cursor() as cur:
        if drop:
            cur.executemany("delete from mention_work where mention_id = %s and work_id = %s", drop)
        if put:
            cur.executemany(
                "insert into mention_work (mention_id, work_id, status, method, confidence, segment, title_kind,"
                " side_uncertain, build_version) values (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
                " on conflict (mention_id, work_id) do update set status = excluded.status,"
                " method = excluded.method, confidence = excluded.confidence, segment = excluded.segment,"
                " title_kind = excluded.title_kind, side_uncertain = excluded.side_uncertain,"
                " build_version = excluded.build_version where mention_work.method <> 'decision'",
                [(*p, BUILD_VERSION) for p in put])
    return len(drop) + len(put)


def _normalised(v: tuple) -> tuple:
    """A wanted row as the database returns it (confidence as Decimal with 2 places)."""
    from decimal import Decimal
    status, method, confidence, segment, kind, uncertain = v
    return (status, method, None if confidence is None else Decimal(f"{confidence:.2f}"), segment, kind, uncertain)


def _sync_no_work(conn, mention_ids: list[int], wanted: set[int]) -> int:
    stored = {r["mention_id"] for r in conn.execute(
        "select mention_id from mention_no_work where mention_id = any(%s)", (mention_ids,))}
    drop, add = sorted(stored - wanted), sorted(wanted - stored)
    if drop:
        conn.execute("delete from mention_no_work where mention_id = any(%s)", (drop,))
    if add:
        with conn.cursor() as cur:
            cur.executemany("insert into mention_no_work (mention_id, reason, build_version)"
                            " values (%s, 'non_musical', %s)", [(m, BUILD_VERSION) for m in add])
    return len(drop) + len(add)


def _write_state(conn, states: list[tuple[int, str, list[str]]]) -> None:
    with conn.cursor() as cur:
        cur.executemany("insert into mention_work_state (mention_id, digest, unmatched_keys) values (%s, %s, %s)"
                        " on conflict (mention_id) do update set digest = excluded.digest,"
                        " unmatched_keys = excluded.unmatched_keys", states)


def _local_works(conn, plans) -> tuple[dict[str, int], int]:
    """work_key -> id of the plans' local works, creating missing ones; returns (ids, created)."""
    keys = [p.work_key for p in plans]
    new: set[int] = set()
    with conn.cursor() as cur:
        cur.executemany("insert into work (title, composer_key, origin, status, work_key)"
                        " values (%s, %s, 'local', 'candidate', %s) on conflict (work_key) do nothing returning id",
                        [(p.title, p.composer_key, p.work_key) for p in plans], returning=True)
        while True:
            new.update(r["id"] for r in cur.fetchall())
            if not cur.nextset():
                break
    ids = {r["work_key"]: r["id"] for r in conn.execute(
        f"select {RESOLVED.format('id')} id, work_key from work where work_key = any(%s)", (keys,))}
    titles = [(ids[p.work_key], t, normalize(t), kind) for p in plans if ids[p.work_key] in new
              for t, kind in [(p.title, "as_recorded")] + [(v, "variant") for v in p.variants]]
    if titles:
        with conn.cursor() as cur:
            cur.executemany("insert into work_title (work_id, title, normalized, kind, source)"
                            " values (%s, %s, %s, %s, 'local') on conflict do nothing", titles)
    created = len(new)
    return ids, created


def _cluster(conn, keys: list[str]) -> tuple[int, int]:
    """Local works and their links for the given keys; returns (works created, rows written)."""
    created = written = 0
    for start in range(0, len(keys), KEY_CHUNK):
        chunk = keys[start:start + KEY_CHUNK]
        sides, uncertain, chunk_keys = [], {}, set(chunk)
        for r in conn.execute(
                "select st.mention_id, st.unmatched_keys, m.title, m.side, s.code"
                " from mention_work_state st join mention m on m.id = st.mention_id"
                " join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
                " where st.unmatched_keys && %s::text[] and s.publishable and r.withdrawn_at is null", (chunk,)):
            segments, uncertain[r["mention_id"]] = select_segments(parse_title(r["title"], r["code"]), r["side"])
            for key in chunk_keys.intersection(r["unmatched_keys"]):
                composer, _ = split_key(key)
                for seg in segments:
                    if local_work_key(composer, seg.title) == key:
                        sides.append(UnmatchedSide(r["mention_id"], seg, composer))
                        break
        wanted = {}
        plans = plan_local_works(sides)
        ids, new = _local_works(conn, plans) if plans else ({}, 0)
        created += new
        for plan in plans:
            for mid in plan.mention_ids:
                wanted[(mid, ids[plan.work_key])] = ("candidate", "local", None, plan.title, "original", uncertain[mid])
        # The local links of the chunk's keys (links of keys a side lost went in the batch loop).
        written += _sync_links(conn, sorted({s.mention_id for s in sides}), wanted,
                               f"method = 'local' and work_id in (select {RESOLVED.format('id')} from work"
                               " where work_key = any(%s))",
                               (chunk,))
    return created, written


def redirect_emptied_local_works(conn, left: dict[int, set[int]]) -> int:
    """Redirect local works that lost all their sides to the one work all of them that have a
    link now link to.

    A local duplicate of an anchor work (issue #105) keeps its public id: once every side it
    had links to the same other work and the local work has no link left, its id redirects
    there, as after merge_works. Returns the number of redirects written.
    """
    candidates = sorted(left)
    written = 0
    for start in range(0, len(candidates), KEY_CHUNK):
        chunk = candidates[start:start + KEY_CHUNK]
        empty = [r["id"] for r in conn.execute(
            "select w.id from work w where w.id = any(%s) and w.origin = 'local'"
            " and not exists (select 1 from work_redirect rd where rd.old_id = w.id)"
            " and not exists (select 1 from mention_work mw where mw.work_id = w.id)", (chunk,))]
        if not empty:
            continue
        mentions = sorted({m for w in empty for m in left[w]})
        now: dict[int, set[int]] = defaultdict(set)
        for r in conn.execute(f"select mention_id, {RESOLVED.format('work_id')} work_id from mention_work"
                              " where mention_id = any(%s) and status <> 'rejected'", (mentions,)):
            now[r["mention_id"]].add(r["work_id"])
        pairs = []
        for work in empty:
            # Sides now linked to no work (a key without composer left alone) say nothing about
            # the successor; the others must all link to the same work.
            linked = [now[m] for m in left[work] if now.get(m)]
            common = set.intersection(*linked) - {work} if linked else set()
            if len(common) == 1:
                pairs.append((work, common.pop()))
        if pairs:
            with conn.cursor() as cur:
                cur.executemany("insert into work_redirect (old_id, new_id) values (%s, %s)"
                                " on conflict (old_id) do nothing", pairs)
                cur.executemany("update work set updated_at = now() where id = %s", [(w,) for w, _ in pairs])
            written += len(pairs)
    return written


def _recheck(conn, left_local: dict[int, set[int]]) -> tuple[list[dict], int, int]:
    """Work through work_recheck (rows written by rederive-sides, #77).

    The noted records' old mentions and their work links are gone, so the batch loop never saw
    them leave: re-cluster their keys, and count each noted local work as left by those of the
    record's current sides that carry its title (a title segment normalising to the title part
    of its work_key), so redirect_emptied_local_works can redirect it to the work they now link
    to. A work no current side carries the title of gets no successor from the row. Returns
    (rows read, works created, rows written).
    """
    rows = conn.execute("select source_record_id, work_ids, keys from work_recheck order by source_record_id").fetchall()
    if not rows:
        return [], 0, 0
    created, written = _cluster(conn, sorted({k for r in rows for k in r["keys"]}))
    records = [r["source_record_id"] for r in rows]
    works = sorted({w for r in rows for w in r["work_ids"]})
    titles = {r["id"]: split_key(r["work_key"])[1] for r in conn.execute(
        "select id, work_key from work where id = any(%s) and work_key is not null", (works,))}
    # record -> its current sides with the normalised titles of their selected segments
    sides: dict[int, list[tuple[int, set[str]]]] = defaultdict(list)
    for start in range(0, len(records), KEY_CHUNK):
        for r in conn.execute("select m.source_record_id, m.id, m.title, m.side, s.code from mention m"
                              " join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
                              " where m.source_record_id = any(%s)", (records[start:start + KEY_CHUNK],)):
            segments, _ = select_segments(parse_title(r["title"], r["code"]), r["side"])
            sides[r["source_record_id"]].append((r["id"], {normalize(s.title) for s in segments}))
    for r in rows:
        for work in r["work_ids"]:
            title = titles.get(work)
            matching = {mid for mid, normalised in sides.get(r["source_record_id"], []) if title in normalised}
            if title and matching:
                left_local[work] |= matching
    return rows, created, written


def _emptied_without_successor(conn, work_ids: list[int]) -> set[int]:
    """Local works among these that have no link and no redirect."""
    return {r["id"] for r in conn.execute(
        "select w.id from work w where w.id = any(%s) and w.origin = 'local'"
        " and not exists (select 1 from work_redirect rd where rd.old_id = w.id)"
        " and not exists (select 1 from mention_work mw where mw.work_id = w.id)", (work_ids,))}


def apply_decisions(conn, mention_ids: Sequence[int] | None = None) -> int:
    """Write confirmed and remove rejected links of the hand decisions; returns rows changed."""
    # Decisions are keyed by matrix_raw: on a record with several mentions with matrix_raw = '' (Discogs sides without a matrix, #77) a decision applies to all of them.
    scope = "" if mention_ids is None else " and m.id = any(%(ids)s)"
    params = {"ids": list(mention_ids or []), "v": BUILD_VERSION}
    joins = (" from work_link_decision d join source_record r on r.source_id = d.source_id"
             " and r.external_id = d.external_id join mention m on m.source_record_id = r.id"
             " and m.matrix_raw = d.matrix_raw")
    confirmed = conn.execute(
        "insert into mention_work (mention_id, work_id, status, method, build_version)"
        f" select m.id, d.work_id, 'confirmed', 'decision', %(v)s {joins} where d.status = 'confirmed'{scope}"
        " on conflict (mention_id, work_id) do update set status = 'confirmed', method = 'decision'"
        " where (mention_work.status, mention_work.method) is distinct from ('confirmed', 'decision')", params)
    rejected = conn.execute(
        f"delete from mention_work mw using work_link_decision d join source_record r on r.source_id = d.source_id"
        f" and r.external_id = d.external_id join mention m on m.source_record_id = r.id"
        f" and m.matrix_raw = d.matrix_raw where d.status = 'rejected' and mw.mention_id = m.id"
        f" and mw.work_id = d.work_id{scope}", params)
    return confirmed.rowcount + rejected.rowcount


def build_works(conn, *, mention_ids: Sequence[int] | None = None, dry_run: bool = False) -> BuildStats:
    """Run the build over the public mentions (or only mention_ids); see the module docstring.

    Commits per batch; with dry_run nothing is committed (everything is rolled back at the end).
    """
    index, index_version = load_index(conn)
    scope, params = PUBLIC, []
    if mention_ids is not None:
        scope, params = PUBLIC + " and m.id = any(%s)", [list(mention_ids)]
    total = conn.execute(f"select count(*) n {scope}", params).fetchone()["n"]
    progress = Progress("build-works", total)
    counts = defaultdict(int)
    left_local: dict[int, set[int]] = defaultdict(set)     # local work -> sides that left it
    last = 0
    while True:
        batch = conn.execute(f"select m.id, m.title, m.side, s.code {scope} and m.id > %s order by m.id limit %s",
                             params + [last, BATCH]).fetchall()
        if not batch:
            break
        last = batch[-1]["id"]
        ids = [m["id"] for m in batch]
        credits = _credits(conn, ids)
        persons = _persons(conn, ids)
        states = {r["mention_id"]: r for r in conn.execute(
            "select mention_id, digest, unmatched_keys from mention_work_state where mention_id = any(%s)", (ids,))}
        rejected = _rejected(conn, ids)
        wanted, no_work, new_states, changed, touched_keys, generic = {}, set(), [], [], set(), set()
        for m in batch:
            keys, primary, categories = credits.get(m["id"], (set(), None, set()))
            person_ids, accompanist_ids = persons.get(m["id"], (frozenset(), frozenset()))
            digest = _digest(index_version, m, keys, primary, (person_ids, accompanist_ids))
            old = states.get(m["id"])
            if old is not None and old["digest"] == digest:
                counts["skipped"] += 1
                continue
            changed.append(m["id"])
            unmatched: list[str] = []
            if is_non_musical(m["title"], categories):
                no_work.add(m["id"])
            else:
                segments = parse_title(m["title"], m["code"])
                found = match(segments, keys, index, m["side"], person_ids, accompanist_ids)
                matches = [x for x in found if (m["id"], x.work_id) not in rejected]
                for x in matches:
                    wanted[(m["id"], x.work_id)] = ("candidate", x.method, x.confidence, x.segment, x.title_kind,
                                                    x.side_uncertain)
                if matches:
                    counts["linked"] += 1
                    counts["candidates"] += len(matches)
                elif not found:      # all matches rejected by hand: no local duplicate either
                    unmatched = sorted({local_work_key(primary, s.title)
                                        for s in select_segments(segments, m["side"])[0] if normalize(s.title)})
                    counts["unmatched"] += 1
            # Clustering of a key depends only on which sides carry it: re-cluster the keys a side
            # gained or lost, not every key of a side that was re-matched (a full rebuild after a
            # version change re-matches every side but changes few keys).
            # A composer-less key of a generic title forms no local work: re-cluster it, so a work
            # it formed before the title counted as generic loses its sides (#121).
            generic.update(k for k in unmatched if k.startswith("-|") and k[2:] in clustering.GENERIC_TITLES)
            if old is None:
                touched_keys.update(unmatched)
            else:
                touched_keys.update(set(unmatched).symmetric_difference(old["unmatched_keys"]))
            new_states.append((m["id"], digest, unmatched))
        if changed:
            counts["rows"] += _sync_links(conn, changed, wanted, "method not in ('decision', 'local')")
            counts["rows"] += _sync_no_work(conn, changed, no_work)
            _write_state(conn, new_states)
            # Local links whose key the side no longer has (title or credits changed, now matched).
            dropped = conn.execute(
                "delete from mention_work mw using mention_work_state st where mw.mention_id = any(%s)"
                " and mw.method = 'local' and st.mention_id = mw.mention_id and not exists (select 1 from work w"
                f" where w.work_key = any(st.unmatched_keys) and {RESOLVED.format('w.id')} = mw.work_id)"
                " returning mw.mention_id, mw.work_id", (changed,)).fetchall()
            counts["rows"] += len(dropped)
            for r in dropped:
                left_local[r["work_id"]].add(r["mention_id"])
            counts["no_work"] += len(no_work)
        if generic - touched_keys:      # only keys that formed a local work have one to dissolve
            touched_keys |= formed_local_keys(conn, sorted(generic - touched_keys))
        # Cluster per batch, so a run that stops half-way leaves no key unclustered.
        created, written = _cluster(conn, sorted(touched_keys))
        counts["created"] += created
        counts["rows"] += written
        if not dry_run:
            conn.commit()
        progress.advance(len(batch))
    # Records whose mentions rederive-sides rewrote: only a full build works through them.
    rechecked = []
    if mention_ids is None:
        rechecked, created, written = _recheck(conn, left_local)
        counts["created"] += created
        counts["rows"] += written
    counts["rows"] += apply_decisions(conn, mention_ids)
    redirected = redirect_emptied_local_works(conn, left_local)
    counts["rows"] += redirected
    emptied: set[int] = set()
    if rechecked:
        emptied = _emptied_without_successor(conn, sorted({w for r in rechecked for w in r["work_ids"]}))
        # A row whose works all have a link or a redirect (or are gone) is done; the others stay,
        # so a later full build retries them.
        done = [r["source_record_id"] for r in rechecked if not emptied.intersection(r["work_ids"])]
        if done and not dry_run:     # a dry run rolls back anyway; keep the rows explicitly
            conn.execute("delete from work_recheck where source_record_id = any(%s)", (done,))
    stats = BuildStats(total, counts["skipped"], counts["linked"], counts["candidates"], counts["created"],
                       counts["no_work"], counts["unmatched"], counts["rows"], redirected, len(emptied))
    if dry_run:
        conn.rollback()
    else:
        conn.execute("insert into import_run (source_id, finished_at, status, n_changed, note)"
                     " values (null, now(), 'done', %s, %s)",
                     (stats.rows_written, f"build-works {BUILD_VERSION}: {json.dumps(asdict(stats))}"))
        conn.commit()
    log.info("%s", progress.line())
    log.info("build-works: %s", stats)
    return stats


def record_work_decision(conn, mention_id: int, work_id: int, status: str, decided_by: str,
                         reason: str | None = None) -> None:
    """Store a hand decision on a side-work link (kept across rebuilds and re-imports); commits."""
    if status not in ("confirmed", "rejected"):
        raise ValueError(f"status must be confirmed or rejected, not {status!r}")
    # Decisions are keyed by matrix_raw: on a record with several mentions with matrix_raw = '' (Discogs sides without a matrix, #77) a decision applies to all of them.
    conn.execute(
        "insert into work_link_decision (source_id, external_id, matrix_raw, work_id, status, reason, decided_by)"
        " select r.source_id, r.external_id, m.matrix_raw, %s, %s, %s, %s from mention m"
        " join source_record r on r.id = m.source_record_id where m.id = %s"
        " on conflict (source_id, external_id, matrix_raw, work_id) do update set status = excluded.status,"
        " reason = excluded.reason, decided_by = excluded.decided_by, decided_at = now()",
        (work_id, status, reason, decided_by, mention_id))
    if status == "rejected":
        conn.execute("delete from mention_work where mention_id = %s and work_id = %s", (mention_id, work_id))
    apply_decisions(conn, [mention_id])
    conn.commit()


def merge_works(conn, keep: int, drop: int) -> None:
    """Merge work `drop` into `keep`; commits.

    Links and decisions move to keep, and a redirect drop -> keep is written. The row of drop
    stays with its titles, relations, GND id or work_key, so the next load-works updates it
    instead of creating the GND record again, and build-works resolves its key and titles to
    keep (RESOLVED) instead of forming the local work again. A work with a work_redirect row
    is merged: readers show the work it redirects to.
    """
    conn.execute("insert into mention_work select mention_id, %s, status, method, confidence, segment, title_kind,"
                 " side_uncertain, build_version from mention_work where work_id = %s on conflict do nothing",
                 (keep, drop))
    conn.execute("delete from mention_work where work_id = %s", (drop,))
    conn.execute("update work_link_decision d set work_id = %s where work_id = %s and not exists"
                 " (select 1 from work_link_decision e where e.source_id = d.source_id and e.external_id = d.external_id"
                 " and e.matrix_raw = d.matrix_raw and e.work_id = %s)", (keep, drop, keep))
    conn.execute("delete from work_link_decision where work_id = %s", (drop,))
    conn.execute("update work_redirect set new_id = %s where new_id = %s", (keep, drop))
    conn.execute("insert into work_redirect (old_id, new_id) values (%s, %s)", (drop, keep))
    conn.execute("update work set updated_at = now() where id = any(%s)", ([keep, drop],))
    conn.commit()


def main(argv: list[str] | None = None) -> BuildStats:
    import argparse

    from catalogue.db import connect, pipeline_lock

    parser = argparse.ArgumentParser(prog="python -m catalogue.works build")
    parser.add_argument("--sample", type=int, help="only N random public mentions (runtime estimates)")
    parser.add_argument("--dry-run", action="store_true", help="compute everything, write nothing")
    args = parser.parse_args(argv)
    with connect() as conn:
        ids = None
        if args.sample:
            ids = [r["id"] for r in conn.execute(f"select m.id {PUBLIC} order by random() limit %s", (args.sample,))]
        # A dry run holds the lock too: its one long transaction locks the rows it writes.
        with pipeline_lock(conn):
            stats = build_works(conn, mention_ids=ids, dry_run=args.dry_run)
            if not args.dry_run:
                refresh_figures(conn)   # the search counts discs per work from the snapshot
            return stats
