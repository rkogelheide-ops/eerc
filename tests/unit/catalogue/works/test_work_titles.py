# Parsing a side title into work segments (catalogue.works.titles).

import pytest

from catalogue.works.clustering import local_work_key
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


# Quotation marks stay balanced (#290): a pair is dropped only when it encloses the whole text,
# a lone mark only at the start or end, where its partner was cut off.
QUOTED_TITLES = [
    # the four examples from #290
    ("Kriegsmarsch aus \"Rienzi\"", "dnb", "Kriegsmarsch aus \"Rienzi\""),
    ("Ouvertüre zu \"Ritter Blaubart\"", "dnb", "Ouvertüre zu \"Ritter Blaubart\""),
    ("It's anybody's spring. From \"Road to Utopia\"", "dnb", "It's anybody's spring. From \"Road to Utopia\""),
    ("Von der Puszta will ich träumen: Tango aus dem Tonfilm \"Der Blaufuchs\"", "dnb",
     "Von der Puszta will ich träumen: Tango aus dem Tonfilm \"Der Blaufuchs\""),
    # a leading quoted name, the subtitle cut off
    ("\"Les Sylphides\" ballet : part 4", "dnb", "\"Les Sylphides\" ballet"),
    ("Potpourri \"Die Fledermaus\" : 1. Teil", "dnb", "Potpourri \"Die Fledermaus\""),
    ("Brautchor aus der Oper \"Lohengrin\" / (R. Wagner)", "slub", "Brautchor aus der Oper \"Lohengrin\""),
    ("Den Lycka Jag Drömt Ur \"South Pacific\"", "discogs", "Den Lycka Jag Drömt Ur \"South Pacific\""),
    ("\"Hollywood hotel\": selection : part 1: intro.: Lady Luck", "dnb", "\"Hollywood hotel\": selection"),
    # cut inside a quoted span: the mark whose partner was cut off goes
    ("Medley : \"Hollywood hotel", "discogs", "Hollywood hotel"),
    ("Medley : Hollywood hotel\"", "discogs", "Hollywood hotel"),
    # a fully quoted text is still unquoted
    ("\"Rigoletto\"", "dnb", "Rigoletto"),
    ("„Rigoletto“.", "dnb", "Rigoletto"),
    # two quoted names
    ("GUILLAUME TELL : \"Barcarolle\" - \"Accours dans ma nacelle\"", "bnf",
     "\"Barcarolle\" - \"Accours dans ma nacelle\""),
    # typographic quotes, one family
    ("„Ein Abend Bei Paul Lincke“ Potpourri I. Teil", "discogs", "„Ein Abend Bei Paul Lincke“ Potpourri"),
    ("Große Fantasie Aus Der Oper „Rigoletto\"", "discogs", "Große Fantasie Aus Der Oper „Rigoletto\""),
    ("Answer To «Swiss Moonlight Lullaby»", "discogs", "Answer To «Swiss Moonlight Lullaby»"),
    # unpaired in the source, inside the text: left as the source wrote it
    ("Johnnie's Comin\" Home", "discogs", "Johnnie's Comin\" Home"),
    ("1\" Mouvement", "bnf", "1\" Mouvement"),
    # inch sign at the end
    ("Demonstration record 12\"", "discogs", "Demonstration record 12\""),
    # an inch sign does not count as a quotation mark
    ("10\" record of \"Rigoletto\"", "discogs", "10\" record of \"Rigoletto\""),
    ("\"Rienzi\" Ouvertüre 12\"", "discogs", "\"Rienzi\" Ouvertüre 12\""),
    # German guillemets, fully quoted
    ("»Rigoletto«", "dnb", "Rigoletto"),
]


def test_an_empty_pair_is_no_title():
    from catalogue.works.titles import _clean
    assert _clean('""') == ""
    assert _clean("„ “") == ""


@pytest.mark.parametrize("title,source,expected", QUOTED_TITLES, ids=[c[0][:30] for c in QUOTED_TITLES])
def test_quotes_stay_balanced(title, source, expected):
    [seg] = parse_title(title, source)
    assert seg.title == expected


def test_parent_and_title_of_quoted_pair():
    [seg] = parse_title("Duett aus \"Carmen\" : \"Ich seh' die Mutter dort\"", "dnb")
    assert (seg.title, seg.parent) == ("Duett aus \"Carmen\"", "Ich seh' die Mutter dort")


@pytest.mark.parametrize("title", ["\"Les Sylphides\" ballet", "Kriegsmarsch aus \"Rienzi\"",
                                   "„Ein Abend Bei Paul Lincke“ Potpourri"])
def test_quotes_do_not_change_the_local_work_key(title):
    bare = title.translate(str.maketrans("", "", "\"„“”«»"))
    assert local_work_key("verdi", title) == local_work_key("verdi", bare)
