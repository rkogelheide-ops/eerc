"""Label registry: raw label spellings -> a label with a stable ID.

docs/superpowers/specs/2026-12-02-label-catalog-normalization-design.md, "Label normalisation".

A disc is identified by label + catalogue number, and a different label is a different
disc (owner's decision of 2026-12-03). So before two catalogue numbers can be compared,
the label spellings of the sources must be brought together: "DECCA" and "Decca" are one
label, "Odeon (LC 0015)" (DNB) and "Odéon" (BnF) too.

The registry is the file catalogue/data/labels.csv, reviewed by pull request:

    id,name,family,parent_id,dnb_label_code,discogs_ids,wikidata,aliases

- id: stable, never reused or renumbered (later public as /label/<id>);
- family: the matrix family (catalogue.matrix.FAMILIES) or empty;
- parent_id: the parent of a sub-label ("Victor Red Seal" under "Victor");
- discogs_ids and aliases: "|"-separated; aliases are other spellings, compared after
  clean_label(), so case, accents and spacing never need their own alias.

Lookup order in Registry.resolve(): Discogs label ID -> DNB label code -> alias ->
cleaned canonical name. A spelling the registry does not know still gets a scope of its
own, "generic:<cleaned name>", so it can match the identical spelling of another source
but never a different unknown label. Placeholders ("ZZ [Label unbekannt]", empty, "Not
On Label") get no scope at all: a number without a label never matches.
"""

import csv
import hashlib
import io
import re
import unicodedata
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from catalogue.matrix import matrix_family

LABELS_CSV = Path(__file__).parent / "data" / "labels.csv"

# DNB writes its label code after the name: "Odeon (LC 0015)".
DNB_CODE = re.compile(r"\(\s*(LC)\s*(\d+)\s*\)", re.IGNORECASE)
# Discogs tells labels of the same name apart with a number: "Apollo (23)".
# Such a name is a different label from the plain one, so it is matched by its Discogs
# ID only, never by name ("Columbia (2)" is not "Columbia").
DISCOGS_DISAMBIGUATOR = re.compile(r"\(\s*(\d+)\s*\)\s*$")
# Words that say "this is a label/record" and are not part of its name, at the start
# or end of the cleaned name. Longest first.
GENERIC_WORDS = ("records inc", "schallplatte", "records", "record", "disque", "platte")
# Spellings that stand for "label not known" (checked on the cleaned name).
PLACEHOLDER = re.compile(r"^zz\b|label unbekannt|^not on label\b|^unknown\b|^s n$|^sans label$|^ohne label$")


@dataclass(frozen=True)
class CleanLabel:
    name: str              # cleaned spelling used for comparison
    dnb_code: str | None   # "LC 0015"
    placeholder: bool
    disambiguator: str | None = None   # Discogs "(2)" -> "2"

    @property
    def scope_name(self) -> str:
        """The name for a generic scope: the disambiguator keeps same-named labels apart."""
        return f"{self.name} ({self.disambiguator})" if self.disambiguator else self.name


@dataclass(frozen=True)
class Label:
    id: int
    name: str
    family: str | None
    parent_id: int | None
    dnb_label_code: str | None
    discogs_ids: tuple[int, ...]
    wikidata: str | None
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class LabelMatch:
    label_id: int | None
    family: str | None
    parent_id: int | None
    scope: str | None      # "label:<id>", "generic:<cleaned name>", or None (placeholder)


def _strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def clean_label(raw: str | None) -> CleanLabel:
    """Spelling noise removed: label code and disambiguator out, case, accents, quotes,
    punctuation, spacing and generic words ("Records", "Disque") dropped."""
    text = unicodedata.normalize("NFC", raw or "")
    code = None
    found = DNB_CODE.search(text)
    if found:
        code = f"LC {found.group(2)}"
        text = text[:found.start()] + " " + text[found.end():]
    number = DISCOGS_DISAMBIGUATOR.search(text)
    disambiguator = number.group(1) if number else None
    text = DISCOGS_DISAMBIGUATOR.sub(" ", text)
    text = _strip_accents(text).casefold()
    text = re.sub(r"['’`´]", "", text)                 # "master's" = "masters"
    text = re.sub(r"[^\w&+]|_", " ", text)             # quotes, brackets, dots, hyphens
    name = " ".join(text.split())
    changed = True
    while changed:
        changed = False
        for word in GENERIC_WORDS:
            if name.startswith(word + " "):
                name, changed = name[len(word) + 1:], True
            elif name.endswith(" " + word):
                name, changed = name[:-len(word) - 1], True
    placeholder = not name or bool(PLACEHOLDER.search(name))
    return CleanLabel(name, code, placeholder, disambiguator)


@dataclass(frozen=True)
class Registry:
    labels: dict[int, Label]
    digest: str                     # sha256 of the CSV bytes: part of the key version
    by_discogs: dict[int, int]
    by_dnb_code: dict[str, int]
    by_name: dict[str, int]         # cleaned canonical names and aliases

    def match_id(self, label_id: int) -> LabelMatch:
        """The match for a registry label ID (e.g. stored in record_issue)."""
        label = self.labels[label_id]
        return LabelMatch(label_id, label.family, label.parent_id, f"label:{label_id}")

    def resolve(self, raw: str | None, discogs_id: int | None = None) -> LabelMatch:
        clean = clean_label(raw)
        if clean.placeholder:
            return LabelMatch(None, None, None, None)
        candidates = [self.by_discogs.get(discogs_id) if discogs_id is not None else None]
        if not clean.disambiguator:
            candidates += [self.by_dnb_code.get(clean.dnb_code) if clean.dnb_code else None,
                           self.by_name.get(clean.name)]
        for found in candidates:
            if found is not None:
                return self.match_id(found)
        family = matrix_family(raw)
        return LabelMatch(None, None if family == "generic" else family, None, f"generic:{clean.scope_name}")


def _ints(text: str) -> tuple[int, ...]:
    return tuple(int(x) for x in text.split("|") if x.strip())


def _texts(text: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in text.split("|") if x.strip())


def parse_registry(data: bytes) -> Registry:
    labels: dict[int, Label] = {}
    for row in csv.DictReader(io.StringIO(data.decode("utf-8"))):
        label = Label(
            id=int(row["id"]), name=row["name"].strip(), family=row["family"].strip() or None,
            parent_id=int(row["parent_id"]) if row["parent_id"].strip() else None,
            dnb_label_code=row["dnb_label_code"].strip() or None, discogs_ids=_ints(row["discogs_ids"]),
            wikidata=row["wikidata"].strip() or None, aliases=_texts(row["aliases"]))
        if label.id in labels:
            raise ValueError(f"label id {label.id} twice in the registry")
        labels[label.id] = label
    by_discogs = {d: label.id for label in labels.values() for d in label.discogs_ids}
    by_dnb = {label.dnb_label_code: label.id for label in labels.values() if label.dnb_label_code}
    by_name: dict[str, int] = {}
    for label in labels.values():
        for spelling in (label.name, *label.aliases):
            clean = clean_label(spelling)
            if not clean.disambiguator:      # "Bluebird (3)" is found by its Discogs ID only
                by_name.setdefault(clean.name, label.id)
    return Registry(labels, hashlib.sha256(data).hexdigest(), by_discogs, by_dnb, by_name)


def load_registry(path: Path = LABELS_CSV) -> Registry:
    return parse_registry(Path(path).read_bytes())


@cache
def default_registry() -> Registry:
    """The registry of the repo file, read once per process."""
    return load_registry(LABELS_CSV)


# --- Mirror into the database ---------------------------------------------------

def sync_labels(conn, registry: Registry) -> int:
    """Mirror the registry into label / label_alias; return the number of changed rows.

    Labels are upserted by id and never deleted (their ids stay valid for issue rows and
    later /label/<id> pages); label_alias is made equal to the registry. Does not commit.
    """
    # Read the table once and write only what differs: run once per import run and in
    # tests per inserted record, so the unchanged case must stay one query.
    current = {r["id"]: (r["id"], r["name"], r["family"], r["dnb_label_code"], list(r["discogs_ids"] or []),
                         r["wikidata"], r["parent_label_id"])
               for r in conn.execute("select id, name, family, dnb_label_code, discogs_ids, wikidata,"
                                     " parent_label_id from label")}
    wanted_rows = [(l.id, l.name, l.family, l.dnb_label_code, list(l.discogs_ids), l.wikidata, l.parent_id)
                   for l in registry.labels.values()]
    rows = [r[:6] for r in wanted_rows if current.get(r[0], (None,) * 7)[:6] != r[:6]]
    parents = [(r[6], r[0]) for r in wanted_rows if current.get(r[0], (None,) * 7)[6] != r[6]]
    with conn.cursor() as cur:
        if rows:
            cur.executemany(
                "insert into label (id, name, family, dnb_label_code, discogs_ids, wikidata)"
                " values (%s, %s, %s, %s, %s, %s) on conflict (id) do update set name = excluded.name,"
                " family = excluded.family, dnb_label_code = excluded.dnb_label_code,"
                " discogs_ids = excluded.discogs_ids, wikidata = excluded.wikidata", rows)
        # Parents after all rows exist, so a child may come before its parent in the file.
        if parents:
            cur.executemany("update label set parent_label_id = %s where id = %s", parents)
    changed = len(rows) + len(parents)
    wanted = {}
    for l in registry.labels.values():
        for spelling, origin in ((l.name, "rule"), *((a, "hand") for a in l.aliases)):
            clean = clean_label(spelling)
            if not clean.disambiguator:      # as in parse_registry: Discogs ID only
                wanted.setdefault(clean.name, (l.id, origin))
    wanted.pop("", None)
    current = {r["alias_norm"]: (r["label_id"], r["origin"])
               for r in conn.execute("select alias_norm, label_id, origin from label_alias")}
    gone = [a for a, v in current.items() if wanted.get(a) != v]
    new = [(a, i, o) for a, (i, o) in wanted.items() if current.get(a) != (i, o)]
    if gone:
        conn.execute("delete from label_alias where alias_norm = any(%s)", (gone,))
    if new:
        with conn.cursor() as cur:
            cur.executemany("insert into label_alias (alias_norm, label_id, origin) values (%s, %s, %s)", new)
    return changed + len(gone) + len(new)


# --- Proposals for the registry (owner review) --------------------------------

# Why spellings ended up in one proposal, strongest first.
REASONS = ("dnb_code", "discogs_id", "name")


@dataclass
class Proposal:
    cleaned: str                         # cleaned name of the most frequent spelling
    raw_examples: list[str]              # spellings as written, most mentions first
    mentions_by_source: dict[str, int]
    dnb_codes: list[str]
    discogs_ids: list[int]
    suggested_label_id: int | None       # an existing label one of the spellings resolves to
    reason: str                          # strongest link that joined the spellings (REASONS)
    # Other proposals whose records share recordings and number with this one:
    # (cleaned name, pairs), most pairs first. Alias, sub-label or sister label? The owner decides.
    related: list[tuple[str, int]] = field(default_factory=list)


def _discogs_ids(conn) -> dict[str, set[int]]:
    """Discogs label IDs per spelling, from the release payloads (public records)."""
    rows = conn.execute(
        "select l->>'name' name, (l->>'id')::bigint id from source_record r join source s on s.id = r.source_id,"
        " jsonb_array_elements(coalesce(r.payload->'labels', '[]'::jsonb)) l"
        " where s.code = 'discogs' and s.publishable and r.withdrawn_at is null and l->>'id' ~ '^[0-9]+$'"
        " group by 1, 2")
    out: dict[str, set[int]] = {}
    for r in rows:
        out.setdefault(r["name"], set()).add(r["id"])
    return out


def propose(conn, registry: Registry, share: float = 0.9) -> list[Proposal]:
    """Group the spellings that cover `share` of each source's mentions into proposed labels.

    Spellings are joined by DNB label code, then Discogs label ID, then equal cleaned name.
    Ground-truth pairs (same recordings, same number as letters and digits) only list the
    other proposal under `related`: the Gramophone Company used one number on HMV,
    Electrola and Grammophon, so joining by them chained a whole family into one group.
    Placeholders ("ZZ [Label unbekannt]") are left out. Only the owner turns a proposal
    into rows of labels.csv: a different label is a different disc.
    """
    from catalogue import catalog_evidence
    from catalogue.catalog_evidence import _alnum

    spellings = [s for s in catalog_evidence.label_inventory(conn, share) if not clean_label(s.raw).placeholder]
    ids = _discogs_ids(conn)
    parent: dict[str, str] = {}
    link: dict[str, str] = {}            # root -> strongest reason seen

    def find(x: str) -> str:
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str, reason: str) -> None:
        ra, rb = find(a), find(b)
        reasons = [r for r in (link.get(ra), link.get(rb), reason) if r]
        best = min(reasons, key=REASONS.index)
        if ra != rb:
            parent[rb] = ra
        link[ra] = best

    raws = sorted({s.raw for s in spellings})
    for raw in raws:
        find(raw)
    by_code: dict[str, str] = {}
    by_discogs: dict[int, str] = {}
    by_name: dict[str, str] = {}
    for raw in raws:
        clean = clean_label(raw)
        if clean.dnb_code:
            union(by_code.setdefault(clean.dnb_code, raw), raw, "dnb_code")
        for d in ids.get(raw, ()):
            union(by_discogs.setdefault(d, raw), raw, "discogs_id")
    for raw in raws:
        union(by_name.setdefault(clean_label(raw).scope_name, raw), raw, "name")
    known = set(raws)
    related: dict[str, dict[str, int]] = {}      # root -> other root -> pairs
    for p in catalog_evidence.ground_truth_pairs(conn):
        if p.relation != "equal" or p.label_a not in known or p.label_b not in known:
            continue
        ra, rb = find(p.label_a), find(p.label_b)
        if ra != rb and _alnum(p.catalog_a) and _alnum(p.catalog_a) == _alnum(p.catalog_b):
            for x, y in ((ra, rb), (rb, ra)):
                related.setdefault(x, {})[y] = related.get(x, {}).get(y, 0) + 1

    groups: dict[str, list] = {}
    for s in spellings:
        groups.setdefault(find(s.raw), []).append(s)
    top: dict[str, str] = {}                      # root -> cleaned name of its most frequent spelling
    for root, members in groups.items():
        counts: dict[str, int] = {}
        for s in members:
            counts[s.raw] = counts.get(s.raw, 0) + s.mentions
        top[root] = clean_label(min(counts, key=lambda r: (-counts[r], r))).name
    out = []
    for root, members in groups.items():
        by_raw: dict[str, int] = {}
        per_source: dict[str, int] = {}
        for s in members:
            by_raw[s.raw] = by_raw.get(s.raw, 0) + s.mentions
            per_source[s.source] = per_source.get(s.source, 0) + s.mentions
        ordered = sorted(by_raw, key=lambda r: (-by_raw[r], r))
        suggested = next((m.label_id for m in (registry.resolve(r) for r in ordered) if m.label_id), None)
        out.append(Proposal(
            cleaned=clean_label(ordered[0]).name, raw_examples=ordered, mentions_by_source=per_source,
            dnb_codes=sorted({c for r in ordered if (c := clean_label(r).dnb_code)}),
            discogs_ids=sorted({d for r in ordered for d in ids.get(r, ())}),
            suggested_label_id=suggested, reason=link.get(root, "name"),
            related=sorted(((top[r], n) for r, n in related.get(root, {}).items()), key=lambda x: (-x[1], x[0]))))
    out.sort(key=lambda p: (-sum(p.mentions_by_source.values()), p.cleaned))
    return out


def write_proposals(conn, out: Path) -> int:
    """Write propose() for the repo registry as CSV for review; returns the number of rows."""
    proposals = propose(conn, default_registry())
    with open(out, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["group", "suggested_label_id", "reason", "cleaned", "raw_examples", "mentions_by_source",
                    "dnb_codes", "discogs_ids", "related"])
        for n, p in enumerate(proposals, 1):
            w.writerow([n, p.suggested_label_id or "", p.reason, p.cleaned, " | ".join(p.raw_examples),
                        " ".join(f"{k}={v}" for k, v in sorted(p.mentions_by_source.items())),
                        "|".join(p.dnb_codes), "|".join(map(str, p.discogs_ids)),
                        " | ".join(f"{name} ({n})" for name, n in p.related)])
    return len(proposals)


def main(argv: list[str] | None = None) -> None:
    import argparse

    from catalogue.db import connect

    parser = argparse.ArgumentParser(prog="python -m catalogue.labels")
    sub = parser.add_subparsers(dest="command", required=True)
    prop = sub.add_parser("propose", help="write label proposals for review (read-only; not labels.csv)")
    prop.add_argument("--out", type=Path, required=True)
    prop.add_argument("--timeout-minutes", type=int, default=60, help="statement timeout")
    args = parser.parse_args(argv)
    with connect(options=f"-c statement_timeout={args.timeout_minutes * 60_000}") as conn:
        n = write_proposals(conn, args.out)
        conn.rollback()     # only a temp table was written
    print(f"wrote {n} proposals to {args.out}")


if __name__ == "__main__":
    main()
