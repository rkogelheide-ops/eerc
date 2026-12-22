"""Credits merged per person over several statements, for the recording and record pages."""

from collections.abc import Callable, Iterable

from catalogue.name_linking import name_key
from catalogue.roles import AUTHORING, PERFORMING
from catalogue.web.model import Credit, Statement
from catalogue.web.names import display_name
from catalogue.web.roles import category_label, term_label


def performing(credit: Credit) -> bool:
    return credit.category in PERFORMING


def authoring(credit: Credit) -> bool:
    return credit.category in AUTHORING


# Category labels too generic to show next to a specific term ("Tenor", not "Vocal, Tenor").
GENERIC_CATEGORIES = ("performer", "vocal")


def credit_key(credit: Credit) -> tuple:
    """Linked credits merge per person, unlinked ones per comparable name."""
    if credit.person_id:
        return ("p", credit.person_id)
    key = name_key(credit.name)
    return ("n", key) if key.surname else ("n", credit.name.casefold())


def credit_entries(statements: Iterable[Statement], wanted: Callable[[Credit], bool]) -> list[dict]:
    """One entry per person (or comparable unlinked name) over all statements.

    labels: the role terms in first-seen order; credits without a term contribute
    their category label, except generic ones when the entry has a term label.
    raw: the roles and source lines as the sources wrote them, for the tooltip.
    key: credit_key of the person or name the entry stands for.
    derived_from: the origin's source name when every credit of the entry was carried over from
    another entry of the same recording (#129), else None; sources then names the origin's source.
    """
    entries: dict = {}
    for statement in statements:
        for credit in statement.credits:
            if not wanted(credit):
                continue
            key = credit_key(credit)
            entry = entries.setdefault(key, {
                "key": key, "name": display_name(credit.person_name, credit.person_name_source) or credit.name, "person_id": credit.person_id,
                "kind": credit.person_kind, "labels": [], "sources": [], "raw": [], "_terms": [], "_categories": [],
                "derived_from": credit.derived_from,
            })
            if credit.derived_from is None:
                entry["derived_from"] = None
            terms, categories = entry["_terms"], entry["_categories"]
            if credit.role_term:
                if credit.role_term not in terms:
                    terms.append(credit.role_term)
            elif credit.category not in categories:
                categories.append(credit.category)
            for raw in (credit.role_raw, credit.source_text):
                if raw and raw not in entry["raw"]:
                    entry["raw"].append(raw)
            code = credit.derived_code or statement.source_code
            if code not in entry["sources"]:
                entry["sources"].append(code)
    for entry in entries.values():
        terms, categories = entry.pop("_terms"), entry.pop("_categories")
        labels = [str(term_label(t)) for t in terms]
        for category in categories:
            if terms and category in GENERIC_CATEGORIES:
                continue
            label = str(category_label(category))
            if label not in labels:
                labels.append(label)
        entry["labels"] = labels
    return list(entries.values())


def visible_credits(entries: list[dict], statements: Iterable[Statement]) -> tuple[list[dict], list[dict]]:
    """(shown, folded) credit entries, order kept.

    Shown: named by a non-discography source or by two or more sources. Discogs lists the
    credits of a whole release (e.g. a complete opera set) on every side, so a name only one
    discography gives is folded. If that would fold everything, everything is shown.
    """
    kinds = {s.source_code: s.source_kind for s in statements}
    shown, folded = [], []
    for e in entries:
        named_by_library = any(kinds.get(code) != "discography" for code in e["sources"])
        (shown if named_by_library or len(e["sources"]) >= 2 else folded).append(e)
    if not shown:
        return list(entries), []
    return shown, folded
