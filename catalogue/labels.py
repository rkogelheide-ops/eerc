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
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from catalogue.matrix import matrix_family

LABELS_CSV = Path(__file__).parent / "data" / "labels.csv"

# DNB writes its label code after the name: "Odeon (LC 0015)".
DNB_CODE = re.compile(r"\(\s*(LC)\s*(\d+)\s*\)", re.IGNORECASE)
# Discogs tells labels of the same name apart with a number: "Apollo (23)".
DISCOGS_DISAMBIGUATOR = re.compile(r"\(\s*\d+\s*\)\s*$")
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
    return CleanLabel(name, code, placeholder)


@dataclass(frozen=True)
class Registry:
    labels: dict[int, Label]
    digest: str                     # sha256 of the CSV bytes: part of the key version
    by_discogs: dict[int, int]
    by_dnb_code: dict[str, int]
    by_name: dict[str, int]         # cleaned canonical names and aliases

    def _match(self, label_id: int) -> LabelMatch:
        label = self.labels[label_id]
        return LabelMatch(label_id, label.family, label.parent_id, f"label:{label_id}")

    def resolve(self, raw: str | None, discogs_id: int | None = None) -> LabelMatch:
        clean = clean_label(raw)
        if clean.placeholder:
            return LabelMatch(None, None, None, None)
        for found in (self.by_discogs.get(discogs_id) if discogs_id is not None else None,
                      self.by_dnb_code.get(clean.dnb_code) if clean.dnb_code else None,
                      self.by_name.get(clean.name)):
            if found is not None:
                return self._match(found)
        family = matrix_family(raw)
        return LabelMatch(None, None if family == "generic" else family, None, f"generic:{clean.name}")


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
            by_name.setdefault(clean_label(spelling).name, label.id)
    return Registry(labels, hashlib.sha256(data).hexdigest(), by_discogs, by_dnb, by_name)


def load_registry(path: Path = LABELS_CSV) -> Registry:
    return parse_registry(Path(path).read_bytes())


@cache
def default_registry() -> Registry:
    """The registry of the repo file, read once per process."""
    return load_registry(LABELS_CSV)
