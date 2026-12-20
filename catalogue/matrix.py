# catalogue/matrix.py - normalize matrix numbers of shellac recordings
#
# What is a matrix number?
#   When a recording was made, the sound was cut into a wax master, the
#   "matrix". Its number identifies the original recording, no matter on
#   which disc, in which country or under which catalogue number it was
#   issued later. That makes it the best key to link records from
#   different sources (SLUB, DNB, CHARM, Europeana, ...).
#
# The problem:
#   Sources write the same matrix differently:
#       "Cc 12009 I"   (SLUB)
#       "CC_12009-1"   (CHARM)
#       "Cc12009-1"    (elsewhere)
#   A computer compares strings character by character and sees three
#   different values. normalize_matrix() splits each raw value into its
#   parts and builds a key that is equal for all three spellings.
#
# Why not just remove spaces and lower-case everything?
#   Some characters carry meaning. Gramophone's letter suffixes ("460g",
#   "419 bf") encode e.g. the recording engineer; Fonotipia's prefix
#   ("xPh") encodes the disc size. Throwing them away would merge
#   DIFFERENT recordings, which is worse than missing a match. So the
#   rules depend on the label ("family"), and parts are kept, not dropped.
#
# The result is a MatrixKey:
#   prefix     letters before the number, upper-cased ("CC", "BE", "WAX");
#              Lindström size "x" and process signs are not part of it
#   number     the digits, with "½" if it is a half number ("312½")
#   suffix     letters after the number ("bf", "GR+", "RA")
#   take       which attempt of the recording (Roman or plain digit) as int
#   size_hint  disc size if the prefix encodes it (Fonotipia, Decca UK)
#   process    electrical-process sign, not part of the key: Lindström
#              (W, £, £W, P), Columbia and US Decca (W)
#   uncertain  True if no researched rule applied; such keys need review
#   key        the string used for matching: scope|prefix|number|suffix
#              (scope = family, or the label name for unknown labels)
#              (the take is NOT part of it: takes of one matrix belong
#              together, the take stays available as its own field)

import re
import unicodedata
from dataclasses import dataclass

# --- Label -> family ---------------------------------------------------------
#
# Several labels belong to one company and share its numbering rules.
# The first family whose word appears in the (lower-cased) label name wins.
# The order matters only if a label name could contain words of two
# families; none of the current words overlap.
FAMILIES = [
    ("fonotipia", ["fonotipia"]),
    ("pathe", ["pathé", "pathe"]),
    ("lindstrom", ["odeon", "parlophon", "beka", "lindström", "lindstrom"]),
    ("columbia", ["columbia"]),
    (
        "gramophone",
        [
            "gramophone", "grammophon", "g&t", "his master", "hmv",
            "electrola", "zonophon", "monarch",
            # Gramophone Co. labels in Italy and Spain (owner's decision of 2026-12-12, #104)
            "gramola", "grammofono", "voz de su amo", "voce del padrone",
        ],
    ),
    ("decca", ["decca"]),
]

# Version of the rules below. Stored with every normalised value; raising it
# makes the importer re-normalise (data model design, section 8).
# 7: Lindström-shaped values on any label read as Lindström (#104 part a).
# 8: Gramophone takes followed by "A" (#131); Gramophone catalogue-number shapes
#    are not matrices (catalogue.matrix_keys).
NORMALIZER_VERSION = "8"

# Families whose rules have been checked against real data. Values of any
# other label are still parsed with the same general pattern, but marked
# "uncertain" so that a person looks at matches built on them.
# "dg" (Deutsche Grammophon / Polydor after 1917) is chosen by value shape,
# not by label alone, see DG below.
KNOWN_FAMILIES = {name for name, _ in FAMILIES} | {"dg"}

# Labels whose values are checked against the DG series form first.
DG_LABEL_WORDS = ["grammophon", "polydor"]

# Fonotipia: the prefix tells the disc size (source: project briefing).
FONOTIPIA_SIZES = {"PH": "19cm", "XPH": "27cm", "XXPH": "30cm"}

# Decca UK 78rpm matrix series (source: Philip Stuart, "Decca Classical
# 1929-2009", 2009, chapter "Matrix numbers"). The "decca" label also carries
# US Decca, German Decca and LP-era values; only these series are researched,
# any other Decca value stays uncertain. Value = disc size where Stuart states
# it (12" = 30cm, 10" = 25cm), else None.
DECCA_SERIES = {
    # 1929-36, Chenil Galleries: MA/MB, export FMA/FMB, M replaced by G 9/1930
    "MA": "30cm", "MB": "25cm", "FMA": "30cm", "FMB": "25cm",
    "GA": "30cm", "GB": "25cm",
    "KA": None, "KB": None,                  # mobile unit 1931-33
    "TA": None, "TB": None,                  # Thames Street 1933-38
    "DTA": None, "DTB": None,                # Thames Street from July 1937
    "R": "25cm", "DR": "25cm", "AR": "30cm",  # Broadhurst Gardens 1937-59
    "FA": None, "FB": None, "SA": None, "SB": None,  # France 1930
    # post-war 12" sides: Switzerland, Italy, Holland, France, Vienna, Copenhagen
    "ARS": "30cm", "SAR": "30cm", "IAR": "30cm", "HAR": "30cm",
    "FAR": "30cm", "VAR": "30cm", "CAR": "30cm",
    "SDR": "25cm", "FDR": "25cm",
    # Maurice Rosengarten's account: MRY/MRZ 1948, MRA/MRB 1949-54
    "MRY": "30cm", "MRZ": "25cm", "MRA": None, "MRB": None,
}

# Families whose suffix letters are always upper case in the sources, so
# case differences are just spelling. For Gramophone the case may carry
# meaning (not researched yet), so it is kept as written.
UPPERCASE_SUFFIX_FAMILIES = {"pathe", "lindstrom", "columbia", "fonotipia"}

ROMAN_VALUES = {"I": 1, "V": 5, "X": 10}


def roman_to_int(text: str) -> int:
    """Value of a valid Roman numeral up to XXXIX (validated by REST)."""
    total = 0
    for i, ch in enumerate(text):
        value = ROMAN_VALUES[ch]
        following = ROMAN_VALUES[text[i + 1]] if i + 1 < len(text) else 0
        total += -value if value < following else value
    return total

# --- Regular expressions -----------------------------------------------------

# Marks found next to matrix numbers that are not part of them (literature
# report, section 2.15): Columbia's circled W and HMV's triangle (Western
# Electric process), country text.
NOT_MATRIX = re.compile(r"[ⓌΔ△▲]|\bmade\s+in\s+\w+|\b(?:austria|germany|england)\b", re.IGNORECASE)

# A dot between digits followed by exactly three digits is a thousands
# separator ("KI 10.367" = 10367); any other dot is a separator like a space
# ("WLX.487", "2EA.15889"; the dot in Lotz/Englund's "Be.8008" is padding).
THOUSANDS_DOT = re.compile(r"(?<=\d)\.(?=\d{3}(?!\d))")

# Deutsche Grammophon / Polydor after 1917: number, optional take marker
# ("½" or "1/2" = issued take, "-" = reserve take; a bare digit is
# unexplained), an engineer letter series of 2-4 capitals that also encodes
# the size, then optionally a studio digit. E.g. "6565 ½ GR 8", "02103 KK",
# "4380BKP". Source: Bauschke discography, Lehmann League (literature report,
# section 2.3). Lower-case suffixes ("1424bm") are not matched here.
# A bare digit counts as take marker only when separated by spaces
# ("1183 2 GS 9"); otherwise it belongs to the number ("02103 KK").
DG = re.compile(
    r"^(?P<number>\d+?)(?:\s*(?P<half>½|1/2)|\s+(?P<take>\d|-)(?=\s)|\s*(?P<dash>-))?"
    r"\s*(?P<series>[A-Z]{2,4})(?:\s*(?P<extra>\S+))?$"
)
# A four-letter series ending in a Roman numeral ("BTVI") may be a series
# plus a take written without a space; the split is not documented.
GLUED_ROMAN = re.compile(r"^[A-Z]{2}(?:II|IV|VI|IX|XI)$")

# "1/2" written after the digits means a half number: "312 1/2" and the
# glued form "3121/2" both mean 312½. The lazy \d+? makes "3121/2" split
# as "312" + "1/2" instead of "3121" + "/2".
HALF = re.compile(r"(\d+?)\s*1/2(?!\d)")

# Lindström electrical-process signs in front of the series (from 1926):
# W = Western Electric, £ = Lindström's own system, £W = both, P = new
# system from 1933 (Englund, "Carl Lindström and the Lindström labels in
# Scandinavia"; Englund/Lotz master file; Zwarg's GHT lists write them
# circled: Ⓦ Ⓛ Ⓟ). Letters W and P are also location codes (P = Paris,
# "Po 1821"), so a plain letter counts as a sign only before a size "x"
# ("WxxB", "PxxB") or the Berlin series Be/Bo ("WBe", "PBe"). "L" is left
# alone: it is also London. Ⓦ is removed earlier with NOT_MATRIX.
LINDSTROM_SIGN = re.compile(r"^(?:(?P<symbol>£W|£|Ⓛ|Ⓟ)\s*|(?P<letter>[WP])(?=[xX]|B[eEoO]))")
LINDSTROM_SIGN_NAMES = {"Ⓛ": "£", "Ⓟ": "P"}

# A value that looks like a Lindström matrix whatever the label says: optional process
# sign, the size code x/xx/xxx, a series A, B, Be or Bo (not followed by another letter,
# so Fonotipia "xPh" and "xBa" stay out), then a digit. The size code is specific to
# Lindström's Odeon/Parlophon/Beka master series (Englund/Lotz master file;
# Zwarg's lists, docs/catalogue-matrix-notes.md item 13), while Decca and others print
# plain "B 6993" without it, so the size code is what makes the shape safe.
LINDSTROM_SHAPE = re.compile(
    r"^(?:£W|£|W|P)?\s*x{1,3}(?:B[eo]|B|A)(?![a-z])\s*[-.]?\s*\d", re.IGNORECASE)

# Lindström "<matrix>-<take>-<dubbing mark>": mark 0, 00 or letter O/OO (Englund).
LINDSTROM_TAKE_DUB = re.compile(
    r"^(?P<head>.*?\d)\s*-\s*(?P<take>[1-9]\d?)\s*-\s*(?P<mark>0{1,2}|O{1,2})\s*$", re.IGNORECASE)

# The whole value: optional prefix, the number, then the rest.
#   prefix: letters, optionally after one digit ("2 ER") and with inner
#           hyphens ("C-WBX"), or a digit plus hyphen before the number
#           ("2-8169", Lindström).
MATRIX = re.compile(
    r"""^
    (?P<prefix>(?:\d[\s-]?)?[A-Za-z]+(?:-[A-Za-z]+)*|\d-(?=\d))?
    [\s_-]*
    (?P<number>\d+½?)
    (?P<rest>.*)
    $""",
    re.VERBOSE,
)

# The rest after the number: separators, letter suffix (with an optional
# "+", Pathé), then an optional take (upper-case Roman numeral or digits).
# The lazy suffix lets "brII" split into suffix "br" + take "II".
# Digit takes are at most two digits: a longer trailing number ("ET 20-6443",
# "40-11421") is part of a composite matrix, not a take, and such values are
# left unparsed (uncertain) rather than reduced to their first number.
# Roman takes must be well-formed numerals (I to XXXIX).
# Gramophone/EMI: a take followed by the letter "A" ("Cc 12849-IIIA", "OEA 18196-1A",
# "2EA 841-2A"). The letter's meaning is not researched; the take is the take, so the
# key is that of the plain take ("Cc 12849-3", dissertation table 11 row 18) and take_raw
# keeps the letter. 2,716 such values in the build-14 key dump, most of them raw keys
# before (#131, review in #186).
GRAMOPHONE_TAKE_LETTER = re.compile(
    r"^(?P<head>.*\d)\s*-\s*(?P<take>\d{1,2}|(?=[IVX])X{0,3}(?:IX|IV|V?I{0,3}))A$")

REST = re.compile(
    r"^[\s-]*(?P<suffix>[A-Za-z]*?\+?)[\s-]*"
    r"(?P<take>(?=[IVX])X{0,3}(?:IX|IV|V?I{0,3})|\d{1,2})?$"
)


@dataclass(frozen=True)
class MatrixKey:
    """A matrix number split into its parts. frozen=True: cannot be changed."""

    family: str
    raw: str
    # Namespace for the key: the family, or for unknown labels the cleaned
    # label name, so that different unknown labels never share numbers.
    scope: str = ""
    prefix: str = ""
    number: str = ""
    suffix: str = ""
    take: int | None = None
    take_raw: str = ""       # the take token as written ("II", "2", "½")
    extra: str = ""          # trailing part kept but not interpreted (DG studio digit, Pathé "+2")
    process: str = ""        # electrical-process sign ("W", "£", "£W", "P"), not part of the key
    size_hint: str | None = None
    uncertain: bool = False
    # The value is not a matrix number (e.g. the record's own catalogue number,
    # catalogue.matrix_keys): it gets no recording.
    not_matrix: bool = False

    @property
    def compact_raw(self) -> str:
        """The raw value without whitespace and dots ("T. M 52462" -> "TM52462"), case kept."""
        return "".join(unicodedata.normalize("NFC", self.raw).replace(".", " ").split())

    @property
    def key(self) -> str:
        """The string used to find equal recordings."""
        if not self.number:
            # Not parseable: fall back to the compact raw text within the label
            # scope. It joins only values written alike apart from spaces and dots
            # ("T. M 52462" = "T.M.52462"); a later rule that parses the value
            # moves its mentions to the parsed key (renormalize).
            return f"{self.scope}|raw:{self.compact_raw}"
        return f"{self.scope}|{self.prefix}|{self.number}|{self.suffix}"

    @property
    def linkable(self) -> bool:
        """Whether the value gets a recording: parsed, or an unparsed value with a digit
        ("", "-" or a title-like "A / B" are no matrix numbers). Elided or guessed
        values ("LX2[...]", "286??") are partial: on the raw key they would join
        unrelated sides, so they get none."""
        if self.not_matrix:
            return False
        if self.number:
            return True
        if any(mark in self.raw for mark in ("...", "…", "?")):
            return False
        return any(c.isdigit() for c in self.compact_raw)


def raw_label_scope(label: str | None) -> str:
    """The scope of a label known to no rule: its lower-cased text, spacing collapsed."""
    label_name = " ".join(unicodedata.normalize("NFC", label or "").casefold().split())
    return f"generic:{label_name}"


def matrix_family(label: str | None) -> str:
    """Return the rule family for a label name, "generic" if unknown."""
    name = unicodedata.normalize("NFC", label or "").casefold()
    for family, words in FAMILIES:
        if any(word in name for word in words):
            return family
    return "generic"


def normalize_matrix(label: str | None, raw: str, *, family: str | None = None,
                     scope: str | None = None) -> MatrixKey:
    """Split a raw matrix number into a MatrixKey (see top of file).

    family and scope override what the label words say (catalogue.matrix_keys passes the
    label registry's answer); the DG check below still looks at the label text."""
    if family is None:
        family = matrix_family(label)
    if scope is None:
        scope = family if family != "generic" else raw_label_scope(label)

    # Clean up spelling variants that never carry meaning:
    # NFC makes "é" one character however it was encoded; "_" (CHARM)
    # is just a separator; marks and country text are not the matrix.
    text = unicodedata.normalize("NFC", raw).replace("_", " ")
    text = NOT_MATRIX.sub(" ", text)
    text = THOUSANDS_DOT.sub("", text).replace(".", " ")
    text = " ".join(text.split())
    # Round brackets (Discogs) are just wrapping; square brackets mean the
    # cataloguer supplied the value, so it is parsed but flagged.
    bracketed = False
    if len(text) > 2 and text[0] == "(" and text[-1] == ")":
        text = text[1:-1].strip()
    elif len(text) > 2 and text[0] == "[" and text[-1] == "]":
        text = text[1:-1].strip()
        bracketed = True

    name = unicodedata.normalize("NFC", label or "").casefold()
    if any(word in name for word in DG_LABEL_WORDS):
        dg = DG.match(text)
        if dg:
            take_raw = "½" if dg.group("half") else (dg.group("take") or dg.group("dash") or "")
            extra = dg.group("extra") or ""
            # A bare digit as take marker, anything but one studio digit after
            # the series, and a glued Roman numeral are not explained by the sources.
            unexplained = (
                take_raw.isdigit()
                or (extra and not (len(extra) == 1 and extra.isdigit()))
                or GLUED_ROMAN.match(dg.group("series"))
            )
            number = dg.group("number")
            if take_raw == "½":
                # Bauschke/Lotz: issued take; Lehmann League: second take. Both
                # imply the same matrix, but the data disagree: where "886 ½ GS"
                # and "886 GS" meet, titles agree in only 65.0 % of 163 keys
                # (baseline 92.3 %; matrix_evidence.py, 2026-11-30). Conflict:
                # keep "½" in the number (no merge) and flag the value.
                number += "½"
                unexplained = True
            return MatrixKey(
                family="dg", raw=raw, scope="dg", number=number,
                suffix=dg.group("series"), take_raw=take_raw, extra=extra,
                uncertain=bool(unexplained) or bracketed,
            )

    # Gramophone Co.: "1/2" after the digits means a half number.
    text = HALF.sub(r"\1½", text)

    process = ""
    dub_mark = ""
    if family == "lindstrom":
        sign = LINDSTROM_SIGN.match(text)
        if sign:
            found = sign.group("symbol") or sign.group("letter")
            process = LINDSTROM_SIGN_NAMES.get(found, found)
            text = text[sign.end():]
        # Take plus dubbing mark ("XXB 6993-4-0"): Englund reads a trailing "-0" as
        # dubbing and "-00" as montage; the digit before it is the take (issue #104
        # test case). Letter O stands for zero. Only a take of 1-99 counts, so "-0-0"
        # is left unparsed. The mark goes into take_raw only.
        dubbed = LINDSTROM_TAKE_DUB.match(text)
        if dubbed:
            text = f"{dubbed.group('head')}-{dubbed.group('take')}"
            dub_mark = dubbed.group("mark").upper().replace("O", "0")

    take_letter = ""
    if family == "gramophone":
        lettered = GRAMOPHONE_TAKE_LETTER.match(text)
        if lettered:
            text, take_letter = f"{lettered.group('head')}-{lettered.group('take')}", "A"

    whole = MATRIX.match(text)
    rest = REST.match(whole.group("rest")) if whole else None
    if not (whole and rest):
        # Unknown pattern: keep the raw value, flag it for review.
        return MatrixKey(family=family, raw=raw, scope=scope, uncertain=True)

    prefix = re.sub(r"[\s-]", "", whole.group("prefix") or "").upper()
    suffix = rest.group("suffix")
    if family in UPPERCASE_SUFFIX_FAMILIES:
        suffix = suffix.upper()
    if family == "lindstrom":
        # Odeon "x"/"xx"/"xxx" before the location letter is a size code;
        # all sizes share one number sequence (Englund/Lotz master file:
        # xBe 1-3994, then Be 3995 on; GHT-O; Zwarg's lists).
        prefix = re.sub(r"^X{1,3}(?=[A-Z])", "", prefix)
    elif family == "gramophone" and re.match(r"^O(?=[A-Z])", prefix):
        # Letter O for the size digit 0 ("OA.037632" = 0A; WIT, DAHR write 0).
        # Empirical check: 452 keys, titles agree 96.7 % (baseline 93.1 %;
        # matrix_evidence.py, 2026-11-30).
        prefix = "0" + prefix[1:]
    elif family == "columbia" and prefix.startswith("W"):
        # W = Western Electric process (literature report 2.6), often missing
        # on labels ("L 2508" = "WL 2508"). Empirical: 3,967 keys, titles
        # agree 96.9 % (baseline 90.5 %). C (Columbia's own process) stays:
        # WAX/CAX agree in only 58.7 % of 46 keys (matrix_evidence.py).
        process, prefix = "W", prefix[1:]
    elif family == "decca" and prefix in ("W", "WL"):
        # Empirical (no readable source): US Decca "W73299" = "73299",
        # "WL 5215" = "L 5215"; 797 keys, titles agree 98.7 % (baseline 96.9 %).
        process, prefix = "W", prefix[1:]

    take_text = rest.group("take")
    take = None
    extra = ""
    roman_take = bool(take_text) and take_text.isalpha()
    if family == "pathe" and take_text and suffix.endswith("+"):
        # Pathé "53105GR+2": no source explains the digit after "+", so it
        # is kept as written instead of being read as a take.
        extra, take_text, roman_take = take_text, None, False
    if take_text:
        take = roman_to_int(take_text) if roman_take else int(take_text)
    if family == "lindstrom" and take_text in ("0", "00"):
        # Englund: "-0" = dubbing, "-00" = montage; kept only in take_raw.
        take = None
    if family == "decca" and prefix not in DECCA_SERIES and len(suffix) == 1:
        # Empirical: outside Stuart's UK series one trailing letter varies on
        # the same pressing ("73299" / "W73299A"); 5,793 keys, titles agree
        # 99.3 % (baseline 97.6 %; matrix_evidence.py, 2026-11-30). DAHR
        # (snippet only) calls it the US Decca take letter. Kept as take_raw,
        # a digit after it goes to extra.
        extra = take_text or ""
        take_text, take, roman_take = suffix, None, False
        suffix = ""

    uncertain = family not in KNOWN_FAMILIES or bracketed
    if family == "decca" and prefix not in DECCA_SERIES:
        uncertain = True
    # A lone upper-case "I", "V" or "X" after a plain number ("863 X")
    # could be a take or a suffix letter; without a prefix or suffix to
    # tell the era, flag it instead of guessing.
    if roman_take and not prefix and not suffix:
        uncertain = True
    # A suffix made only of I/V/X letters before a Roman take ("IIVX" read
    # as suffix "IIV" + take "X") means the split is a guess.
    if roman_take and suffix and set(suffix) <= set("IVX"):
        uncertain = True

    size_hint = None
    if family == "fonotipia":
        size_hint = FONOTIPIA_SIZES.get(prefix)
    elif family == "decca":
        size_hint = DECCA_SERIES.get(prefix)

    return MatrixKey(
        family=family,
        raw=raw,
        scope=scope,
        prefix=prefix,
        number=whole.group("number"),
        suffix=suffix,
        take=take,
        take_raw=f"{take_text}-{dub_mark}" if dub_mark else f"{take_text or ''}{take_letter}",
        extra=extra,
        process=process,
        size_hint=size_hint,
        uncertain=uncertain,
    )


def scope_free_key(matrix_key: str | None) -> str | None:
    """A recording's matrix key without its label scope ("lindstrom|KI|1067|" -> "KI|1067|").

    None for a raw (unparsed) key such as "decca|raw:SideABSWS551", for a key without a scope
    and for no key. The disc merge (catalogue.disc_merge.side_identities) and the disc page's
    side blocks compare sides on it."""
    if not matrix_key or "|" not in matrix_key:
        return None
    key = matrix_key.split("|", 1)[1]
    return None if key.startswith("raw:") else key
