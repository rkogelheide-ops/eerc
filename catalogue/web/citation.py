"""Citation suggestion for a recording page."""

from datetime import date

_MONTHS_EN = (
    "January", "February", "March", "April", "May", "June", "July",
    "August", "September", "October", "November", "December",
)


def composer_short(name: str) -> str:
    """Surname of an inverted name ("Leoncavallo, Ruggero"); other names unchanged."""
    return name.split(",", 1)[0].strip() if "," in name else name.strip()


def _date(lang: str, d: date) -> str:
    if lang == "de":
        return f"{d.day:02d}.{d.month:02d}.{d.year}"
    return f"{d.day} {_MONTHS_EN[d.month - 1]} {d.year}"


def format_citation(
    lang: str, *, performer: str | None, title: str | None, composer: str | None,
    label: str | None, catalog_no: str | None, matrix: str | None,
    platform: str, url: str, accessed: date,
) -> str:
    de = lang == "de"
    parts = []
    if performer:
        parts.append(performer)
    if title:
        parts.append(f"{title} ({composer})" if composer else title)
    elif composer:
        parts.append(f"({composer})")
    issue = " ".join(p for p in (label, catalog_no) if p)
    if issue:
        parts.append(issue)
    if matrix:
        parts.append(f"{'Mx. Nr.' if de else 'Mx. no.'} {matrix}")
    when = f"abgerufen am {_date(lang, accessed)}" if de else f"accessed {_date(lang, accessed)}"
    return f"{', '.join(parts)}. In: {platform}, {url} ({when})."
