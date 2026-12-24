"""The annual name index of a CCE volume, and full names taken from it.

Index forms: "Zoch (H. E.) Wigglie eyes. 17141.", a name with ":" followed by one title per
line ("River, river. 6463, 6464."), "Zoltai (Matthew)—Continued." after a page break, and
cross references "Zucca (Mana) pseud. See Castle (A. Z.)". Entry numbers count per year,
so an index in the second-half file also covers the first half.
"""

import re
from dataclasses import dataclass, field

from catalogue.cce.model import Entry, surname_key
from catalogue.works.text import fold


@dataclass(frozen=True)
class IndexLine:
    year: int
    surname: str
    given: str | None
    title: str | None
    numbers: tuple[int, ...]
    see: str | None


@dataclass
class IndexStats:
    lines: int = 0
    pointing_to_entry: int = 0
    agreeing: int = 0
    pseudonyms: list[tuple[str, str]] = field(default_factory=list)


_HEAD = re.compile(r"^([A-Z][\w'’\-]+(?: [A-Z][\w'’\-]+)?)\s*\(([^)]*)\)\s*(?:—\s*Continued\.?)?\s*:?\s*(.*)$")
_NUMBERS = re.compile(r"(\d{1,6}(?:\s*,\s*\d{1,6})*)\.\s*$")
_SEE = re.compile(r"^pseud\.\s*See\s+(.+)$", re.I)


def _given(text: str) -> str | None:
    text = re.sub(r"\.{2,}", ".", text.strip())
    text = re.sub(r"\.(?=[A-Z])", ". ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text if re.search(r"[A-Za-z]", text) else None


def _emit(out: list[IndexLine], year: int, person: tuple[str, str | None], title: str, numbers: str) -> None:
    nums = tuple(int(n) for n in re.findall(r"\d+", numbers))
    out.append(IndexLine(year, person[0], person[1], title.strip(" .,:;‘’'\"") or None, nums, None))


def parse_index(lines: list[str], year: int) -> list[IndexLine]:
    out: list[IndexLine] = []
    person: tuple[str, str | None] | None = None
    buf = ""
    pending_see: list[str] = []
    for line in lines:
        line = line.strip()
        if not line or line == "INDEX" or re.fullmatch(r"\d{1,5}", line):
            continue
        if pending_see:                                   # "See Castle" + "(A. Z.)" on the next line
            pending_see.append(line)
            target = " ".join(pending_see)
            if ")" in line or len(pending_see) > 2:
                out.append(IndexLine(year, person[0], person[1], None, (), target.strip(" .")))
                pending_see = []
            continue
        head = _HEAD.match(line)
        if head:
            person = (head.group(1), _given(head.group(2)))
            buf = ""
            rest = head.group(3).strip()
            see = _SEE.match(rest)
            if see:
                target = see.group(1).strip()
                if ")" in target:
                    out.append(IndexLine(year, person[0], person[1], None, (), target.strip(" .")))
                else:
                    pending_see = [target]
                continue
            line = rest
            if not line:
                continue
        if person is None:
            continue
        buf = f"{buf} {line}".strip() if buf else line
        m = _NUMBERS.search(buf)
        if m:
            _emit(out, year, person, buf[:m.start()], m.group(1))
            buf = ""
    return out


def _initials_agree(printed: str, given: str | None) -> bool:
    """'L. W.' agrees with 'Leo W.'; no given name on either side agrees too."""
    words = printed.split()
    if len(words) < 2 or not given:
        return True
    first_printed = fold(words[0])[:1]
    first_given = fold(given.split()[0])[:1]
    return not first_printed or not first_given or first_printed == first_given


def attach(entries: list[Entry], lines: list[IndexLine]) -> IndexStats:
    """Set Person.full_name where an index line points to the entry and names the same person."""
    by_number = {(e.year, n): e for e in entries for n in e.numbers}
    stats = IndexStats()
    for line in lines:
        if line.see:
            given = f"{line.given} " if line.given else ""
            target = re.match(r"^([^(]+?)\s*\(([^)]*)\)", line.see)
            real = f"{target.group(2).strip()} {target.group(1).strip()}" if target else line.see
            stats.pseudonyms.append((f"{given}{line.surname}", real))
            continue
        stats.lines += 1
        key = surname_key(line.surname)
        hit = False
        agreed = False
        for n in line.numbers:
            entry = by_number.get((line.year, n))
            if entry is None:
                continue
            hit = True
            for person in entry.persons:
                if surname_key(person.name) == key and _initials_agree(person.name, line.given):
                    if line.given:
                        person.full_name = f"{line.given} {line.surname}"
                    agreed = True
        stats.pointing_to_entry += hit
        stats.agreeing += agreed
    return stats
