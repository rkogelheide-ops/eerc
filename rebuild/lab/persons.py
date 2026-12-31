"""lab-persons: the build's person rules on an export (#366).

    python -m rebuild lab-persons EXPORT --out DIR [--old DIR] [--verdicts FILE] [--sample-group GROUP] [--discs RUN] [--seed N]

Every credit without a source ID that is open or linked by name is set back to open and decided
again by the rules of rebuild.lab.rules, in build order. A run is a folder with decisions.parquet
(one row per credit in scope) and run.json, which is written last.

--discs names a run of lab-discs on the same export: the rule disc_side (B5c) reads the copies on its
discs. Without it that rule finds nothing.

The export shows the end of a build, the rules run in the middle of it. The works moved by B5d are
put back; the GND IDs and merges that "GND by name" adds after the name links are not.
"""

import gc
import hashlib
import inspect
import json
import logging
import pickle
import sys
import time
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path

from catalogue import clean, dominant_name_links, ensemble_names, name_linking, roles, title_person_links
from catalogue.dominant_name_links import Evidence
from catalogue.name_linking import IndexRows, build_person_index
from catalogue.progress import Progress
from catalogue.roles import AUTHORING
from catalogue.title_person_links import TitleEvidence, wanted_pairs
from catalogue.work_composer_links import ALLOWED_METHODS, WorkLink
from catalogue.works import clustering, matching, text, titles
from catalogue.works.recording_works import MOVED_METHODS
from rebuild.cli import command
from rebuild.lab.export import code_commit
from rebuild.lab.files import MANIFEST, Export, LabFilesError, open_export, quoted
from rebuild.lab.rules import RULES, Chain, Credit, Knowledge, Side

log = logging.getLogger(__name__)

# Every module the index is built from. A new one that feeds it belongs here, too.
INDEX_MODULES = (name_linking, dominant_name_links, ensemble_names, roles, title_person_links, titles, text, clean,
                 clustering, matching)
DECISIONS, RUN = "decisions.parquet", "run.json"

# The credits the rules decide. The category is the one before linking: a link by name turns an
# `author` credit into composer or lyricist (as catalogue.name_linking._AUTHORED).
_SCOPE = """create table if not exists lab_scope as
select c.mention_id, c.position, c.name, c.source_text, c.person_id, c.method, c.category linked_category,
  case when c.method is not null and c.no_role and c.category in ('composer', 'lyricist') then 'author'
       else c.category end category,
  r.source, r.holding, r.external_id, m.recording_id, m.own_ok, m.title
from credit c join mention m using (mention_id) join record r using (record_id)
where c.no_hint and c.method is distinct from 'authority'"""

_PRESENT = """select m.recording_id, c.person_id, list(distinct coalesce(c.category, 'other')) categories
from credit c join mention m using (mention_id)
where c.method = 'authority' and m.own_ok and m.recording_id in (select recording_id from lab_scope where own_ok)
group by all"""

# The work links before any move, as a relation: catalogue.works.recording_works.ORIGINAL_LINKS on the files.
_MOVED = str(MOVED_METHODS)
ORIGINAL_LINKS = f"""(select mw.* from mention_work mw left join (
    select x.mention_id, min(x.work_id) work_id from mention_work x join mention_work v
      on v.mention_id = x.mention_id and v.segment is not distinct from x.segment and v.method in {_MOVED}
    where x.status = 'rejected' and x.method not in {_MOVED} group by 1) undone
  on undone.mention_id = mw.mention_id and undone.work_id = mw.work_id
  where mw.method not in {_MOVED} and (mw.status <> 'rejected' or undone.work_id is not null))"""

# What B3b and B3c saw of them.
_WORKS = f"""with redirect as (    -- only B5d redirects local works
  select rd.old_id, rd.new_id from work_redirect rd join work w on w.work_id = rd.old_id where w.origin <> 'local')
select mw.mention_id, mw.method, w.composer_id from {ORIGINAL_LINKS} mw
  left join redirect rd on rd.old_id = mw.work_id
  join work w on w.work_id = coalesce(rd.new_id, mw.work_id)
where w.composer_id is not null and mw.method in ({', '.join(f"'{m}'" for m in ALLOWED_METHODS)})
  and mw.mention_id in (select mention_id from lab_scope)"""

# Which entries share a side of a joined disc: empty unless rebuild.lab.sides.load_sides has filled it.
LAB_SIDE = "create table if not exists lab_side (mention_id bigint, side_id bigint, how varchar)"

# The authority credits on the sides with a credit in scope, as catalogue.disc_side_links._copies.
_COPIES = """select distinct o.side_id, m.record_id, c.person_id, coalesce(c.category, 'other') category
from lab_side o join mention m using (mention_id) join credit c using (mention_id) join person p using (person_id)
where c.method = 'authority' and p.kind is distinct from 'placeholder'
  and o.side_id in (select side_id from lab_side join lab_scope using (mention_id))"""


# ------------------------------------------------------------------ what the rules know

def knowledge_key(manifest: bytes, sources: list[str]) -> str:
    """Names a cached index: the export, the Python version and the code the index is built from."""
    digest = hashlib.sha256(repr((manifest, sys.version, sources)).encode())
    return digest.hexdigest()[:16]


def _build_knowledge(export: Export) -> Knowledge:
    has_id = "gnd is not null or wikidata is not null has_id"
    index = build_person_index(IndexRows(
        export.rows(f"select person_id id, name, kind, {has_id} from person order by 1"),
        export.rows("select person_id, name name_as_credited, count(*) n from credit where method = 'authority'"
                    " group by all"),
        export.rows("select person_id, category role_category, count(*) n from credit where method = 'authority'"
                    " and category is not null group by all")))
    evidence = Evidence(
        export.rows(f"select person_id id, name, birth birth_text, {has_id}, kind from person"),
        export.rows("select name name_as_credited, category role_category, person_id, count(*) n from credit"
                    " where method = 'authority' group by all"))
    roles_sql = ", ".join(f"'{role}'" for role in sorted(AUTHORING))
    export.db.execute(_SCOPE)
    wanted = wanted_pairs((r["name"], r["title"], r["source"]) for r in export.rows(
        f"select distinct name, title, source from lab_scope where holding and category in ({roles_sql})"))
    title_evidence = TitleEvidence(
        export.rows(f"select person_id id, name, birth birth_text, {has_id}, kind from person"),
        export.rows("select r.source, m.title, c.name name_as_credited, c.person_id, count(distinct c.mention_id) n"
                    " from credit c join mention m using (mention_id) join record r using (record_id)"
                    f" where c.method = 'authority' and c.category in ({roles_sql}) and m.title is not null"
                    " group by all"),
        wanted)
    return Knowledge(index, evidence, title_evidence)


def index_sources() -> list[str]:
    """The code a cached index depends on: the rule modules, what feeds them here, and the stored class."""
    return [inspect.getsource(code) for code in (*INDEX_MODULES, _build_knowledge, Knowledge)] + [_SCOPE]


def load_knowledge(export: Export) -> Knowledge:
    """The person index and the evidence, from the export's cache where the code is still the same."""
    folder = export.folder / "cache"
    folder.mkdir(exist_ok=True)
    key = knowledge_key((export.folder / MANIFEST).read_bytes(), index_sources())
    path = folder / f"index-{key}.pkl"
    if path.exists():
        with open(path, "rb") as f:
            return pickle.load(f)
    log.info("building the person index (once per export and rule code, about 1.5 min for a full build)")
    knowledge = _build_knowledge(export)
    for old in folder.glob("index-*.pkl"):
        old.unlink()
    part = path.with_suffix(".part")
    with open(part, "wb") as f:
        pickle.dump(knowledge, f, pickle.HIGHEST_PROTOCOL)
    part.replace(path)
    return knowledge


# ------------------------------------------------------------------ decisions

def credits(export: Export) -> Iterator[tuple[Credit, Side]]:
    """The credits in scope, each with what is known about its side."""
    export.db.execute(_SCOPE)
    present: dict[int, dict[int, set[str]]] = defaultdict(dict)
    for r in export.rows(_PRESENT):
        present[r["recording_id"]][r["person_id"]] = set(r["categories"])
    works: dict[int, list[WorkLink]] = defaultdict(list)
    for r in export.rows(_WORKS):
        works[r["mention_id"]].append(WorkLink(r["composer_id"], r["method"]))
    export.db.execute(LAB_SIDE)
    on_side: dict[int, list[dict]] = defaultdict(list)
    for r in export.rows(_COPIES):
        on_side[r["side_id"]].append(r)
    place = {r["mention_id"]: (r["side_id"], r["record_id"]) for r in export.rows(
        "select o.mention_id, o.side_id, m.record_id from lab_side o join mention m using (mention_id)"
        " where o.mention_id in (select mention_id from lab_scope)")}

    def copies(mention_id: int) -> dict[int, set[str]]:
        side_id, record_id = place.get(mention_id, (None, None))
        found: dict[int, set[str]] = defaultdict(set)
        for r in on_side.get(side_id, ()):
            if r["record_id"] != record_id:
                found[r["person_id"]].add(r["category"])
        return found
    for r in export.rows(f"select {', '.join(Credit._fields)} from lab_scope"):
        credit = Credit(*r.values())
        yield credit, Side(present.get(credit.recording_id, {}) if credit.own_ok else {},
                           works.get(credit.mention_id, []), copies(credit.mention_id))


def peak_memory_mb() -> int:
    """The process's largest memory use so far."""
    if sys.platform != "win32":
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD),
                    *((n, ctypes.c_size_t) for n in ("peak", "now", "a", "b", "c", "d", "pagefile", "peak_pagefile"))]
    counters = Counters(cb=ctypes.sizeof(Counters))
    kernel = ctypes.windll.kernel32
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    ctypes.windll.psapi.GetProcessMemoryInfo(wintypes.HANDLE(kernel.GetCurrentProcess()), ctypes.byref(counters),
                                             counters.cb)
    return counters.peak >> 20


def export_id(export: Export) -> str:
    return hashlib.sha256((export.folder / MANIFEST).read_bytes()).hexdigest()


def write_decisions(export: Export, chain: Chain, out: Path) -> int:
    """Decide every credit in scope and write decisions.parquet; returns the number of credits."""
    export.db.execute(_SCOPE)
    total = next(export.rows("select count(*) n from lab_scope"))["n"]
    progress = Progress("lab-persons: credits decided", total, logger=log)
    tsv, done = out / "decisions.tsv", 0
    with open(tsv, "w", encoding="ascii", newline="\n") as f:
        for credit, side in credits(export):
            found = chain.decide(credit, side)
            values = (credit.mention_id, credit.position, *(found or (None, None, None)))
            f.write("\t".join("\\N" if v is None else str(v) for v in values) + "\n")
            done += 1
            if done % 10_000 == 0:
                progress.advance(10_000)
    export.db.execute(
        f"copy (select * from read_csv({quoted(tsv)}, delim = '\t', header = false, quote = '', escape = '',"
        " nullstr = '\\N', auto_detect = false, columns = {'mention_id': 'BIGINT', 'position': 'INTEGER',"
        " 'person_id': 'BIGINT', 'method': 'VARCHAR', 'category': 'VARCHAR'}))"
        f" to {quoted(out / DECISIONS)} (format parquet, compression zstd)")
    tsv.unlink()
    return done


def run_persons(export: Export, out: Path, chain: Chain | None = None) -> Path:
    """Decide all credits in scope into the folder out; a run already there is replaced."""
    started = time.monotonic()
    out.mkdir(parents=True, exist_ok=True)
    (out / RUN).unlink(missing_ok=True)      # out is no finished run until run.json is back
    chain = chain or Chain(load_knowledge(export))
    done = write_decisions(export, chain, out)
    (out / RUN).write_text(json.dumps({
        "export": export_id(export), "build": export.manifest["build"], "commit": code_commit(), "credits": done,
        "rules": [rule.name for rule in RULES], "seconds": round(time.monotonic() - started, 1),
        "peak_mb": peak_memory_mb()}, indent=1), encoding="utf-8")
    return out


# ------------------------------------------------------------------ command

def run_command(args) -> None:
    from rebuild.lab.report import open_run, write_report
    from rebuild.lab.sides import load_sides

    started = time.monotonic()
    gc.disable()      # millions of small objects that live to the end: collecting only costs time
    try:
        with open_export(args.export) as export:
            if args.old is not None:
                if args.old.resolve() == args.out.resolve():
                    raise LabFilesError("--old and --out are the same folder")
                open_run(args.old, export)      # before the run, not after two minutes
            if args.verdicts is not None and not args.verdicts.exists():
                raise LabFilesError(f"{args.verdicts} does not exist")
            if args.discs is not None:
                log.info("sides of the joined discs: %s", load_sides(export, args.discs))
            chain = Chain(load_knowledge(export))
            run_persons(export, args.out, chain)
            print(write_report(
                export, args.out, args.old, args.verdicts, args.sample_group, args.seed, chain,
                footer=lambda: f"{time.monotonic() - started:.0f} s, peak memory {peak_memory_mb()} MB.\n"))
    except LabFilesError as exc:
        raise SystemExit(f"lab-persons: {exc}") from exc
    finally:
        gc.enable()


def _arguments(parser) -> None:
    parser.add_argument("export", type=Path, help="a finished export (lab-export)")
    parser.add_argument("--out", type=Path, required=True, help="folder of this run; a run already there is replaced")
    parser.add_argument("--old", type=Path, help="run to compare with (default: the links of the build)")
    parser.add_argument("--discs", type=Path, help="run of lab-discs whose copies the rule disc_side reads")
    parser.add_argument("--verdicts", type=Path, help="verdict file of the #261 sample")
    parser.add_argument("--sample-group", action="append", default=[],
                        choices=("full", "initial", "surname", "not_linkable"),
                        help="draw the review sample only from these names (can be given several times)")
    parser.add_argument("--seed", type=int, default=366)


run_command.arguments = _arguments
command("lab-persons")(run_command)
