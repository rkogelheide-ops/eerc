"""Raw source records as lines, and marks for the names and titles the review rows refer to."""

import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class RawLine:
    label: str   # MARC tag ("245") or JSON path ("tracks[1].extraartists[0].name")
    text: str


@dataclass(frozen=True)
class Segment:
    text: str
    mark: str | None   # row label ("P2") or None


def raw_lines(payload: dict) -> list[RawLine]:
    """Every field of a stored payload: MARC (has "df") as tag lines, else JSON leaf paths.
    Text is composed (NFC): DNB stores umlauts decomposed, the catalogue's titles and names composed."""
    if "df" in payload:
        lines = [RawLine(tag, _nfc(value)) for tag, value in (payload.get("cf") or {}).items()]
        for field in payload["df"]:
            tag, subfields = field[0], field[-1]
            lines.append(RawLine(tag, _nfc(" ".join(f"${code} {value}" for code, value in subfields))))
        return lines
    lines = []
    _walk(payload, "", lines)
    return lines


def _nfc(value) -> str:
    return unicodedata.normalize("NFC", str(value))


def _walk(value, path: str, out: list[RawLine]) -> None:
    if value is None or value == "" or value == [] or value == {}:
        return
    if isinstance(value, dict):
        for key, item in value.items():
            _walk(item, f"{path}.{key}" if path else str(key), out)
    elif isinstance(value, list):
        for i, item in enumerate(value):
            _walk(item, f"{path}[{i}]", out)
    else:
        out.append(RawLine(path, _nfc(value)))


def mark_lines(lines: list[RawLine], needles: list[tuple[str, str, str | None]]
               ) -> tuple[list[list[Segment]], set[str]]:
    """Mark each needle (label, text, prefer) at its first match that overlaps no earlier mark,
    searching first the line that contains `prefer`, then all lines in order (case ignored)."""
    spans: list[list[tuple[int, int, str]]] = [[] for _ in lines]
    found = set()
    for label, text, prefer in needles:
        if not text:
            continue
        pattern = re.compile(re.escape(_nfc(text)), re.IGNORECASE)
        order = list(range(len(lines)))
        if prefer:
            wanted = re.compile(re.escape(_nfc(prefer)), re.IGNORECASE)
            first = next((i for i, line in enumerate(lines) if wanted.search(line.text)), None)
            if first is not None:
                order.remove(first)
                order.insert(0, first)
        for i in order:
            span = _free_match(pattern, lines[i].text, spans[i])
            if span is not None:
                spans[i].append((*span, label))
                found.add(label)
                break
    return [_segments(line.text, sorted(s)) for line, s in zip(lines, spans)], found


def _free_match(pattern: re.Pattern, text: str, taken: list[tuple[int, int, str]]) -> tuple[int, int] | None:
    pos = 0
    while (m := pattern.search(text, pos)) is not None:
        if all(m.end() <= a or m.start() >= b for a, b, _ in taken):
            return m.start(), m.end()
        pos = m.start() + 1
    return None


def _segments(text: str, spans: list[tuple[int, int, str]]) -> list[Segment]:
    out, pos = [], 0
    for start, end, label in spans:
        if start > pos:
            out.append(Segment(text[pos:start], None))
        out.append(Segment(text[start:end], label))
        pos = end
    if pos < len(text) or not out:
        out.append(Segment(text[pos:], None))
    return out
