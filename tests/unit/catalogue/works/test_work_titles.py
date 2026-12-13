# Parsing a side title into work segments (catalogue.works.titles).

import pytest

from catalogue.works.model import TitleSegment
from catalogue.works.titles import parse_title

CASES = [
    ("O mio babbino caro (Oh! My beloved daddy!)", "dnb",
     [TitleSegment(None, "O mio babbino caro", None, ("Oh! My beloved daddy!",), None, None, None)]),
    ("O mio babbino caro : aus \"Gianni Schicchi\"", "dnb",
     [TitleSegment(None, "O mio babbino caro", "Gianni Schicchi", (), None, None, None)]),
    ("Gianni Schicchi : O my beloved daddy (O mio babbino caro)", "discogs",
     [TitleSegment(None, "O my beloved daddy", "Gianni Schicchi", ("O mio babbino caro",), None, None, None)]),
    ("Vissi D'arte (Love And Music) / O Mio Babbino Caro (O My Beloved Daddy)", "discogs",
     [TitleSegment(0, "Vissi D'arte", None, ("Love And Music",), None, None, None),
      TitleSegment(1, "O Mio Babbino Caro", None, ("O My Beloved Daddy",), None, None, None)]),
    ("Ständchen = Serenade", "dnb",
     [TitleSegment(None, "Ständchen", None, ("Serenade",), None, None, None)]),
    ("Fantasie : aus \"Traviata\", II. Teil", "dnb",
     [TitleSegment(None, "Traviata", None, (), None, "fantasie", "II. Teil")]),
    ("Yours is my heart alone : fox trot", "dnb",
     [TitleSegment(None, "Yours is my heart alone", None, (), None, "fox trot", None)]),
    ("Impromptu Nr. 4, As-Dur, op. 90 : 1. Teil", "dnb",
     [TitleSegment(None, "Impromptu Nr. 4, As-Dur", None, (), "op. 90", None, "1. Teil")]),
    ("Eine nach der andern : aus der Neubearbeitung der Operette: \"Der Graf von Luxemburg\" / "
     "([Musik:] Franz Lehár; [Text: Günther Schwenn])", "slub",
     [TitleSegment(None, "Eine nach der andern", "Der Graf von Luxemburg", (), None, None, None)]),
]


@pytest.mark.parametrize("title,source,expected", CASES, ids=[c[0][:30] for c in CASES])
def test_parse_title(title, source, expected):
    assert parse_title(title, source) == expected


@pytest.mark.parametrize("title", ["", "   ", None])
def test_empty_title_gives_no_segment(title):
    assert parse_title(title, "dnb") == []


def test_dnb_slash_is_not_a_side_split():
    # DNB catalogues one side per record; a " / " there is part of the title.
    segments = parse_title("Wien / Berlin", "dnb")
    assert [s.side for s in segments] == [None]


# DNB writes a subtitle after " : " (MARC 245 $b), not "Work : Part" (sample check, Task 2).
DNB_SUBTITLES = [
    ("Linger awhile : fox-trot",
     TitleSegment(None, "Linger awhile", None, (), None, "fox-trot", None)),
    ("Es ist eine gar alte Weise : Volkslied a. d. Tonfilm \"Verlieb dich nicht am Bodensee\"",
     TitleSegment(None, "Es ist eine gar alte Weise", "Verlieb dich nicht am Bodensee", (), None, "volkslied", None)),
    ("È il sol dell'anima (Love is the sun which our life ever brightens) : \"Rigoletto\"",
     TitleSegment(None, "È il sol dell'anima", "Rigoletto", ("Love is the sun which our life ever brightens",),
                  None, None, None)),
    ("Serenade : Ständchen. Op. 17, no. 2",
     TitleSegment(None, "Serenade", None, ("Ständchen",), "Op. 17, no. 2", None, None)),
]


@pytest.mark.parametrize("title,expected", DNB_SUBTITLES, ids=[c[0][:30] for c in DNB_SUBTITLES])
def test_dnb_subtitle(title, expected):
    assert parse_title(title, "dnb") == [expected]


# Real DNB titles behind local duplicates in the #100 baseline (issue #105).
BASELINE_TITLES = [
    # opening quote missing: the parent must not be lost
    ("Ach wie so trügerisch : aus Rigoletto\"",
     TitleSegment(None, "Ach wie so trügerisch", "Rigoletto", (), None, None, None)),
    # a leading quoted title followed by a description; the part marker keeps the " : "
    ("\"Eine kleine Nachtmusik\". Serenade, G-Dur, Werk 525, für Violinen, Viola, Violoncello und Contrabaß : "
     "II. Teil, Romanze andante",
     TitleSegment(None, "Eine kleine Nachtmusik", None, ("Romanze andante",), None, None, "II. Teil")),
]


@pytest.mark.parametrize("title,expected", BASELINE_TITLES, ids=[c[0][:30] for c in BASELINE_TITLES])
def test_baseline_titles(title, expected):
    assert parse_title(title, "dnb") == [expected]


def test_unquoted_from_clause_without_closing_quote_keeps_no_parent():
    # "aus der Operette Wiener Blut" has no quote at all: too unsure to name a parent.
    [seg] = parse_title("Wiener Blut : aus der Operette Wiener Blut", "dnb")
    assert seg.parent is None


def test_koechel_number_without_dot():
    [seg] = parse_title("Serenade : Eine Kleine Nachtmusik K 525", "bnf")
    assert (seg.title, seg.parent, seg.catalogue_no) == ("Eine Kleine Nachtmusik", "Serenade", "K 525")


def test_sbn_joined_side_titles_are_split():
    # The SBN importer joins the side titles of a matrix-less disc with " / ".
    segments = parse_title("The Waltz in swing time / No regrets", "sbn")
    assert [s.title for s in segments] == ["The Waltz in swing time", "No regrets"]
