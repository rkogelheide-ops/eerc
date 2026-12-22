"""How person names are shown on the website."""

import re

from catalogue.name_linking import is_pseudo

# A name suffix after the comma ("Joe Mares, Jr."): the comma does not invert the name.
# A single I, V or X is an initial ("Romero, V."), a numeral needs two letters or more.
_SUFFIX = re.compile(r"(?i:jr|sr|jun|sen)\.?|[IVX]{2,}\.?")

# Name origins stored surname first: GND preferred names, and names from library credits.
INVERTED_SOURCES = ("gnd", "library")


def name_source_sql(alias: str) -> str:
    """person.name_source as the website reads it: 'gnd' or 'wikidata' as stored, else 'library'
    for a name taken from a library credit (BnF, SBN, DNB: no authority name and no Discogs ID;
    those records write "Surname, Forename"), else null (a Discogs name, shown as stored)."""
    return f"coalesce({alias}.name_source, case when {alias}.discogs is null then 'library' end)"


def display_name(name: str | None, source: str | None = None) -> str | None:
    """Direct order for an inverted GND or library name: "Cleva, Fausto" -> "Fausto Cleva" (#192).

    source is person.name_source as name_source_sql reads it. GND preferred names and
    names from library credits (BnF, SBN, DNB) are stored surname first (good for sorting
    and lists) and shown in direct order; every other name (Wikidata labels, names from
    Discogs credits) is shown as stored: there a comma does not mean inversion ("Joe
    Mares, Jr.", "Master Records, Inc."). Only names with exactly one comma and text on both sides
    are turned around; particles stay where GND puts them ("Beethoven, Ludwig van" ->
    "Ludwig van Beethoven"). Never turned around, even from GND: several commas
    ("Friedrich II., Preußen, König"), a suffix after the comma, ensemble names.
    """
    if not name or source not in INVERTED_SOURCES or name.count(",") != 1:
        return name
    surname, forenames = (part.strip() for part in name.split(","))
    if not surname or not forenames or _SUFFIX.fullmatch(forenames) or is_pseudo(name):
        return name
    return f"{forenames} {surname}"
