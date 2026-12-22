"""Dissertation table rows looked up in EERC (check questions A, D, F1-F6, G).

A row is found by its matrix (the recording key it would get) or by its catalogue number
(the record's issue keys; failing that, the same number under another label name of the
same matrix family). On a record found by catalogue number only the sides whose title
shares a word with the row count, so the other side of the disc does not.

For a found row we record whether it lands on the piece itself (the table's GND work or
one of its parts; for tables without one work, a linked work sharing a title word with
the row) and whether the performer is linked (the row's surname in a linked person's
name).
"""

import csv
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from catalogue.catalog import is_gramophone_catalog_shape, normalize_catalog
from catalogue.labels import Registry
from catalogue.recording_facts import person_links_sql, work_links_sql
from catalogue.matrix_keys import derive_key

# Roles that name who wrote the piece, not who plays it.
WRITER_ROLES = ("composer", "author", "lyricist", "arranger")


@dataclass(frozen=True)
class TableSpec:
    file: str | None            # CSV in the tables folder; None: rows are given in code
    default_label: str | None   # label when the table has no label column
    title_words: str = ""       # words of the piece in its languages, for sides found by catalogue no.
    work_gnd: str | None = None  # the piece itself; None: judged per row by title words


TABLES: dict[str, TableSpec] = {
    "2": TableSpec("table-02.csv", "Gramophone"),
    "4": TableSpec("table-04.csv", "Fonotipia"),
    "8": TableSpec("table-08.csv", None, "donna mobile trügerisch plume fickle rigoletto", "300166273"),
    "9": TableSpec("table-09.csv", None, "bel vedremo tages sehen calmée fine day", "300122284"),
    "10": TableSpec("table-10.csv", None, "ringelreih ringel", "300187750"),
    "11": TableSpec("table-11.csv", None, "nachtmusik serenade", "300108508"),
    "12": TableSpec("table-12.csv", "Pathé"),
    "13": TableSpec("table-13.csv", None, "ahnl zwanzig nightingale vent ded rossignol sire", "300176945"),
    "F": TableSpec(None, None),
}

# F1-F6 of #100: single records cited in the dissertation (F7 has no number, see checks).
# F1 is spelled "Meriggata" in the dissertation; the work is "Meriggiata".
F_ROWS = [
    {"Titel": "Meriggiata", "Interpret": "Titta Ruffo", "Jahr": "", "Mx": "9224e", "Kat": "2-52685", "Label": "HMV"},
    {"Titel": "Wie mein Ahnl zwanzig Jahr", "Interpret": "Richard Tauber", "Jahr": "", "Mx": "Be 6886",
     "Kat": "O-4919", "Label": "Odeon"},
    {"Titel": "Wie mein Ahnl zwanzig Jahr", "Interpret": "Franz Völker", "Jahr": "", "Mx": "1157 bm",
     "Kat": "19908", "Label": "Grammophon"},
    {"Titel": "Tango Angèle", "Interpret": "Saxophon-Orchester Dobbri", "Jahr": "", "Mx": "34538-2",
     "Kat": "B 6311", "Label": "Beka"},
    {"Titel": "Wie mein Ahnl zwanzig Jahr", "Interpret": "Karl Reich", "Jahr": "1935", "Mx": "",
     "Kat": "EG 3378", "Label": "Electrola"},
    {"Titel": "Symphonie Nr. 6", "Interpret": "Kurt Atterberg", "Jahr": "", "Mx": "1424bm",
     "Kat": "95193", "Label": "Grammophon"},
]


# The piece itself of an F row where it has a GND work (row number -> GND); the others are
# judged by title words like tables 2, 4 and 12.
F_WORK_GND = {2: "300176945", 3: "300176945", 5: "300176945"}


@dataclass
class Row:
    table: str
    row: int            # 1-based position in the table body
    title: str
    performer: str
    year: str
    matrix: str
    catalog: str
    label: str


@dataclass
class RowResult:
    row: Row
    matrix_key: str = ""
    found_by: list[str] = field(default_factory=list)
    mentions: list[int] = field(default_factory=list)
    recordings: int = 0
    on_piece: bool = False
    performer_linked: bool = False
    works: list[str] = field(default_factory=list)       # "id:title", most linked first
    performers: list[str] = field(default_factory=list)  # linked persons not in a writer role
    sources: list[str] = field(default_factory=list)

    @property
    def found(self) -> bool:
        return bool(self.mentions)


def fold(text: str | None) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


def words(text: str | None) -> set[str]:
    return {w for w in re.findall(r"\w+", fold(text)) if len(w) >= 4}


def surname(performer: str) -> str:
    """Last word of the performer's name ("Hans Heinz Bollmann" -> "bollmann"; "Caruso, Enrico" -> "caruso")."""
    name = performer.split(",")[0].strip()
    return fold(name.split()[-1]) if name else ""


def _col(header: list[str], *names: str) -> int | None:
    for i, h in enumerate(header):
        if any(h.startswith(n) for n in names):
            return i
    return None


def read_table(table: str, tables_dir: Path | None) -> list[Row]:
    spec = TABLES[table]
    if spec.file is None:
        body, header = [[r[k] for k in F_ROWS[0]] for r in F_ROWS], list(F_ROWS[0])
    else:
        with open(Path(tables_dir) / spec.file, encoding="utf-8", newline="") as f:
            rows = list(csv.reader(f))
        header, body = rows[0], rows[1:]
    # Table 10 spells its performer header "Interpet/in".
    c = {k: _col(header, *names) for k, names in
         {"title": ("Titel",), "perf": ("Interpret", "Interpet"), "year": ("Jahr",), "mx": ("Mx",),
          "cat": ("Kat",), "label": ("Label",)}.items()}
    out = []
    for i, r in enumerate(body, start=1):
        def get(k):
            j = c[k]
            return r[j].strip() if j is not None and j < len(r) else ""
        out.append(Row(table, i, get("title"), get("perf"), get("year"), get("mx"), get("cat"),
                       get("label") or spec.default_label or ""))
    return out


def piece_work_ids(conn, gnd: str) -> set[int]:
    """The work with this GND number and its direct parts."""
    ids = {r["id"] for r in conn.execute("select id from work where gnd = %s", (gnd,))}
    if ids:
        ids |= {r["from_work_id"] for r in conn.execute(
            "select from_work_id from work_relation where type = 'part_of' and to_work_id = any(%s)", (list(ids),))}
    return ids


def _letters_digits(text: str) -> str:
    return "".join(c for c in text.lower() if c.isalnum())


def matrix_for_lookup(row: Row) -> str | None:
    """The table row's matrix to look up, or None: empty, "?", or a repeat of the catalogue
    number (the dissertation repeats the number where it has no matrix: "Zonophone 416 / 416")."""
    if not row.matrix or row.matrix == "?":
        return None
    if row.catalog and _letters_digits(row.matrix) == _letters_digits(row.catalog):
        return None
    return row.matrix


def catalog_values(row: Row, family: str | None) -> list[str]:
    """The values to look up as catalogue numbers: the row's number, plus a Gramophone-family
    matrix of catalogue-number shape (the dissertation swaps them in Tab. 8 row 73:
    mx "2-52696", cat. "11258")."""
    values = [row.catalog] if row.catalog and row.catalog not in ("-", "?") else []
    if family == "gramophone" and is_gramophone_catalog_shape(row.matrix):
        values.append(row.matrix)
    return values


def look_up(conn, row: Row, registry: Registry, piece_ids: set[int] | None, derived: bool = True) -> RowResult:
    spec = TABLES[row.table]
    res = RowResult(row)
    match = registry.resolve(row.label)
    rec_ids: set[int] = set()
    mk = None
    matrix = matrix_for_lookup(row)
    if matrix:
        mk = derive_key(matrix, label=row.label, catalog_no=None, match=match)
        res.matrix_key = mk.key
        hit = conn.execute("select id from recording where matrix_key = %s", (mk.key,)).fetchone() if mk.linkable else None
        if hit:
            rec_ids.add(hit["id"])
            res.found_by.append("matrix")

    record_ids: set[int] = set()
    family = match.family or (mk.family if mk is not None and mk.family != "generic" else None)
    for value in catalog_values(row, family):
        keys = normalize_catalog(match, value)
        if not keys:
            continue
        found = {r["source_record_id"] for r in conn.execute(
            "select distinct source_record_id from record_issue where catalog_key = any(%s)",
            ([k.key for k in keys],))}
        how = "catalog"
        if not found and family:
            # the same number under another label name of the same matrix family
            found = {r["source_record_id"] for r in conn.execute(
                "select distinct source_record_id from record_issue where catalog_body = any(%s) and family = %s",
                ([k.body for k in keys], family))}
            how = "catalog~family"
        if found:
            record_ids |= found
            if how not in res.found_by:
                res.found_by.append(how)

    mentions: set[int] = set()
    if rec_ids:
        mentions |= {r["id"] for r in conn.execute("select id from mention where recording_id = any(%s)", (list(rec_ids),))}
    if record_ids:
        wanted = words(row.title) | set(spec.title_words.split())
        for r in conn.execute("select id, title from mention where source_record_id = any(%s)", (list(record_ids),)):
            if not wanted or words(r["title"]) & wanted:
                mentions.add(r["id"])
    if not mentions:
        return res
    res.mentions = sorted(mentions)
    ids = res.mentions

    recs, sources = set(), set()
    for r in conn.execute("select m.recording_id, s.code from mention m join source_record sr on sr.id = m.source_record_id"
                          " join source s on s.id = sr.source_id where m.id = any(%s)", (ids,)):
        if r["recording_id"]:
            recs.add(r["recording_id"])
        sources.add(r["code"])
    res.recordings, res.sources = len(recs), sorted(sources)

    works = Counter()
    work_titles: dict[int, set[str]] = {}
    for r in conn.execute(f"select w.id, w.title, wt.title alt from {work_links_sql(derived)} mw join work w on w.id = mw.work_id"
                          " left join work_title wt on wt.work_id = w.id"
                          " where mw.mention_id = any(%s) and mw.status <> 'rejected'", (ids,)):
        works[(r["id"], r["title"])] += 1
        work_titles.setdefault(r["id"], {r["title"]}).add(r["alt"] or r["title"])
    res.works = [f"{wid}:{title}" for (wid, title), _ in works.most_common()]
    if piece_ids is not None:
        res.on_piece = any(wid in piece_ids for wid, _ in works)
    else:
        row_words = words(row.title)
        res.on_piece = any(row_words & words(t) for titles in work_titles.values() for t in titles)

    persons = conn.execute(f"select distinct p.name, mp.role_category from {person_links_sql(derived)} mp"
                           " join person p on p.id = mp.person_id"
                           " where mp.mention_id = any(%s)", (ids,)).fetchall()
    name = surname(row.performer)
    res.performer_linked = bool(name) and any(name in fold(p["name"]) for p in persons)
    res.performers = sorted({p["name"] for p in persons if p["role_category"] not in WRITER_ROLES})
    return res


def look_up_table(conn, table: str, tables_dir: Path | None, registry: Registry,
                  derived: bool = True) -> list[RowResult]:
    spec = TABLES[table]
    piece_ids = piece_work_ids(conn, spec.work_gnd) if spec.work_gnd else None
    rows = read_table(table, tables_dir)
    if table == "F":
        return [look_up(conn, row, registry, piece_work_ids(conn, F_WORK_GND[row.row]) if row.row in F_WORK_GND else None,
                        derived) for row in rows]
    return [look_up(conn, row, registry, piece_ids, derived) for row in rows]
