"""The review rows of one sampled recording: its source entries, the titles and every own credit,
each with where it stands in the raw record, what EERC shows, and candidates when unlinked."""

import difflib
import re
from dataclasses import dataclass

from catalogue.name_linking import compatible, name_key
from catalogue.quality_sample.raw import RawLine, Segment, mark_lines, raw_lines
from catalogue.web.names import display_name, name_source_sql
from catalogue.web.queries.common import resolve_id
from catalogue.web.queries.recordings import load_statements
from catalogue.web.roles import category_label, term_label
from catalogue.works.text import normalize

MAX_CANDIDATES = 5

# Why a work is linked, in plain words, per mention_work.method.
WHY = {
    "local": "No authority work found; EERC made this work from the title and composer.",
    "composer_exact": "Same title as an authority work of this composer.",
    "composer_fuzzy": "Similar title to an authority work of this composer.",
    "composer_variant": "Same title as an authority work of a composer with a slightly different name spelling.",
    "composer_person": "Same title as a work of a person credited on this record.",
    "title_only": "No composer on the record; the title names exactly one authority work.",
    "parent_part": "The title names a part of a larger work (e.g. an aria of an opera).",
    "parent_only": "Only the larger work matches (e.g. the opera, not the aria).",
    "recording": "Taken from another record of the same recording with the same title.",
    "recording_weak": "Taken from another record of the same recording, itself matched without the composer.",
    "disc_side": "Taken from a copy of the same disc: same side, same title.",
    "disc_side_weak": "Taken from a copy of the same disc, itself matched without the composer.",
}


@dataclass(frozen=True)
class Record:
    source_code: str
    source_name: str
    external_id: str
    url: str | None
    lines: list[list[Segment]]
    labels: list[str]          # the line labels, parallel to lines


@dataclass(frozen=True)
class Candidate:
    id: int
    name: str
    detail: str
    credits: int               # persons: credits; works: recordings


@dataclass(frozen=True)
class Row:
    key: str
    kind: str                  # entry | work | person
    label: str                 # E1, W1, P1 ...
    where: str                 # "DNB 1132217148 · 245 $c"
    text: str                  # as the source has it
    linked_id: int | None
    linked_name: str | None
    linked_detail: str
    shown_as: str              # persons: role and name as the page shows them
    why: str                   # works: why linked
    candidates: tuple[Candidate, ...]


@dataclass(frozen=True)
class RecordingReview:
    recording_id: int
    title: str
    matrix: str
    label: str
    records: list[Record]
    rows: list[Row]


def review(conn, recording_id: int) -> RecordingReview | None:
    """The review of a recording, following merges; None if the recording is gone."""
    current = resolve_id(conn, "recording_redirect", recording_id)
    if current is None or not conn.execute("select 1 from recording where id = %s", (current,)).fetchone():
        return None
    statements = load_statements(conn, "m.recording_id = %s", (current,))
    payloads = {r["id"]: r for r in conn.execute(
        "select m.id, r.payload from mention m join source_record r on r.id = m.source_record_id"
        " where m.id = any(%s)", ([s.mention_id for s in statements],))}

    # Rows without labels and marks first: (kind, key, text, prefer, statement, fields).
    pending = []
    for s in statements:
        pending.append(("entry", f"entry|{s.source_code}|{s.external_id}|{s.matrix_raw}", s.matrix_raw, None, s,
                        _entry_fields(s)))
    for s in statements:
        pending += _work_rows(conn, s)
    present = {c.person_id: c.person_name for s in statements for c in s.credits
               if c.person_id is not None and c.derived_from is None}
    for s in statements:
        for c in s.credits:
            if c.derived_from is not None:
                continue
            key = f"person|{s.source_code}|{s.external_id}|{c.source_text or ''}|{c.name}|{c.person_id or '-'}"
            pending.append(("person", key, c.name, c.source_text, s, _person_fields(conn, c, present)))

    # A key names one row: a repeat (one name credited twice in one role, two entries of one
    # matrix on one record) gets its occurrence appended, in source order.
    seen = {}
    for i, (kind, key, *rest) in enumerate(pending):
        seen[key] = seen.get(key, 0) + 1
        if seen[key] > 1:
            pending[i] = (kind, f"{key}#{seen[key]}", *rest)

    counters = {"entry": 0, "work": 0, "person": 0}
    labelled = []
    for kind, key, text, prefer, s, fields in pending:
        counters[kind] += 1
        labelled.append((f"{kind[0].upper()}{counters[kind]}", kind, key, text, prefer, s, fields))

    records, rows = [], []
    for record_key, group in _by_record(statements, labelled):
        s = group["statement"]
        lines = raw_lines(payloads[s.mention_id]["payload"])
        segments, found = mark_lines(lines, [(lab, _needle(kind, text), prefer)
                                             for lab, kind, _, text, prefer, _, _ in group["rows"]])
        records.append(Record(s.source_code, s.source_name, s.external_id, s.catalog_url, segments,
                              [line.label for line in lines]))
        for lab, kind, key, text, prefer, _, fields in group["rows"]:
            where = f"{s.source_name} {s.external_id} · " + (
                _field_of(lines, segments, lab) if lab in found else (prefer or "not found in the record"))
            rows.append((lab, Row(key=key, kind=kind, label=lab, where=where, text=text or "", **fields)))
    order = {lab: i for i, (lab, *_rest) in enumerate(labelled)}
    rows.sort(key=lambda r: order[r[0]])

    anchor = statements[0] if statements else None
    return RecordingReview(
        recording_id=current, title=(anchor.title or anchor.record_title or "") if anchor else "",
        matrix=anchor.matrix_raw if anchor else "", label=(anchor.label or "") if anchor else "",
        records=records, rows=[r for _, r in rows])


def _by_record(statements, labelled):
    """Labelled rows grouped by source record, in statement order."""
    groups = {}
    for s in statements:
        groups.setdefault((s.source_code, s.external_id), {"statement": s, "rows": []})
    for item in labelled:
        s = item[5]
        groups[(s.source_code, s.external_id)]["rows"].append(item)
    return list(groups.items())


def _needle(kind: str, text: str | None) -> str | None:
    """What to mark: a title by its main title ("A : B" is MARC $a : $b)."""
    return text.split(" : ")[0] if kind == "work" and text else text


def _field_of(lines: list[RawLine], segments: list[list[Segment]], label: str) -> str:
    """Line label of the mark, with the MARC subfield code before it ("245 $c")."""
    for line, segs in zip(lines, segments):
        pos = 0
        for seg in segs:
            if seg.mark == label:
                codes = re.findall(r"\$(\w) ", line.text[:pos])
                return f"{line.label} ${codes[-1]}" if codes else line.label
            pos += len(seg.text)
    return ""


def _blank() -> dict:
    return {"linked_id": None, "linked_name": None, "linked_detail": "", "shown_as": "", "why": "", "candidates": ()}


def _entry_fields(s) -> dict:
    take = f", take {s.take}" if s.take is not None else ""
    return {**_blank(), "linked_name": " ".join(x for x in (s.label, s.catalog_no) if x) or None,
            "linked_detail": f"matrix {s.matrix_raw or '–'}{take}" + (f" · {s.date_text}" if s.date_text else "")}


def _work_rows(conn, s) -> list[tuple]:
    links = conn.execute(
        "select w.id, w.title, w.origin, w.gnd, mw.method, coalesce(p.name, w.composer_text) composer"
        " from mention_work mw join work w on w.id = mw.work_id left join person p on p.id = w.composer_person_id"
        " where mw.mention_id = %s and mw.status <> 'rejected' order by w.title, w.id", (s.mention_id,)).fetchall()
    base = f"work|{s.source_code}|{s.external_id}|{s.title or ''}"
    if links:
        return [("work", f"{base}|{w['id']}", s.title, None, s, {
            **_blank(), "linked_id": w["id"], "linked_name": w["title"], "linked_detail": _work_detail(w),
            "why": WHY.get(w["method"]) or (WHY["local"] if w["origin"] == "local" else "")}) for w in links]
    if not s.title:
        return []
    return [("work", f"{base}|-", s.title, None, s, {**_blank(), "candidates": _work_candidates(conn, s.title)})]


def _work_detail(w) -> str:
    return " · ".join(x for x in (w["composer"], f"GND {w['gnd']}" if w["gnd"] else None) if x)


def _work_candidates(conn, title: str) -> tuple[Candidate, ...]:
    wanted = normalize(title.split(" : ")[0])
    if not wanted:
        return ()
    rows = conn.execute(
        "select w.id, w.title, w.gnd, coalesce(p.name, w.composer_text) composer,"
        " (select count(distinct m.recording_id) from mention_work mw join mention m on m.id = mw.mention_id"
        "  where mw.work_id = w.id and mw.status <> 'rejected') n"
        " from work w left join person p on p.id = w.composer_person_id"
        " where w.id in (select work_id from work_title where normalized = %s)"
        " order by n desc, w.id limit %s", (wanted, MAX_CANDIDATES)).fetchall()
    return tuple(Candidate(r["id"], r["title"], _work_detail(r), r["n"]) for r in rows)


def _role(c) -> str:
    return str(term_label(c.role_term) if c.role_term else category_label(c.category))


def _person_fields(conn, c, present: dict[int, str]) -> dict:
    if c.person_id is not None:
        p = _persons(conn, "p.id = %s", (c.person_id,))[0]
        name = display_name(c.person_name, c.person_name_source)
        detail = " · ".join(x for x in (p.detail, f"{p.credits} credits") if x)
        return {**_blank(), "linked_id": c.person_id, "linked_name": p.name, "linked_detail": detail,
                "shown_as": f"{_role(c)}: {name}"}
    return {**_blank(), "shown_as": f"{_role(c)}: {c.name}",
            "candidates": _person_candidates(conn, c.name, present)}


def _persons(conn, where: str, params: tuple, limit: int = 50) -> list[Candidate]:
    rows = conn.execute(
        f"select p.id, p.name, {name_source_sql('p')} name_source, p.birth_text, p.death_text, p.gnd, p.discogs,"
        " (select count(*) from mention_person mp where mp.person_id = p.id) n"
        f" from person p where p.kind <> 'placeholder' and ({where}) order by n desc, p.id limit {limit}",
        params).fetchall()
    out = []
    for r in rows:
        dates = f"{r['birth_text'] or ''}–{r['death_text'] or ''}" if r["birth_text"] or r["death_text"] else None
        detail = " · ".join(x for x in (dates, f"GND {r['gnd']}" if r["gnd"] else None,
                                        f"Discogs {r['discogs']}" if r["discogs"] else None) if x)
        out.append(Candidate(r["id"], display_name(r["name"], r["name_source"]), detail, r["n"]))
    return out


def _person_candidates(conn, credited: str, present: dict[int, str]) -> tuple[Candidate, ...]:
    key = name_key(credited)
    if not key.surname:
        return ()
    like = "%" + key.surname.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    same_name = [c for c in _persons(conn, "catalogue_unaccent(p.name) ilike catalogue_unaccent(%s)", (like,), 200)
                 if compatible(name_key(c.name), key)]
    near = [pid for pid, name in present.items()
            if difflib.SequenceMatcher(None, name_key(name or "").surname, key.surname).ratio() >= 0.8]
    nearby = _persons(conn, "p.id = any(%s)", (near,)) if near else []
    chosen = {c.id: c for c in same_name + nearby}
    return tuple(sorted(chosen.values(), key=lambda c: (-c.credits, c.id))[:MAX_CANDIDATES])
