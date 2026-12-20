"""Map a lobid-gnd work record (JSON-LD as https://lobid.org/gnd/<id>.json gives it) to an AnchorWork.

GND names a part by its whole hierarchy: "Il trittico. Gianni Schicchi. O mio babbino caro".
The work's own title is the last ". " segment; the full name is kept as a preferred title
too, and the leading segments name the parent when the record has no broaderTermPartitive
link (as "Il trittico. Gianni Schicchi" has none).
"""

import re

from catalogue.clean import strip_invisible
from catalogue.works.model import AnchorWork

_ID_TAIL = re.compile(r"[^/]+$")
_ANGLE = re.compile(r"^(?P<parent>.+?)\s*<(?P<part>[^<>]+)>$")    # "Tosca <Vissi d'arte>"
# A ". " after these words, after a single letter or after an ordinal ("der 1. Lage") does
# not end a hierarchy level; after a number that follows one of NUMBER_WORDS it does
# ("Lieder, op. 104. An Sami").
ABBREVIATIONS = frozenset("op nr no bd vol hob kv bwv wq d s st dr hl sog bzw u a".split())
NUMBER_WORDS = frozenset("op nr no kv bwv hob d wq bd vol".split())
_NUMBERED = re.compile(r"^(?:Nr|No|Op|Teil|Akt|Act)\b|^\d", re.I)
WORK_TYPES = {
    "oper": "opera", "operette": "operetta", "arie": "aria", "opernarie": "aria", "lied": "song",
    "marsch": "march", "sinfonie": "symphony", "symphonie": "symphony", "tanz": "dance",
    "walzer": "waltz", "potpourri": "potpourri", "konzert": "concerto", "ouvertüre": "overture",
    "chor": "chorus", "duett": "duet", "schlager": "song", "chanson": "song", "operettenlied": "song",
}


def _tail(uri: str) -> str:
    return _ID_TAIL.search(uri).group(0)


def _levels(name: str) -> list[str]:
    """The name split at the ". " that separate hierarchy levels."""
    parts, start = [], 0
    for m in re.finditer(r"\. ", name):
        words = name[:m.start()].replace(",", " ").split()
        word = words[-1].casefold() if words else ""
        before = words[-2].rstrip(".").casefold() if len(words) > 1 else ""
        if word in ABBREVIATIONS or len(word) == 1:
            continue
        if word.isdigit() and before not in NUMBER_WORDS:
            continue
        parts.append(name[start:m.start()])
        start = m.end()
    parts.append(name[start:])
    return parts


def split_name(name: str) -> tuple[str | None, str]:
    """(parent name, own title) of a GND work name; (None, name) when it has no hierarchy.

    A numbered last segment ("Sinfonien. Nr. 5") stays with its predecessor.
    """
    m = _ANGLE.match(name)
    if m:
        return m.group("parent"), m.group("part")
    parts = _levels(name)
    cut = len(parts) - 1
    if cut > 0 and _NUMBERED.match(parts[cut]):
        cut -= 1
    if cut <= 0:
        return None, name
    return ". ".join(parts[:cut]), ". ".join(parts[cut:])


def from_lobid(record: dict) -> AnchorWork | None:
    """The record as an AnchorWork; None when it is not a musical work."""
    if "MusicalWork" not in (record.get("type") or []):
        return None
    name = strip_invisible(record["preferredName"])
    parent_name, title = split_name(name)
    titles: list[tuple[str, str | None, str]] = [(name, None, "preferred")]
    if title != name:
        titles.append((title, None, "preferred"))
    for variant in map(strip_invisible, record.get("variantName") or []):
        for t in dict.fromkeys((variant, split_name(variant)[1])):
            if (t, None, "variant") not in titles:
                titles.append((t, None, "variant"))
    composers = record.get("firstComposer") or []
    broader = record.get("broaderTermPartitive") or []
    forms = [f["label"].casefold() for f in record.get("formOfWorkAndExpression") or []]
    numbers = record.get("thematicIndexNumericDesignationOfMusicalWork") or []
    languages = record.get("languageCode") or []
    other_ids = {}
    for same in record.get("sameAs") or []:
        abbr = (same.get("collection") or {}).get("abbr")
        if abbr in ("WIKIDATA", "VIAF", "LC"):
            other_ids.setdefault(abbr.lower(), _tail(same["id"]))
    return AnchorWork(
        origin="gnd",
        external_id=record["gndIdentifier"],
        title=title,
        titles=titles,
        composer_name=composers[0]["label"] if composers else None,
        composer_ids={"gnd": _tail(composers[0]["id"])} if composers else {},
        work_type=next((WORK_TYPES.get(f, f) for f in forms), None),
        catalogue_no=numbers[0] if numbers else None,
        parent_external_id=_tail(broader[0]["id"]) if broader else None,
        parent_name=None if broader else parent_name,
        language=_tail(languages[0]["id"]) if languages else None,
        other_ids=other_ids,
    )
