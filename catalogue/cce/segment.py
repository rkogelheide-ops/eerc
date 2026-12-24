"""Split the OCR text of one CCE volume into raw entries, index lines and leftovers.

Layouts (seen in the files, see the design):

- 'end'     (1923–1945): an entry ends with its number ("… New York. 14110", or the number
            alone on the next line; ranges "14113-14115").
- 'bracket' (1907–1922): the header ends with "[5034"; claimant and registration follow,
            up to the next header (a title in capitals, or "——" for the same title again).
- 'mid'     (1906): as 'bracket', but the number is bare at the end of the header line.
- 'heading' (1946 published/unpublished): no numbers; composer headings in capitals; an
            entry ends with its registration number ("EU56952.").
- 'renewals' (1946 renewals): no entry numbers; keyed by the renewal number "R…".

'auto' picks 'bracket' when there are at least half as many "[n" candidates as end numbers.
Numbers form a chain: a number closes an entry only when it is a little above the last one
(page catchwords, registration numbers and stray digits do not fit). OCR digit errors in
bracket numbers ("[50386" for 5036, "[2386S" for 23868) are repaired when the repair fits.
"""

import re
from dataclasses import dataclass

WINDOW = 5          # a number counts when it is at most this far above the last one
_INDEX_HEADS = 5    # an index block has at least this many "INDEX" running heads
_PAGE_MAX = 400     # lines between two running heads of one block, at most


@dataclass(frozen=True)
class RawEntry:
    volume: str
    numbers: tuple[int, ...]
    text: str
    heading: str | None
    repeat_title: bool
    reg_key: str | None = None


_NOISE = [
    (re.compile(r"\b(\d) ?(?:ce|ec|e|ca|@|¢|«|c¢)\.?(?= )"), r"\1 c."),
    (re.compile(r"\b(\d) ?[¢@«]"), r"\1 c."),
    (re.compile(r"\bDee\."), "Dec."),
    (re.compile(r"\b(?:EH|EK|BE|KH|HE)(?= (?:pub|unp|for)\.| \d)"), "E"),
    (re.compile(r"\bmusie\b"), "music"),
    (re.compile(r"\bwards and\b"), "words and"),
    (re.compile(r"\bine\.(?=,|\s|$)"), "inc."),
    (re.compile(r"\binec\.(?=,|\s|$)"), "inc."),
    (re.compile(r"\bU\.+ ?8S?\."), "U. S."),
    (re.compile(r"\bU\. §\."), "U. S."),
]
_FURNITURE = re.compile(
    r"^(?:CATALOGUE OF COPYRIGHT ENTRIES|CATALOG OF COPYRIGHT ENTRIES|MUSICAL COMPOSITIONS|"
    r"pt\.\s*\S{1,4},?\s*[no0]\.\s*s\.?.*|INDEX)\s*$", re.I)
_BARE_NUMBER = re.compile(r"^\d{1,6}$")
_STRAY = re.compile(r"^[^\s;,.:]{0,12}$")


def clean_line(line: str) -> str:
    """The line with common OCR errors fixed and surrounding blanks removed."""
    line = line.strip()
    for pattern, repl in _NOISE:
        line = pattern.sub(repl, line)
    return line


def _join(lines: list[str]) -> str:
    """Lines joined with blanks; "mu-" + "sic" becomes "music"."""
    parts: list[str] = []
    for line in lines:
        if parts and parts[-1].endswith("-") and line[:1].islower():
            parts[-1] = parts[-1][:-1] + line
        else:
            parts.append(line)
    return " ".join(parts).strip()


def _split_index(raw_lines: list[str]) -> tuple[list[str], list[str]]:
    """Body and name index lines. An index block is a run of at least _INDEX_HEADS "INDEX"
    running heads at most a page apart; it ends one typical page after its last head. Some
    volumes have one block at the end, others one per monthly issue; a lone "INDEX" on a
    monthly title page is no block."""
    heads = [i for i, line in enumerate(raw_lines) if line.strip() == "INDEX"]
    blocks: list[list[int]] = []
    for h in heads:
        if blocks and h - blocks[-1][-1] <= _PAGE_MAX:
            blocks[-1].append(h)
        else:
            blocks.append([h])
    in_index = [False] * len(raw_lines)
    for block in blocks:
        if len(block) < _INDEX_HEADS:
            continue
        gaps = sorted(b - a for a, b in zip(block, block[1:]))
        end = min(len(raw_lines), block[-1] + gaps[len(gaps) // 2])
        for i in range(block[0], end):
            in_index[i] = True
    body = [ln for ln, idx in zip(raw_lines, in_index) if not idx]
    index = [ln.strip() for ln, idx in zip(raw_lines, in_index) if idx and ln.strip() and ln.strip() != "INDEX"]
    return body, index


def _body(raw_lines: list[str]) -> list[str]:
    lines = []
    for raw in raw_lines:
        line = clean_line(raw)
        if line and not _FURNITURE.match(line):
            lines.append(line)
    return lines


# --- number chains --------------------------------------------------------------------

_END = re.compile(r"(?:^|\s)(\d{1,6})(?:\s*-\s*(\d{1,6}))?\s*$")
_BRACKET = re.compile(r"\[\s*([0-9OSIlB]{1,7})(?:\s*,\s*([0-9OSIlB]{1,7}))*\s*$")
_BRACKET_ALL = re.compile(r"[0-9OSIlB]{1,7}")
_MID_BRACKET = re.compile(r"(?<=\S)\s+(\[\s*(?=[0-9OSIlB]*\d)[0-9OSIlB]{3,7})\s+(?=\S)")
_DIGIT_MAP = str.maketrans("OSIlB", "08118")


def _value(token: str) -> int | None:
    digits = token.translate(_DIGIT_MAP)
    return int(digits) if digits.isdigit() else None


def _repairs(token: str) -> list[int]:
    """Readings of a damaged number: as printed, and with one stray digit removed."""
    digits = token.translate(_DIGIT_MAP)
    if not digits.isdigit():
        return []
    return [int(digits)] + [int(digits[:i] + digits[i + 1:]) for i in range(len(digits)) if len(digits) > 1]


def _candidates(lines: list[str], layout: str) -> list[tuple[int, list[str]]]:
    """(line index, number tokens) of every line that may carry an entry number.

    A bare number right after a page number or a one- or two-letter line is a page
    catchword, not an entry number.
    """
    found = []
    for i, line in enumerate(lines):
        if layout in ("bracket", "mixed"):
            m = _BRACKET.search(line)
            if m:
                found.append((i, _BRACKET_ALL.findall(m.group(0))))
                continue
        if layout != "bracket":
            m = _END.search(line)
            if not m:
                continue
            if _BARE_NUMBER.match(line) and i > 0 and (_BARE_NUMBER.match(lines[i - 1]) or len(lines[i - 1]) <= 2):
                continue
            found.append((i, [t for t in m.groups() if t]))
    return found


def _numbers(tokens: list[str]) -> tuple[int, ...] | None:
    first = _value(tokens[0])
    if first is None:
        return None
    if len(tokens) == 2 and tokens[1].isdigit() and first < int(tokens[1]) <= first + 50:
        return tuple(range(first, int(tokens[1]) + 1))
    rest = [first] + [v for v in (_value(t) for t in tokens[1:]) if v is not None and first < v <= first + 50]
    return tuple(rest)


MAX_JUMP = 200      # a run of entry numbers breaks at a larger jump
MIN_RUN = 5         # shorter runs are noise (registration numbers, page numbers)


def _runs(chosen: list[int], items: list[tuple[int, tuple[int, ...]]]) -> list[int]:
    """The chosen items that sit in runs of at least MIN_RUN numbers without a big jump."""
    runs: list[list[int]] = []
    for k in chosen:
        if runs and items[k][1][0] - items[runs[-1][-1]][1][-1] <= MAX_JUMP:
            runs[-1].append(k)
        else:
            runs.append([k])
    return [k for run in runs if len(run) >= MIN_RUN for k in run]


def _chain(cands: list[tuple[int, list[str]]], layout: str) -> list[tuple[int, tuple[int, ...]]]:
    """The accepted (line index, numbers): the longest increasing run of candidate numbers.

    Numbers out of order (page numbers, registration numbers, OCR damage such as "[8158"
    among 3158) fall out. A damaged number left in a gap is repaired when one reading fits
    between its neighbours ("[50386" between 5035 and 5037 -> 5036).
    """
    items = [(pos, nums) for pos, tokens in cands if (nums := _numbers(tokens))]
    # longest strictly increasing subsequence on the first number, O(n log n)
    import bisect
    tails: list[int] = []
    tail_idx: list[int] = []
    prev = [-1] * len(items)
    for k, (_, nums) in enumerate(items):
        j = bisect.bisect_left(tails, nums[0])
        if j == len(tails):
            tails.append(nums[0]); tail_idx.append(k)
        else:
            tails[j] = nums[0]; tail_idx[j] = k
        prev[k] = tail_idx[j - 1] if j else -1
    chosen = []
    k = tail_idx[-1] if tail_idx else -1
    while k >= 0:
        chosen.append(k)
        k = prev[k]
    chosen.reverse()
    chosen = _runs(chosen, items)
    keep = set(chosen)
    # repair pass: damaged numbers between two chain members, one walk over the leftovers
    kept_pos = {items[k][0] for k in keep}
    left = [(pos, tokens) for pos, tokens in cands if pos not in kept_pos]
    result: list[tuple[int, tuple[int, ...]]] = []
    i = 0
    for a, b in zip(chosen, chosen[1:] + [None]):
        result.append(items[a])
        lo = items[a][1][-1]
        hi = items[b][1][0] if b is not None else lo + WINDOW + 1
        hi_pos = items[b][0] if b is not None else float("inf")
        while i < len(left) and left[i][0] <= items[a][0]:
            i += 1
        while i < len(left) and left[i][0] < hi_pos:
            fits = [v for v in _repairs(left[i][1][0]) if lo < v < hi] if hi - lo > 1 else []
            if fits:
                result.append((left[i][0], (fits[0],)))
                lo = fits[0]
            i += 1
    return result


def _fill(chain: list[tuple[int, tuple[int, ...]]], extra: list[tuple[int, list[str]]]
          ) -> list[tuple[int, tuple[int, ...]]]:
    """The bracket chain with its gaps filled by bare numbers that fit between two neighbours.

    A bracket "[n" is a safe entry number; a bare number at a line end can also be a page
    number or a year, so it only counts in place of a missing "[n" ("… [of Ue. 12253").
    """
    items = sorted((pos, nums) for pos, tokens in extra if (nums := _numbers(tokens)))
    out: list[tuple[int, tuple[int, ...]]] = []
    hi = chain[0][1][0]
    for pos, nums in reversed([it for it in items if it[0] < chain[0][0]]):   # before the first "[n"
        if hi - MAX_JUMP < nums[0] and nums[-1] < hi:
            out.insert(0, (pos, nums))
            hi = nums[0]
    i = 0
    for a, b in zip(chain, chain[1:] + [None]):
        out.append(a)
        lo, hi = a[1][-1], b[1][0] if b is not None else a[1][-1] + WINDOW + 1
        hi_pos = b[0] if b is not None else float("inf")
        while i < len(items) and items[i][0] <= a[0]:
            i += 1
        while i < len(items) and items[i][0] < hi_pos:
            pos, nums = items[i]
            if lo < nums[0] and nums[-1] < hi:
                out.append((pos, nums))
                lo = nums[-1]
            i += 1
    return out


# --- headings -------------------------------------------------------------------------

_HEADER_START = re.compile(
    r"^(?:—|-{2})|^[\"“‘']?[A-Z0-9][A-Z0-9’'\-]+(?:[ ,;:!?.]|$)|^[A-Z][a-z’']+ \((?:THE|A|AN|LA|LE|LES|DER|DIE|DAS|EL|IL|LO)\)")
_SHORT_CAPS = re.compile(r"^[A-Z]\.?$")
_SEE = re.compile(r"\bSee [A-Z(]")


def _starts_header(line: str, previous: str) -> bool:
    # a bare entry number or an opus continuation ("82, no. 3; piano.") is no header
    if (not _HEADER_START.match(line) or line.startswith("©") or _BARE_NUMBER.match(line)
            or re.match(r"^\d+,", line)):
        return False
    first = line.split()[0].strip("\"“‘',;:.")
    if _SHORT_CAPS.match(first) or first in ("E", "C", "N", "U", "S"):
        return False
    return previous.endswith((".", ")", "]", "?", "!"))


def _strip_repeat(text: str) -> tuple[str, bool]:
    m = re.match(r"^(?:—+|-{2,})\s*", text)
    return (text[m.end():], True) if m else (text, False)


def _strip_number(line: str, layout: str) -> str:
    if layout in ("bracket", "mixed"):
        line = _BRACKET.sub("", line)
    if layout != "bracket":
        line = _END.sub("", line)
    return line.rstrip()


# --- layouts --------------------------------------------------------------------------

def _end_entries(lines: list[str], volume: str) -> tuple[list[RawEntry], list[str]]:
    chain = _chain(_candidates(lines, "end"), "end")
    entries, start, heading = [], 0, None
    for pos, nums in chain:
        chunk = [ln for ln in lines[start:pos] if not _BARE_NUMBER.match(ln)]
        tail = _strip_number(lines[pos], "end")
        if tail:
            chunk.append(tail)
        while len(chunk) > 1 and _STRAY.match(chunk[0]):   # OCR debris such as "Lema", "La", "-"
            chunk.pop(0)
        text, repeat = _strip_repeat(_join(chunk))
        if text[:1].isupper():
            heading = text.split()[0]        # entries below that start lower-case drop this word
        entries.append(RawEntry(volume, nums, text, heading if text[:1].islower() else None, repeat))
        start = pos + 1
    return entries, lines[start:]


def _mid_entries(lines: list[str], volume: str, layout: str) -> tuple[list[RawEntry], list[str]]:
    """'bracket' and 'mid': header, number, then registration up to the next header."""
    marker_layout = layout if layout in ("bracket", "mixed") else "end"
    if layout == "mixed":
        chain = _chain(_candidates(lines, "bracket"), "bracket")
        chain = _fill(chain, _candidates(lines, "end")) if chain else _chain(_candidates(lines, "end"), "end")
    else:
        chain = _chain(_candidates(lines, marker_layout), marker_layout)
    if not chain:
        return [], lines

    def header_start(lo: int, hi: int, last: bool) -> int:
        """Index of the first (or last) header line in lines[lo:hi]."""
        hits = [j for j in range(lo + 1, hi + 1) if j < len(lines) and _starts_header(lines[j], lines[j - 1])]
        if not hits:
            return hi
        if last:
            return hits[-1]
        # skip cross references ("AIR WITH VARIATIONS. See Haydn (Franz Josef)") before the header
        return next((j for j in hits if not _SEE.search(" ".join(lines[j:hi]))), hits[0])

    starts = [header_start(-1 if chain[0][0] == 0 else max(0, chain[0][0] - 12) - 1, chain[0][0], True)]
    for (pos, _), (nxt, _) in zip(chain, chain[1:]):
        starts.append(header_start(pos, nxt, False))
    ends = starts[1:] + [len(lines)]
    entries = []
    for (pos, nums), s, e in zip(chain, starts, ends):
        s = max(0, min(s, pos))
        head = [ln for ln in lines[s:pos] if not _BARE_NUMBER.match(ln)]
        head.append(_strip_number(lines[pos], marker_layout))
        reg = [ln for ln in lines[pos + 1:e] if not _BARE_NUMBER.match(ln)]
        text, repeat = _strip_repeat(_join(head + reg))
        # no first-word grouping before 1923: an entry starting lower-case is a fragment
        entries.append(RawEntry(volume, nums, text, None, repeat))
    return entries, lines[:starts[0]]


_COMPOSER_HEADING = re.compile(r"^[A-Z][A-Z'’\-]+(?: [A-Z][A-Z'’\-]+)*, [A-Z][A-Z.'’\- ]+(?:, \d{4}-(?:\d{4})?)?\.?$")
_REG_KEY = re.compile(r"\b[EH]?[EHK]?([PUF])\s?(\d{3,6})\.?\s*$")


def _heading_entries(lines: list[str], volume: str) -> tuple[list[RawEntry], list[str]]:
    entries, buf, heading = [], [], None
    for line in lines:
        if _COMPOSER_HEADING.match(line) and not buf:
            heading = line.rstrip(".")
            continue
        buf.append(line)
        m = _REG_KEY.search(line)
        if m:
            text, _ = _strip_repeat(_join(buf))
            entries.append(RawEntry(volume, (), text, heading, False, f"E{m.group(1)}{m.group(2)}"))
            buf = []
    return entries, buf


_RENEWAL_KEY = re.compile(r"\bR\s?([0-9A-Za-z]{3,7});")


def _renewal_entries(lines: list[str], volume: str) -> tuple[list[RawEntry], list[str]]:
    entries, buf, key = [], [], None
    for line in lines:
        buf.append(line)
        if key is None:
            m = _RENEWAL_KEY.search(" ".join(buf))
            key = m.group(1) if m else None
        if key and re.search(r"\([A-Z]{1,4}\)", " ".join(buf)) and line.endswith("."):
            entries.append(RawEntry(volume, (), _join(buf), None, False, "R" + key))
            buf, key = [], None
    return entries, buf


def split_volume(text: str, volume: str, layout: str = "auto") -> tuple[list[RawEntry], list[str], list[str]]:
    """(entries, name index lines, unassigned lines) of one volume's OCR text."""
    body_raw, index = _split_index(text.splitlines())
    lines = _body(body_raw)
    if layout == "heading":
        entries, rest = _heading_entries(lines, volume)
    elif layout == "renewals":
        entries, rest = _renewal_entries(lines, volume)
    elif layout == "mid":
        entries, rest = _mid_entries(lines, volume, "mid")
    elif layout == "end":
        entries, rest = _end_entries(lines, volume)
    elif layout == "bracket":
        entries, rest = _mid_entries(_split_mid_brackets(lines), volume, "bracket")
    else:
        lines = _split_mid_brackets(lines)
        if layout == "after":                   # numbers after the header, "[" often lost in the OCR
            entries, rest = _mid_entries(lines, volume, "mixed")
        elif len(_candidates(lines, "bracket")) * 2 >= len(_candidates(lines, "end")):
            entries, rest = _mid_entries(lines, volume, "mixed")
        else:                                   # the binding that leaves fewer entries starting at "©"
            entries, rest = _end_entries(lines, volume)
            after, after_rest = _mid_entries(lines, volume, "mixed")
            if _misbound(after) * 2 < _misbound(entries):
                entries, rest = after, after_rest
    return entries, index, rest


def _split_mid_brackets(lines: list[str]) -> list[str]:
    """'SONG; by A. Smith. [5034 Oliver Ditson co.' -> header line ending at '[5034', rest on its own line."""
    out = []
    for line in lines:
        out += _MID_BRACKET.sub(lambda m: f" {m.group(1)}\n", line).split("\n")
    return out


def _misbound(entries: list[RawEntry]) -> int:
    """Entries whose text starts with the previous entry's registration: the number is bound wrongly."""
    return sum(e.text.lstrip(" |-.").startswith("©") for e in entries)
