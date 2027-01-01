"""Works: EERC works with one title, and the GND works they may be."""

import gzip
import json
import re
from collections.abc import Iterator

from catalogue.works.clustering import GENERIC_TITLES
from catalogue.works.gnd import from_lobid
from catalogue.works.text import composer_key, normalize, trigram_similarity
from pilot.model import EASY, HARD, OPEN, Raw
from pilot.tasks.common import (AUTHORS, PERFORMERS, SIZE, TITLE_KEY, Mention, Paths, all_pairs, by_chance, credited,
                                distinct, load_mentions, records_of, without_empty)
from rebuild.lab.files import Export, quoted

CANDIDATES = 10
SHOWN_NUMBERS = 8
# A matrix without spaces and signs; a short one is found on many discs.
MATRIX_KEY = ("case when length(regexp_replace(matrix_raw, '[^0-9]', '', 'g')) >= 4"
              " then regexp_replace(lower(matrix_raw), '[^a-z0-9]', '', 'g') end")
SHOWN_ENTRIES = 40          # entries read per work to describe it
NO_PROOF = ("recording", "recording_weak")      # links that rest on the matrix itself


def _name(title: str | None, composer: str | None) -> str:
    """A GND work by title and composer; the export has no GND number, and equal ones look the same to the model."""
    return f"{normalize(title or '')}|{composer or ''}"


def _gnd_index(export: Export, paths: Paths) -> None:
    """gnd: the GND works with all their titles. Parsing them takes a while, so the result is kept."""
    file = paths.cache / "gnd.jsonl"
    if not file.exists():
        paths.cache.mkdir(parents=True, exist_ok=True)
        part = file.with_suffix(".part")
        with gzip.open(paths.gnd, "rt", encoding="utf-8") as lines, open(part, "w", encoding="utf-8", newline="\n") as out:
            for line in lines:
                if work := from_lobid(json.loads(line)):
                    titles = distinct(t for t, _, _ in work.titles)
                    out.write(json.dumps({
                        "gnd": work.external_id, "title": work.title, "composer": work.composer_name,
                        "composer_key": composer_key(work.composer_name or ""), "part_of": work.parent_name,
                        "number": work.catalogue_no, "titles": titles,
                        "norms": distinct(normalize(t) for t in titles)}, ensure_ascii=False) + "\n")
        part.replace(file)
    export.db.execute(
        "create table if not exists gnd as select * from read_ndjson(" + quoted(file) + ", columns = {gnd: 'VARCHAR', title: 'VARCHAR',"
        " composer: 'VARCHAR', composer_key: 'VARCHAR', part_of: 'VARCHAR', number: 'VARCHAR', titles: 'VARCHAR[]', norms: 'VARCHAR[]'})")


class _Candidates:
    """The GND works for groups of entries: those with the title, then similar titles of a credited composer."""

    def __init__(self, export: Export, paths: Paths, titles: set[str], composers: set[str]) -> None:
        _gnd_index(export, paths)
        rows = list(dict(zip(("gnd", "title", "composer", "key", "part_of", "number", "titles", "norms"), row))
                    for row in export.db.execute(
            "select * from gnd where list_has_any(norms, $1::varchar[]) or composer_key in (select unnest($2::varchar[])) order by gnd",
            [sorted(titles), sorted(composers)]).fetchall())
        self.by_title, self.by_composer = {}, {}
        for row in rows:
            for norm in row["norms"]:
                self.by_title.setdefault(norm, []).append(row)
            self.by_composer.setdefault(row["key"], []).append(row)

    def find(self, title: str, composers: list[str]) -> tuple[list[dict], list[str]]:
        """(facts, names) of at most CANDIDATES works."""
        same = sorted(self.by_title.get(title, ()), key=lambda w: w["key"] not in composers)
        similar = [(max((trigram_similarity(title, n) for n in w["norms"]), default=0), w)
                   for key in composers for w in self.by_composer.get(key, ())]
        similar = [w for _, w in sorted((s for s in similar if s[0] > 0.3), key=lambda s: (-s[0], s[1]["gnd"]))]
        found = {}
        for work in same + similar:
            found.setdefault((_name(work["title"], work["key"]), work["part_of"], work["number"]), work)
        chosen = list(found.values())[:CANDIDATES]
        return [without_empty({"title": w["title"], "other_titles": [t for t in w["titles"] if t != w["title"]][:5],
                               "composer": w["composer"], "part_of": w["part_of"], "catalogue_number": w["number"]})
                for w in chosen], [_name(w["title"], w["key"]) for w in chosen]


def _prepare(export: Export) -> None:
    """linked_work: the links in use. titled_work: the works in use with their normalised titles. numbered: the
    numbers of a record. settled: titles with two works that share a recording, a disc, a number or a matrix;
    they are left to a rule (#408)."""
    db = export.db
    if db.execute("select count(*) from duckdb_tables() where table_name = 'titled_work'").fetchone()[0]:
        return
    db.execute("create table linked_work as select mention_id, work_id, method from mention_work where status <> 'rejected'")
    works = db.execute("select work_id, title from work where title is not null and work_id in"
                       " (select work_id from linked_work)").fetchall()
    db.execute("create table titled_work (work_id bigint, norm varchar)")
    norms = [(w, n) for w, n in ((w, normalize(t)) for w, t in works) if n and n not in GENERIC_TITLES]
    db.execute("insert into titled_work select unnest($1::bigint[]), unnest($2::varchar[])", [[w for w, _ in norms], [n for _, n in norms]])
    db.execute("create table numbered as select distinct record_id,"
               " coalesce(family, 'label ' || label_id) || '|' || catalog_body number from issue"     # many labels have no family
               " where coalesce(family, 'label ' || label_id) is not null and catalog_body is not null and not coalesce(uncertain, false)")
    db.execute("create table placed as select distinct norm, work_id, record_id, merged_recording_id, disc_id,"
               f" {MATRIX_KEY} matrix from titled_work"
               " join linked_work using (work_id) join mention using (mention_id) join record using (record_id)")
    db.execute("create table settled as select distinct norm from (" + " union all ".join(
        f"select norm from {source} where {column} is not null group by norm, {column} having count(distinct work_id) > 1"
        for source, column in (("placed", "merged_recording_id"), ("placed", "disc_id"), ("placed", "matrix"),
                               ("placed join numbered using (record_id)", "number"))) + ")")


def _entry(mentions: list[Mention], n: int) -> dict:
    return without_empty({"titles": distinct((m.title for m in mentions), 5), "credited_authors": credited(mentions, AUTHORS),
                          "performers": distinct((p for m in mentions for p in m.names(PERFORMERS)), 8),
                          "labels_and_numbers": distinct((n for m in mentions for n in m.numbers), SHOWN_NUMBERS),
                          "matrices": distinct((m.matrix for m in mentions), SHOWN_NUMBERS),
                          "sources": sorted({m.record[0] for m in mentions}), "number_of_entries": n})


def _spellings(matrix: str | None) -> list[str]:
    """The matrix and its number alone: W 82040 and 1-82040-B are the same one."""
    return [matrix, *re.findall(r"\d{4,}", matrix)] if matrix else []


def _composers(mentions: list[Mention]) -> list[str]:
    return distinct(composer_key(name) for m in mentions for name in m.names(AUTHORS))


def _raws(export: Export, paths: Paths, groups: list[dict]) -> Iterator[Raw]:
    """groups: kind, title, entries [(mention IDs, number of entries)], truth, rule."""
    mentions = load_mentions(export, [m for g in groups for ids, _ in g["entries"] for m in ids])
    for g in groups:
        g["mentions"] = [[mentions[m] for m in ids] for ids, _ in g["entries"]]
        g["composers"] = distinct(k for entry in g["mentions"] for k in _composers(entry))
    candidates = _Candidates(export, paths, {g["title"] for g in groups}, {k for g in groups for k in g["composers"]})
    for g in groups:
        proof = g["mentions"][0][0].matrix if g["kind"] == HARD else None
        facts, names = candidates.find(g["title"], g["composers"])
        yield Raw(g["kind"], [_entry(ms, n) for ms, (_, n) in zip(g["mentions"], g["entries"])],
                  [records_of(ms) for ms in g["mentions"]], all_pairs(len(g["entries"])), truth=g.get("truth"),
                  rule=g.get("rule", []), hidden={i: _spellings(proof) for i in range(1, len(g["entries"])) if proof}, candidates=facts, candidate_ids=names)


SAME_TITLE = "select norm, list(work_id order by work_id) works from titled_work group by 1 having count(*) {}"
BY_RULE = "norm in (select norm from settled)"


def open_groups(export: Export, paths: Paths, seed: int, limit: int) -> Iterator[Raw]:
    _prepare(export)
    chosen = export.db.execute(f"select * from ({SAME_TITLE.format(SIZE)}) where not {BY_RULE} order by {by_chance('norm', seed)} limit {limit}").fetchall()
    entries = {w: (ids, n) for w, ids, n in export.db.execute(
        f"select work_id, list(distinct mention_id order by hash(mention_id), mention_id)[:{SHOWN_ENTRIES}], count(distinct mention_id)"
        " from linked_work where work_id in (select unnest($1::bigint[])) group by 1", [[w for _, works in chosen for w in works]]).fetchall()}
    yield from _raws(export, paths, [{"kind": OPEN, "title": norm, "entries": [entries[w] for w in works]} for norm, works in chosen])


def _prepare_known(export: Export) -> None:
    """named: entries linked by title and composer. single: those of one work; GND can hold a work twice, so
    title and composer count. proven: entries without an author on a recording whose
    other entries name exactly one such work of the same title."""
    db = export.db
    key = TITLE_KEY.format("m.title")
    db.execute(f"create table if not exists named as select m.mention_id, m.merged_recording_id r, m.confirmed, {key} t, l.work_id,"
               " concat(w.title, '|', w.composer_key) name from mention m join linked_work l using (mention_id) join work w using (work_id)"
               " where w.origin = 'gnd' and l.method = 'composer_exact'")
    db.execute("create table if not exists single as select * from named where mention_id not in"
               " (select mention_id from named group by 1 having count(distinct name) > 1)")
    db.execute(f"create table if not exists anonymous as select m.mention_id, m.merged_recording_id r, {key} t, n.work_id from mention m join"
               " (select r, min(work_id) work_id from named where confirmed and r is not null group by 1 having count(distinct work_id) = 1) n"
               " on n.r = m.merged_recording_id where m.confirmed and m.mention_id not in"
               f" (select mention_id from credit where category in {AUTHORS})")
    db.execute("create table if not exists proven as select a.* from anonymous a where length(t) > 3 and exists"
               " (select 1 from single n where n.t = a.t and n.work_id = a.work_id and n.r is distinct from a.r)")


def _places(export: Export, mentions: list[int]) -> dict[int, set[str]]:
    """Per entry its record, disc, numbers and matrix. Entries that share one are a case for a rule."""
    found = {m: set() for m in mentions}
    for mention, place in export.db.execute(
            f"with chosen as (select mention_id, record_id, disc_id, {MATRIX_KEY} matrix from mention join record using (record_id)"
            " where mention_id in (select unnest($1::bigint[])))"
            " select mention_id, 'record ' || record_id from chosen union all select mention_id, 'disc ' || disc_id from chosen"
            " where disc_id is not null union all select mention_id, 'matrix ' || matrix from chosen where matrix is not null"
            " union all select mention_id, 'number ' || number from chosen join numbered using (record_id)", [sorted(found)]).fetchall():
        found[mention].add(place)
    return found


def known_groups(export: Export, paths: Paths, seed: int, limit: int) -> Iterator[Raw]:
    _prepare(export)
    _prepare_known(export)
    db, groups = export.db, []
    rivals = "t in (select t from single group by 1 having count(distinct name) > 1)"
    for where in (rivals, f"not ({rivals})"):
        for mention, recording, title, work in db.execute(
                f"select mention_id, r, t, work_id from (select *, row_number() over (partition by t order by {by_chance('mention_id', seed)}) i"
                f" from proven) where i = 1 and {where} order by {by_chance('t', seed)} limit {limit}").fetchall():
            groups.append({"kind": HARD, "title": title, "first": mention, "recording": recording, "work": work})
    for title, work, mentions in db.execute(
            "select t, work_id, list(mention_id order by mention_id)[:2] from (select t, work_id, r, min(mention_id) mention_id from single"
            f" where r is not null and length(t) > 3 group by all) group by t, work_id having count(*) > 1 order by {by_chance('t', seed)}, work_id"
            f" limit {limit}").fetchall():
        groups.append({"kind": EASY, "title": title, "work": work, "entries": [([m], 1) for m in mentions]})
    others = {}         # title -> [(work, entries, number)] of the entries that name a composer
    for title, work, recording, ids, n in db.execute(
            f"select t, work_id, r, list(mention_id order by mention_id)[:{SHOWN_ENTRIES}], count(*) from single"
            " where t in (select unnest($1::varchar[])) group by 1, 2, 3 order by 1, 2, 3", [[g["title"] for g in groups]]).fetchall():
        others.setdefault(title, {}).setdefault(work, []).append((recording, ids, n))
    names = {w: _name(t, c) for w, t, c in db.execute("select work_id, title, composer_key from work where origin = 'gnd'"
                                                      " and work_id in (select work_id from named)").fetchall()}
    places = _places(export, [g["first"] for g in groups if g["kind"] == HARD]
                     + [m for works in others.values() for rows in works.values() for _, ids, _ in rows for m in ids])
    own = set(db.execute(f"select mention_id, work_id from linked_work where method not in {NO_PROOF}").fetchall())
    for g in groups:
        g["truth"] = {0: names[g["work"]]}
        if g["kind"] == EASY:
            g["truth"][1], g["rule"] = names[g["work"]], [(0, 1)]
            continue
        g["entries"] = [([g["first"]], 1)]
        rivals_of = {names[w]: w for w in sorted(others[g["title"]], reverse=True) if names[w] != names[g["work"]]}
        taken = set(places[g["first"]])
        for work in [g["work"], *sorted(rivals_of.values())][:11]:
            rows = [row for row in others[g["title"]][work] if row[0] != g["recording"] or row[0] is None]
            far = [m for _, ids, _ in rows for m in ids if not places[m] & taken]
            if far:
                taken.update(*(places[m] for m in far))
                g["truth"][len(g["entries"])] = names[work]
                g["entries"].append((far[:SHOWN_ENTRIES], sum(n for *_, n in rows) - sum(len(ids) for _, ids, _ in rows) + len(far)))
            elif work == g["work"]:
                break           # without an entry of the right work there is nothing to find
        g["rule"] = [(0, 1)] if (g["first"], g["work"]) in own else []
        g["title"] = normalize(g["title"])
    yield from _raws(export, paths, [g for g in groups if len(g["entries"]) > 1])


def numbers(export: Export, paths: Paths) -> dict[str, int]:
    _prepare(export)
    _prepare_known(export)
    one = lambda sql: export.db.execute(sql).fetchone()[0]      # noqa: E731
    return {"open_groups": one(f"select count(*) from ({SAME_TITLE.format(SIZE)}) where not {BY_RULE}"),
            "by_rule": one(f"select count(*) from ({SAME_TITLE.format(SIZE)}) where {BY_RULE}"),
            "too_large": one(f"select count(*) from ({SAME_TITLE.format('> 12')})"),
            "known_pairs": one("select count(*) from anonymous"),
            "in_one_group": one("select count(*) from anonymous a where exists (select 1 from named n where n.t = a.t and n.work_id = a.work_id)")}
