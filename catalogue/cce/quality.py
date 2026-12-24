"""Automated quality figures of the CCE parse (no hand-checked samples, #71)."""

from collections import Counter
from dataclasses import dataclass, field

from catalogue.cce.index import IndexStats
from catalogue.cce.model import Entry
from catalogue.cce.segment import RawEntry
from catalogue.cce.volumes import Volume


@dataclass
class VolumeQuality:
    volume: str
    year: int
    first: int | None
    last: int | None
    parsed: int
    failed: int
    missing: list[int]
    duplicates: list[int]
    complete: dict[str, float]
    index_used: bool
    index_lines: int = 0
    index_agreeing: int = 0
    keyed: bool = False                     # 1946 layouts: no entry numbers
    notes: list[str] = field(default_factory=list)

    @property
    def coverage(self) -> float | None:
        if self.first is None or self.keyed:
            return None
        span = self.last - self.first + 1
        return (span - len(self.missing)) / span if span else None


def _share(entries: list[Entry], has) -> float:
    return sum(1 for e in entries if has(e)) / len(entries) if entries else 0.0


def for_volume(volume: Volume, entries: list[Entry], failed: list[RawEntry], stats: IndexStats | None) -> VolumeQuality:
    parsed_numbers = [n for e in entries for n in e.numbers]
    all_numbers = parsed_numbers + [n for r in failed for n in r.numbers]
    keyed = not all_numbers
    first = min(all_numbers) if all_numbers else None
    last = max(all_numbers) if all_numbers else None
    seen = set(all_numbers)
    missing = [n for n in range(first, last + 1) if n not in seen] if all_numbers else []
    duplicates = sorted(n for n, c in Counter(parsed_numbers).items() if c > 1)
    complete = {
        "title": _share(entries, lambda e: bool(e.title)),
        "person": _share(entries, lambda e: bool(e.persons)),
        "reg_date": _share(entries, lambda e: bool(e.reg_date)),
        "reg_number": _share(entries, lambda e: bool(e.reg_number)),
    }
    return VolumeQuality(volume.identifier, volume.year, first, last, len(entries), len(failed), missing, duplicates,
                         complete, stats is not None and stats.lines > 0,
                         stats.lines if stats else 0, stats.agreeing if stats else 0, keyed)


def _key(e: Entry) -> tuple:
    return (e.title.casefold(), tuple(p.name for p in e.persons), e.reg_number)


def two_scan_agreement(a: list[Entry], b: list[Entry]) -> float:
    """Share of entry numbers present in both scans whose title, names and registration agree."""
    first = {n: e for e in a for n in e.numbers}
    second = {n: e for e in b for n in e.numbers}
    common = first.keys() & second.keys()
    if not common:
        return 0.0
    return sum(1 for n in common if _key(first[n]) == _key(second[n])) / len(common)


def _pct(x: float | None) -> str:
    return "–" if x is None else f"{x:.1%}"


def render(quality: list[VolumeQuality], two_scan: float | None) -> str:
    lines = ["## Parse quality (automated)", "",
             "| volume | year | numbers | parsed | failed | missing | coverage | title | person | date | reg. no. "
             "| index lines | index agree |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for q in quality:
        span = "keyed" if q.keyed else f"{q.first}–{q.last}"
        agree = f"{q.index_agreeing / q.index_lines:.1%}" if q.index_lines else "–"
        lines.append(f"| {q.volume} | {q.year} | {span} | {q.parsed} | {q.failed} | {len(q.missing)} | "
                     f"{_pct(q.coverage)} | {_pct(q.complete['title'])} | {_pct(q.complete['person'])} | "
                     f"{_pct(q.complete['reg_date'])} | {_pct(q.complete['reg_number'])} | {q.index_lines} | {agree} |")
    numbered = [q for q in quality if not q.keyed and q.first is not None]
    span = sum(q.last - q.first + 1 for q in numbered)
    found = sum(q.last - q.first + 1 - len(q.missing) for q in numbered)
    parsed = sum(q.parsed for q in quality)
    failed = sum(q.failed for q in quality)
    idx = sum(q.index_lines for q in quality)
    agree = sum(q.index_agreeing for q in quality)
    lines += ["", f"- Entries parsed: {parsed:,}; failed: {failed:,}.",
              f"- Number coverage (numbered volumes): {found:,} of {span:,} ({found / span:.1%})." if span else "",
              f"- Index lines pointing to an agreeing entry: {agree:,} of {idx:,} ({agree / idx:.1%})." if idx else "",
              f"- Two scans of 1923 parse identically: {two_scan:.1%} of the common entry numbers."
              if two_scan is not None else ""]
    return "\n".join(line for line in lines if line is not None) + "\n"
