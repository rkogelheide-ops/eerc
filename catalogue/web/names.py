"""How person names are shown on the website."""


def display_name(name: str | None) -> str | None:
    """Direct order for an inverted authority name: "Cleva, Fausto" -> "Fausto Cleva".

    The database keeps the GND form (surname first, good for sorting and lists);
    readers see the direct form. Only names with exactly one comma and text on
    both sides are turned around; particles stay where GND puts them
    ("Beethoven, Ludwig van" -> "Ludwig van Beethoven"). Names with several commas
    ("Friedrich II., Preußen, König"), without a comma, or with an empty side are
    returned unchanged.
    """
    if not name or name.count(",") != 1:
        return name
    surname, forenames = (part.strip() for part in name.split(","))
    if not surname or not forenames:
        return name
    return f"{forenames} {surname}"
