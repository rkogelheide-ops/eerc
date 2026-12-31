"""The report of lab-persons (#366): old links against new ones, controls, effect on the #261 sample.

The two controls take links whose person is known and hide what gave it away:
- by the side: links found through the recording or the work, decided without the side;
- full name hidden: DNB credits with a full name that only one person fits, decided from the surname.
They are usually easier cases than the open credits, so each is compared with the new links.
"""

import csv
import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

from catalogue.name_linking import _kind, _plain, linkable, name_key
from rebuild.lab.files import Export, LabFilesError, quoted
from rebuild.lab.persons import _SCOPE, DECISIONS, RUN, export_id, load_knowledge
from rebuild.lab.rules import NO_SIDE, Chain, Credit

KINDS = ("full", "initial", "surname", "not_linkable")
OUTCOMES = {"gained": "gained", "lost": "lost", "other_person": "other person",
            "other_rule": "same person, other rule", "equal": "unchanged", "open": "open in both"}
REVIEW_ROWS = 100
REVIEW_COLUMNS = ("source", "external_id", "mention_id", "position", "title", "source_text", "name", "name_kind",
                  "category", "rule", "person_id", "person_name", "birth", "gnd", "wikidata", "old_person_id")
EXAMPLES = 20

Link = tuple[int | None, str | None]     # person, method


class SampleEffect(NamedTuple):
    """Keys of the #261 verdicts whose link the rule changes."""
    now_right: list[str]
    lost_right: list[str]
    to_check: list[str]
    judged: int
    in_scope: int
    missed_before: int      # `should` with a known person that the old links do not have
    missed_after: int


@lru_cache(maxsize=500_000)
def name_kind(name: str) -> str:
    """How much of a name the credit gives: one of KINDS."""
    if not linkable(name):
        return "not_linkable"
    given = name_key(name).given
    return "surname" if not given else "full" if _kind(given[0]) == "full" else "initial"


def compare(old: Link, new: Link) -> str:
    """One of OUTCOMES."""
    if old[0] is None or new[0] is None:
        return "open" if old[0] == new[0] else "gained" if old[0] is None else "lost"
    if old[0] != new[0]:
        return "other_person"
    return "equal" if old[1] == new[1] else "other_rule"


def hide_given_name(name: str) -> str:
    """The surname as written: "Gilbert, Jean" and "Jean Gilbert" -> "Gilbert"."""
    text = _plain(name)      # without brackets and "jr."
    return text.split(",")[0].strip() if "," in text else text.split()[-1]


def open_run(run: Path, export: Export, command: str = "lab-persons") -> dict:
    """The run.json of a finished run of the command on this export."""
    path = Path(run) / RUN
    if not path.exists():
        raise LabFilesError(f"{run} has no {RUN}: not a finished run")
    data = json.loads(path.read_text(encoding="utf-8"))
    if (made_by := data.get("command", "lab-persons")) != command:      # person runs do not name it
        raise LabFilesError(f"{run} is a run of {made_by}, not of {command}")
    if data["export"] != export_id(export):
        raise LabFilesError(f"{run} is a run on another export (build {data['build']}): not comparable")
    return data


# ------------------------------------------------------------------ the #261 sample

CreditKey = tuple[str, str, str, str]    # source, external ID, source text, name


def _credit_key(key: str) -> tuple[CreditKey, int | None]:
    """(credit, linked person) of a key of catalogue.quality_sample.rows. The source text may hold "|"."""
    _, source, external_id, rest = key.split("|", 3)
    text, name, person = rest.rsplit("|", 2)
    person = person.split("#")[0]
    return (source, external_id, text, name), int(person) if person.isdigit() else None


def _person_verdicts(verdicts: dict) -> Iterable[tuple[str, dict]]:
    for recording in verdicts["recordings"].values():
        for key, item in recording.get("items", {}).items():
            if key.startswith("person|"):
                yield key, item


def sample_effect(verdicts: dict, old: dict[CreditKey, set[int]], new: dict[CreditKey, set[int]]) -> SampleEffect:
    """What the new links do to the judged credits. A new link that no verdict covers is to be checked.

    old, new: the persons of every judged credit in scope, an empty set where it is open. A `should`
    whose person the old links already have is a right link like any other: losing it is a loss."""
    now_right, lost_right, to_check = [], [], []
    judged = in_scope = missed_before = missed_after = 0
    for key, item in _person_verdicts(verdicts):
        credit, person = _credit_key(key)
        judged += 1
        if credit not in old and credit not in new:
            continue
        in_scope += 1
        before, after, verdict = old.get(credit, set()), new.get(credit, set()), item.get("verdict")
        if verdict == "should":
            target = str(item.get("target") or "")
            person = int(target) if target.isdigit() else None
            if person is not None:
                missed_before += person not in before
                missed_after += person not in after
        if verdict in ("right", "should") and person in before and person not in after:
            lost_right.append(key)
        elif verdict == "should" and person in after:
            if person not in before:
                now_right.append(key)
        elif (verdict in ("should", "missing") or verdict == "right" and person is None) and after - before:
            to_check.append(key)
    return SampleEffect(now_right, lost_right, to_check, judged, in_scope, missed_before, missed_after)


# ------------------------------------------------------------------ Markdown

def _table(head: Sequence[str], rows: list[Sequence]) -> str:
    if not rows:
        return "no cases\n"
    lines = [head, ["---" if i < 3 else "---:" for i in range(len(head))], *rows]
    return "\n".join("| " + " | ".join(str(c) for c in line) + " |" for line in lines) + "\n"


def _share(n: int, total: int) -> str:
    return f"{100 * n / total:.1f} %" if total else "-"


class _Control:
    """Cases with a known person, decided without what gave the person away."""

    def __init__(self, title: str, text: str):
        self.title, self.text = title, text
        self.cases: Counter = Counter()      # name kind
        self.decided: Counter = Counter()    # rule, name kind
        self.right: Counter = Counter()      # rule, name kind
        self.mix: Counter = Counter()        # role, name kind

    def add(self, credit: Credit, person_id: int, found, rule_of: dict[str, str]) -> None:
        kind = name_kind(credit.name)
        self.cases[kind] += 1
        self.mix[credit.category or "-", kind] += 1
        if found is not None:
            for rule in ("all", rule_of[found.method]):
                self.decided[rule, kind] += 1
                self.right[rule, kind] += found.person_id == person_id

    def markdown(self, rules: Sequence[str], gained: Counter) -> str:
        rows = [(rule, kind, self.cases[kind], n, self.right[rule, kind], _share(self.right[rule, kind], n))
                for rule in ("all", *rules) for kind in KINDS
                if (n := self.decided[rule, kind]) or rule == "all" and self.cases[kind]]
        text = f"### {self.title}\n\n{self.text}\n\n"
        text += _table(("rule", "name", "cases", "decided", "same person", "agreement"), rows)
        return text + "\nHow like the new links the cases are:\n\n" + self._likeness(gained)

    def _likeness(self, gained: Counter) -> str:
        cases, links = self.mix.total(), gained.total()
        if not cases or not links:
            return "no cases\n"
        rows = []
        for (role, kind), n in gained.most_common():
            mine = self.mix[role, kind]
            little = n >= 0.1 * links and mine < 0.01 * cases
            rows.append((role, kind, _share(n, links), _share(mine, cases),
                         "**the control says little about these**" if little else ""))
        return _table(("role", "name", "new links", "control", ""), rows)


# ------------------------------------------------------------------ report

def _code(run: dict) -> str:
    commit, _, changes = run["commit"].partition("+")
    return commit[:9] + (" with uncommitted changes" if changes else "")


def _joined(run: Path, old: Path | None) -> str:
    """Every credit in scope with its old and its new link."""
    before = "s.person_id old_person, s.method old_method" if old is None else \
        "o.person_id old_person, o.method old_method"
    join = "" if old is None else \
        f" left join read_parquet({quoted(old / DECISIONS)}) o using (mention_id, position)"
    return ("select s.mention_id, s.position, s.name, s.source_text, s.category, s.source, s.external_id, s.title,"
            f" d.person_id new_person, d.method new_method, {before} from lab_scope s"
            f" join read_parquet({quoted(run / DECISIONS)}) d using (mention_id, position){join}")


def _controls(export: Export, chain: Chain) -> list[_Control]:
    rule_of = {method: rule.name for rule in chain.rules for method in rule.methods}
    side = _Control("By the side", "Links of the build found through the recording or the work, decided without either.")
    hidden = _Control("Full name hidden", "DNB credits of the build with a full name that one person fits"
                                          " (`unique_name`), decided from the surname alone.")
    for r in export.rows(f"select {', '.join(Credit._fields)}, person_id, method from lab_scope"
                         " where method in ('recording_context', 'work_composer')"
                         " or method = 'unique_name' and source = 'dnb' and category is distinct from 'ensemble'"):
        person_id, method = r.pop("person_id"), r.pop("method")
        credit = Credit(**r)
        if method != "unique_name":
            side.add(credit, person_id, chain.decide(credit, NO_SIDE), rule_of)
        elif name_kind(credit.name) == "full":
            bare = credit._replace(name=hide_given_name(credit.name))
            hidden.add(credit, person_id, chain.decide(bare, NO_SIDE), rule_of)
    return [side, hidden]


def _write_review(export: Export, path: Path, links: list[dict], seed: int) -> int:
    def order(r):
        return hashlib.md5(f"{r['mention_id']}/{r['position']}/{seed}".encode()).hexdigest()
    picked = sorted(links, key=order)[:REVIEW_ROWS]
    ids = sorted({r["new_person"] for r in picked})
    persons = {p["person_id"]: p for p in export.rows(
        "select person_id, name person_name, birth, gnd, wikidata from person"
        f" where person_id in ({', '.join(map(str, ids)) or 'null'})")}
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, REVIEW_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for r in picked:
            writer.writerow({**r, **persons.get(r["new_person"], {}), "person_id": r["new_person"],
                             "rule": r["new_method"], "old_person_id": r["old_person"],
                             "name_kind": name_kind(r["name"])})
    return len(picked)


def write_report(export: Export, run: Path, old: Path | None, verdicts: Path | None, groups: Sequence[str],
                 seed: int, chain: Chain | None = None, footer: Callable[[], str] = lambda: "") -> Path:
    """Write report.md and review.csv into the run's folder; returns the report's path.

    old: a run on the same export to compare with, None: the links of the build. footer: its last
    line, asked for at the end, so that it can name the time the whole command took."""
    data = open_run(run, export)
    build = export.manifest["build"]
    against = f"the links of build {build}" if old is None else \
        f"the run {old} (code {_code(open_run(old, export))})"
    judged = json.loads(Path(verdicts).read_text(encoding="utf-8")) if verdicts else {"recordings": {}}
    wanted = {_credit_key(key)[0] for key, _ in _person_verdicts(judged)}
    before: dict[CreditKey, set[int]] = defaultdict(set)
    after: dict[CreditKey, set[int]] = defaultdict(set)

    export.db.execute(_SCOPE)
    total, split, gained, methods, opened = Counter(), Counter(), Counter(), Counter(), Counter()
    review = []
    for r in export.rows(_joined(run, old)):
        outcome = compare((r["old_person"], r["old_method"]), (r["new_person"], r["new_method"]))
        total[outcome] += 1
        role = r["category"] or "-"
        if r["source"] == "dnb":
            opened["old", role] += r["old_person"] is None
            opened["new", role] += r["new_person"] is None
        if outcome not in ("open", "equal"):
            kind = name_kind(r["name"])
            split[r["source"], role, kind, outcome] += 1
            methods[r["old_method"] or "open", r["new_method"] or "open", outcome] += 1
            if outcome == "gained":
                gained[role, kind] += 1
            if outcome in ("gained", "other_person") and (not groups or kind in groups):
                review.append(r)
        if wanted:
            key = (r["source"], r["external_id"], r["source_text"] or "", r["name"])
            if key in wanted:
                for side, person in ((before, r["old_person"]), (after, r["new_person"])):
                    side[key].update(() if person is None else (person,))

    parts = [f"# Person links on build {build}\n",
             f"Code {_code(data)}, compared with {against}. {data['credits']:,} credits without a source ID"
             " that are open or linked by name. Works, recordings and discs are not decided again.\n",
             "## Links\n", _table(("result", "credits"), [(label, total[o]) for o, label in OUTCOMES.items()]),
             "By source, role before linking, and name:\n",
             _table(("source", "role", "name", *(OUTCOMES[o] for o in ("gained", "lost", "other_person", "other_rule"))),
                    [(*key, *(split[(*key, o)] for o in ("gained", "lost", "other_person", "other_rule")))
                     for key in sorted({k[:3] for k in split})]),
             "By rule:\n",
             _table(("old rule", "new rule", "result", "credits"),
                    [(*k[:2], OUTCOMES[k[2]], n) for k, n in methods.most_common()]),
             "## Open credits of the DNB\n",
             f"Open DNB author credits: {opened['old', 'author']} -> {opened['new', 'author']}\n",
             _table(("role before linking", "open, old", "open, new"),
                    [(role, opened["old", role], opened["new", role])
                     for role in sorted({role for _, role in opened}) if opened["old", role] or opened["new", role]]),
             "## Controls\n"]
    chain = chain or Chain(load_knowledge(export))
    parts += [control.markdown([rule.name for rule in chain.rules], gained) for control in _controls(export, chain)]
    parts.append("## Sample of #261\n")
    if verdicts:
        effect = sample_effect(judged, before, after)
        parts.append(f"{effect.in_scope} of {effect.judged} judged credits are in scope.\n\n"
                     f"missed persons: {effect.missed_before} -> {effect.missed_after}\n")
        for label, keys in (("missed persons now right", effect.now_right), ("right persons lost", effect.lost_right),
                            ("new links no verdict covers", effect.to_check)):
            parts.append(f"{label}: {len(keys)}\n" + "".join(f"- `{key}`\n" for key in keys[:EXAMPLES]))
    else:
        parts.append("not checked (--verdicts)\n")
    n = _write_review(export, run / "review.csv", review, seed)
    parts.append("## Review\n")
    parts.append(f"{n} of {len(review):,} new or changed links in `review.csv` (seed {seed}, names:"
                 f" {', '.join(groups) or 'all'}).\n" if n else "no cases\n")
    parts.append(footer())
    path = run / "report.md"
    path.write_text("\n".join(parts), encoding="utf-8")
    return path
