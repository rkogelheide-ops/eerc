"""How person names are shown on the website."""

import re

from catalogue.name_linking import is_pseudo

# A name suffix after the comma ("Joe Mares, Jr."): the comma does not invert the name.
_SUFFIX = re.compile(r"(?i:jr|sr|jun|sen)\.?|[IVX]+\.?")


def display_name(name: str | None, source: str | None = None) -> str | None:
    """Direct order for an inverted GND name: "Cleva, Fausto" -> "Fausto Cleva".

    person.name_source tells where person.name came from (catalogue.person_names).
    GND preferred names are stored surname first (good for sorting and lists) and
    shown in direct order; every other name (Wikidata labels, names as created from
    Discogs or BnF credits, names of persons not yet refreshed) is shown as stored:
    there a comma does not mean inversion ("Joe Mares, Jr.", "Orchester des Deutschen
    Opernhauses, Berlin"). Only names with exactly one comma and text on both sides
    are turned around; particles stay where GND puts them ("Beethoven, Ludwig van" ->
    "Ludwig van Beethoven"). Never turned around, even from GND: several commas
    ("Friedrich II., Preußen, König"), a suffix after the comma, ensemble names.
    """
    if not name or source != "gnd" or name.count(",") != 1:
        return name
    surname, forenames = (part.strip() for part in name.split(","))
    if not surname or not forenames or _SUFFIX.fullmatch(forenames) or is_pseudo(name):
        return name
    return f"{forenames} {surname}"
