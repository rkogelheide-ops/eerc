# Parsing DNB credit lines (245 $c, 500 $a) into names and roles.

import json
import re

import pytest

from catalogue.importers import credit_text
from catalogue.importers.credit_text import parse_note, parse_responsibility, split_authors
from catalogue.roles import CATEGORIES, TERMS
from tests.catalogue_helpers import FIXTURES

SAMPLE = [json.loads(line) for line in
          (FIXTURES / "dnb_credit_sample.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]


def parsed(credits):
    return [(c.name_as_credited, c.role_category, c.role_term) for c in credits]


def parse(line):
    return (parse_responsibility if line["field"] == "245c" else parse_note)(line["text"])


@pytest.mark.parametrize("line", SAMPLE, ids=[f"{i + 1}:{line['idn']}" for i, line in enumerate(SAMPLE)])
def test_sample_parses_as_labelled(line):
    expected = [(c["name"], c["category"], c["term"]) for c in line["credits"]]
    credits = parse(line)
    assert parsed(credits) == expected
    assert all(c.source_text == line["text"] for c in credits)
    assert all(c.role_category in CATEGORIES for c in credits)
    assert all(c.role_term is None or c.role_term in TERMS for c in credits)


def test_responsibility_authors():
    assert parsed(parse_responsibility("Puccini - Giacosa - Illica")) == [
        ("Puccini", "author", None), ("Giacosa", "author", None), ("Illica", "author", None)]
    assert parsed(parse_responsibility("musique de P. Mascagni - paroles de Paul Milliet")) == [
        ("P. Mascagni", "composer", "composer"), ("Paul Milliet", "lyricist", "lyricist")]


def test_responsibility_keeps_role_word_and_source():
    [music, text] = parse_responsibility("Musik: Hans Meier, Text: Karl Kunz")
    assert (music.role, text.role) == ("Musik", "Text")
    assert music.source_text == "Musik: Hans Meier, Text: Karl Kunz"


@pytest.mark.parametrize("line,expected", [
    ("di Ruggiero Leoncavallo - scritta espressamente per il Grammofono", [("Ruggiero Leoncavallo", "author", None)]),
    ("hudba: B. Smetana - slova: K. Sabina",
     [("B. Smetana", "composer", "composer"), ("K. Sabina", "lyricist", "lyricist")]),
    ("slova J. Fifka, hudba Otto Stransky",
     [("J. Fifka", "lyricist", "lyricist"), ("Otto Stransky", "composer", "composer")]),
    ("Vincent Scotto, par. de H. Varna", [("Vincent Scotto", "author", None), ("H. Varna", "lyricist", "lyricist")]),
    ("Rudolf Friml, deutscher Text: Fritz Rotter",
     [("Rudolf Friml", "author", None), ("Fritz Rotter", "lyricist", "lyricist")]),
    ("Saint-Saëns, arrangé par H. Mouton", [("Saint-Saëns", "author", None), ("H. Mouton", "arranger", "arranger")]),
    ("J. S. Bach (1685-1750), arrangt Wilhelm Kempff",
     [("J. S. Bach", "author", None), ("Wilhelm Kempff", "arranger", "arranger")]),
    ("W. A. Mozart, avec cadenza d'Erika Rokyta", [("W. A. Mozart", "author", None), ("Erika Rokyta", "other", None)]),
    ("Mozart, cadenza by Reinicke", [("Mozart", "author", None), ("Reinicke", "other", None)]),
    ("Schubert, Transcribed by Wilhelmj", [("Schubert", "author", None), ("Wilhelmj", "arranger", "arranger")]),
    # The creator of a recording is no work credit: the line stays whole.
    ("George Gershwin, creiert von Erry-Merry", [("George Gershwin, creiert von Erry-Merry", "author", None)]),
])
def test_responsibility_role_words(line, expected):
    credits = parse_responsibility(line)
    assert parsed(credits) == expected
    assert all(c.source_text == line for c in credits)


@pytest.mark.parametrize("line", [
    "Mus. de R. Gilbert, adap. fr. de L. Besnard, lyrics de R. Dorin",
    "G. Rossini, F. Blanche, arrangement J. Tritsch",
    "frei nach Grimm, dramatisch bearbeitet von Otto Wollmann, Kompositionen: Lilly Dürre",
])
def test_responsibility_keeps_line_whole_when_a_phrase_sticks_to_a_name(line):
    # A split that leaves an unread phrase glued to a name is worse than the whole line.
    assert parsed(parse_responsibility(line)) == [(line, "author", None)]


@pytest.mark.parametrize("line,expected", [
    ("text Jarka Mottl, hudba P. K. Logan",
     [("Jarka Mottl", "lyricist", "lyricist"), ("P. K. Logan", "composer", "composer")]),
])
def test_responsibility_czech_text_without_colon(line, expected):
    credits = parse_responsibility(line)
    assert parsed(credits) == expected
    assert all(c.source_text == line for c in credits)


@pytest.mark.parametrize("text", ["In Italian w. orch.", "Sung in original key", "Sopr. u.Ten. in ital. m. Orch."])
def test_note_attribute_only(text):
    assert parse_note(text) == []


def test_note_conductor_with_unnamed_orchestra():
    assert parsed(parse_note("Orchestra conducted by Walter Goehr")) == [("Walter Goehr", "conductor", "conductor")]


def test_note_name_with_accompaniment():
    [credit] = parse_note("Walter Goehr mit Orchester")
    assert (credit.name_as_credited, credit.role_category, credit.role_term) == ("Walter Goehr", "performer", None)
    assert credit.source_text == "Walter Goehr mit Orchester"


def test_note_named_ensemble():
    text = "Gré Brouwenstijn (sopr.). The Radio Philharmonic Orchestra (Hilversum). Cond.: Paul van Kempen"
    assert parsed(parse_note(text)) == [
        ("Gré Brouwenstijn", "vocal", "soprano"),
        ("The Radio Philharmonic Orchestra (Hilversum)", "ensemble", None),
        ("Paul van Kempen", "conductor", "conductor")]


def test_note_role_word_as_written():
    [singer, conductor] = parse_note("Beniamino Gigli, Tenor. Dir.: W. Goehr")
    assert (singer.role, conductor.role) == ("Tenor", "Dir.")


def test_year_filter_per_segment():
    assert parsed(parse_note("Gré Brouwenstijn (sopr.). Aufgenommen 1951")) == [
        ("Gré Brouwenstijn", "vocal", "soprano")]
    assert parse_note("Aufgenommen 1951") == []
    assert parse_note("Erschienen 1929") == []
    # Years inside parentheses describe the person or the instrument, not the recording.
    assert parsed(parse_note("Conchita Supervia, mezzo-soprano (1895-1936), with orchestra")) == [
        ("Conchita Supervia", "vocal", "mezzo-soprano")]


def test_unreadable_segment_kept():
    credits = parse_note("Berl. Philharm. Orchester. Conférence: Paul Nikolaus")
    unreadable = [c for c in credits if "Paul Nikolaus" in c.name_as_credited]
    assert len(unreadable) == 1
    assert unreadable[0].role_category == "performer" and unreadable[0].role_term is None


def test_split_authors():
    assert split_authors("Glazer - Alstone") == ["Glazer", "Alstone"]
    assert split_authors("Fowler-Freeman-Stone") == ["Fowler", "Freeman", "Stone"]
    assert split_authors("Seidler-Winkler") == ["Seidler-Winkler"]
    assert split_authors("Jean-Pierre Rampal & A. Seidler-Winkler") == ["Jean-Pierre Rampal", "A. Seidler-Winkler"]
    assert split_authors("Akst, Lewis and Young u. Mills") == ["Akst", "Lewis", "Young", "Mills"]
    assert split_authors("Johann Strauss, Jr.") == ["Johann Strauss, Jr."]
    assert split_authors("Lehár, Franz") == ["Lehár, Franz"]
    assert split_authors("Grolimund, Robert Braun") == ["Grolimund", "Robert Braun"]
    assert split_authors("Richard Rodgers, Oscar Hammerstein II") == ["Richard Rodgers", "Oscar Hammerstein II"]


def test_trailing_role_does_not_contradict_own_role():
    text = "Kammersänger C. Richard Tauber und Dajos Béla, Violine, am Ibachflügel: Mischa Spoliansky"
    assert parsed(parse_note(text)) == [
        ("C. Richard Tauber", "vocal", "voice"), ("Dajos Béla", "instrumental", "violin"),
        ("Mischa Spoliansky", "instrumental", "piano")]


def test_own_unnamed_band_is_accompaniment():
    assert parsed(parse_note("Paul Godwin mit seinem Jazz-Symphonikern")) == [("Paul Godwin", "performer", None)]


@pytest.mark.parametrize("text", ["", ".", "()", ":", "(1900)"])
def test_no_credit_without_letters(text):
    assert parse_note(text) == [] and parse_responsibility(text) == []


def test_place_after_unnamed_orchestra_is_no_person():
    assert parse_note("Orchester, Berlin") == []


# ---------------------------------------------------------------- review fixes

@pytest.mark.parametrize("text,expected", [
    ("Barrientos, Gordon, Hackett, Stracciari",
     [("Barrientos", "performer", None), ("Gordon", "performer", None), ("Hackett", "performer", None),
      ("Stracciari", "performer", None)]),
    ("Cortot (Klavier), Thibaud (Violine), Cortet (Flöte)",
     [("Cortot", "instrumental", "piano"), ("Thibaud", "instrumental", "violin"),
      ("Cortet", "instrumental", "flute")]),
    ("Knud Pheiffer med Bruno Henriksens Rytme-Ensemble",
     [("Knud Pheiffer", "performer", None), ("Bruno Henriksens Rytme-Ensemble", "ensemble", None)]),
    ("Pippo Barzizza e la sua orchestra", [("Pippo Barzizza", "performer", None)]),
    ("Exécuté par le New Yorker Band", [("New Yorker Band", "ensemble", None)]),
    ("Frieda Hempel und Herm. Jadlowker mit Orchesterbegleitung",
     [("Frieda Hempel", "performer", None), ("Herm. Jadlowker", "performer", None)]),
    ("Capt. Glenn Miller and the 418 th AAF Band", None),
    ("Bayr. Oberlandler-Orchester Alois Kneitlinger mit Chorgesang",
     [("Bayr. Oberlandler-Orchester Alois Kneitlinger", "ensemble", None)]),
    ("Interprété par Mr. Ch. Friant, Ténor de l'Opéra-Comique", [("Ch. Friant", "vocal", "tenor")]),
    ("Jos. Alex mit seinen Solisten mit Gesang", [("Jos. Alex", "performer", None)]),
    ("In Spanish with orch.", []), ("In Russian with orch.", []), ("In Latin with strin quintet & organ", []),
    ("Tenor in Danish with piano", []), ("German. Cither", []), ("Novelty and xylophone", []),
    ("Orchestral", []), ("Swing", []),
    ("Richard Tauber. Acomp. Orq. Direc. Mtro. Franz Lehar",
     [("Richard Tauber", "performer", None), ("Franz Lehar", "conductor", "conductor")]),
    ("Elisabeth Rethberg - sop. & Ezio Pinza - bass",
     [("Elisabeth Rethberg", "vocal", "soprano"), ("Ezio Pinza", "vocal", "bass")]),
    ("Par Richard Tauber, ténor. Accompagnement d'orchestre", [("Richard Tauber", "vocal", "tenor")]),
    ("Horst Schimmelpfennig, Wurlitzer Orgel", [("Horst Schimmelpfennig", "instrumental", "organ")]),
    ("Gespielt von Arnold Müller", [("Arnold Müller", "performer", None)]),
    ("Gespielt vom Anker-Orchester", [("Anker-Orchester", "ensemble", None)]),
    ("Hans Albers mit Orchesterbegleitung. Leitg.: Theo Mackeben",
     [("Hans Albers", "performer", None), ("Theo Mackeben", "conductor", "conductor")]),
    ("Das Winterthurer Streichquartett: Peter Rybar, Clemens Dahinden",
     [("Das Winterthurer Streichquartett", "ensemble", None), ("Peter Rybar", "performer", None),
      ("Clemens Dahinden", "performer", None)]),
])
def test_review_note_cases(text, expected):
    credits = parse_note(text)
    if expected is None:  # not split at "Capt.": the name stays whole, in one credit or the other
        assert any("Glenn Miller" in c.name_as_credited for c in credits)
        assert not any(c.name_as_credited in ("Capt", "Capt.") for c in credits)
        return
    assert parsed(credits) == expected


@pytest.mark.parametrize("text,expected", [
    ("Musik: Rob. Stolz. Text: Rob. Gilbert - A. Robinson",
     [("Rob. Stolz", "composer", "composer"), ("Rob. Gilbert", "lyricist", "lyricist"),
      ("A. Robinson", "author", None)]),
    ("av Sten Axelson, Paddock", [("Sten Axelson", "author", None), ("Paddock", "author", None)]),
    ("C. Krebs - arrangiert von Schmidt, Köln",
     [("C. Krebs", "author", None), ("Schmidt", "arranger", "arranger")]),
    ("Arr. Krenger", [("Krenger", "arranger", "arranger")]),
    ("R. de León y M. L. Quiroga", [("R. de León", "author", None), ("M. L. Quiroga", "author", None)]),
    ("M. Villar y Jimenez", [("M. Villar y Jimenez", "author", None)]),
    ("1) F. Doelle, 2) G. Enders, 3) H. Mortensen",
     [("F. Doelle", "author", None), ("G. Enders", "author", None), ("H. Mortensen", "author", None)]),
    ("Mus. de Léo Delibes - Liv. de Gondinet et Ph. Gille",
     [("Léo Delibes", "composer", "composer"), ("Gondinet", "lyricist", "lyricist"),
      ("Ph. Gille", "lyricist", "lyricist")]),
])
def test_review_responsibility_cases(text, expected):
    assert parsed(parse_responsibility(text)) == expected


@pytest.mark.parametrize("raw,category,term", [
    ("Tenor-Saxophon", "instrumental", "saxophone"), ("baryton", "vocal", "baritone"),
    ("violoncello", "instrumental", "cello"), ("mezzo-soprano", "vocal", "mezzo-soprano"),
])
def test_roles_map_free_text_role_words(raw, category, term):
    from catalogue.roles import role_category, role_term
    assert (role_category(raw), role_term(raw)) == (category, term)


HELDOUT = [tuple(line.split("\t", 1)) for line in
           (FIXTURES / "dnb_credit_heldout.txt").read_text(encoding="utf-8").splitlines() if "\t" in line]
# Lines whose source itself is garbled; the parser keeps them whole.
KNOWN_SOURCE_TYPOS = {"fscar Rabin and his Band (at the Hammersmith Palais de Danse). Vocal chorus by Beryl Davis"}
_ENUMERATOR = re.compile(r"^(?:\d{1,2}|[a-z])\)|^\d{1,2}\.\s")
# A name never starts with a role phrase: "Text Ralph Benatzky", "Gepfiffen von X", "by de ...".
_ROLE_START = re.compile(r"(?i)^(?:text|musik|worte|words|gepfiffen|gesungen|gespielt|by|vocalists?:|des)\s")


def _abbreviation_fragment(name: str, text: str) -> bool:
    """"Herm" from "Herm. Jadlowker": a short word the line writes with a period."""
    if " " in name:
        return False
    word = name.rstrip(".")
    return word.isalpha() and len(word) <= 5 and (
        name.endswith(".") or re.search(rf"(?<!\w){re.escape(word)}\.\s+\S", text) is not None)


@pytest.mark.parametrize("field,text", HELDOUT, ids=[f"{i + 1}" for i in range(len(HELDOUT))])
def test_heldout_invariants(field, text):
    credits = (parse_responsibility if field == "245c" else parse_note)(text)
    for c in credits:
        name = c.name_as_credited
        assert not _abbreviation_fragment(name, text), name
        first = name.split()[0]
        # An ensemble may start with a lowercase word as written ("membres de l'orch.", "banda del ...").
        assert c.role_category == "ensemble" or not (first[:1].islower() and first not in credit_text._PARTICLES
                    and not re.match(r"[dl]'[A-Z]", first) and text not in KNOWN_SOURCE_TYPOS), name
        assert not name.startswith(("&", "In ", "Par ")), name
        assert c.role_category == "ensemble" or not _ENUMERATOR.match(name), name  # "1. Grenadier-Regt."
        last = name.split()[-1]
        assert not (len(last) == 1 and last.isalpha()) and last not in ("u.", "v.", "d."), name
        assert not _ROLE_START.match(name), name
        assert c.source_text == text
    assert credit_text.uncovered_words(text, credits, field) == set()


# ---------------------------------------------------------------- fix round 2

@pytest.mark.parametrize("text,expected", [
    ("Musik u. Text Ralph Benatzky",
     [("Ralph Benatzky", "composer", "composer"), ("Ralph Benatzky", "lyricist", "lyricist")]),
    ("Text u. Musik: Hans Lang",
     [("Hans Lang", "composer", "composer"), ("Hans Lang", "lyricist", "lyricist")]),
    ("Musik von Heinr. Strecker, Text v. Alf. Steinberg-Frank",
     [("Heinr. Strecker", "composer", "composer"), ("Alf. Steinberg-Frank", "lyricist", "lyricist")]),
    ("1. Akst, 2. Vallee", [("Akst", "author", None), ("Vallee", "author", None)]),
])
def test_round2_responsibility(text, expected):
    assert parsed(parse_responsibility(text)) == expected


@pytest.mark.parametrize("text,expected", [
    ("Benny Goodman & his Orch. (vocalist: Peggy Lee)",
     [("Benny Goodman", "performer", None), ("Peggy Lee", "vocal", "voice")]),
    ("Artie Shaw and his Gramercy Five (Artie Shaw, clarinet; Hank Jones, piano; Tal Farlow, guitar)",
     [("Artie Shaw", "performer", None), ("Artie Shaw", "instrumental", "clarinet"),
      ("Hank Jones", "instrumental", "piano"), ("Tal Farlow", "instrumental", "guitar")]),
    ("Harry Davidson and his Orchestra (introduced by Patric Curwen)",
     [("Harry Davidson", "performer", None), ("Patric Curwen", "performer", None)]),
    ("Gepfiffen von Guido Gialdini", [("Guido Gialdini", "performer", None)]),
    ("I. von Raatz-Brockmann, Bariton mit Begleitung des Kammervirtuosen Carl Stabernack",
     [("I. von Raatz-Brockmann", "vocal", "baritone"), ("Carl Stabernack", "accompanist", None)]),
    ("Bob Crosby and his Orchestra. (Bass solo: Bob Haggard - drum solo: Ray Bauduc)",
     [("Bob Crosby", "performer", None), ("Bob Haggard", "instrumental", "double-bass"), ("Ray Bauduc", "instrumental", "drums")]),
    ("Tommy Dorsey and his Orchestra (trumpet chorus by Ziggy Elman)",
     [("Tommy Dorsey", "performer", None), ("Ziggy Elman", "instrumental", "trumpet")]),
    ("Meisterjodlerin Ady Rothmayer", [("Ady Rothmayer", "performer", None)]),
    ("Obermusikermeister A. Becker", [("A. Becker", "conductor", "conductor")]),
    ("Par M. Richard Tauber, ténor", [("Richard Tauber", "vocal", "tenor")]),
    ("Kapelle Peuppus, Dirigent M. Fischer, München",
     [("Kapelle Peuppus", "ensemble", None), ("M. Fischer", "conductor", "conductor")]),
    ("Allemand", []), ("Schwedisch gesungen", []), ("Kirchenglocken", []),
])
def test_round2_notes(text, expected):
    assert parsed(parse_note(text)) == expected


# ---------------------------------------------------------------- fix round 3

@pytest.mark.parametrize("text,expected", [
    ("Benny Goodman and his Orchestra. Piano: Guarneri. Guitar: Bryan. Bass: Bernstein. Drums: Tough",
     [("Benny Goodman", "performer", None), ("Guarneri", "instrumental", "piano"),
      ("Bryan", "instrumental", "guitar"), ("Bernstein", "instrumental", "double-bass"),
      ("Tough", "instrumental", "drums")]),
    ("Sir Thomas Beecham conducting the London Philharmonic Orchestra",
     [("Thomas Beecham", "conductor", "conductor"), ("London Philharmonic Orchestra", "ensemble", None)]),
    ("Staatsschauspielerin Hermine Körner", [("Hermine Körner", "performer", None)]),
    ("Sonja Schöner, Komische Oper Berlin", [("Sonja Schöner", "performer", None)]),
    ("German. Comic w. orch.", []),
    ("Max Hansen [Veröff. Sept. 1928]", [("Max Hansen", "performer", None)]),
    ("S. Ogliari mit seinen Solisten", [("S. Ogliari", "performer", None)]),
    ("Kammersänger P. Baust, m. Orch. u. Leitung v. Kapellmeister Fr. Loschelder v. Stadttheater, Basel",
     [("P. Baust", "vocal", "voice"), ("Fr. Loschelder", "conductor", "conductor")]),
    ("Orchester mit großen Kirchenglocken", []),
])
def test_round3_notes(text, expected):
    assert parsed(parse_note(text)) == expected


def test_round3_fallback_keeps_every_name():
    text = ("Gespielt von der I. Bayr. Schützenkapelle unt. persönl. Leitg. ihres Kapellm. Ad. Eichinger, "
            "Fürth i. B.")
    credits = parse_note(text)
    assert credit_text.uncovered_words(text, credits) == set()
    assert any("Eichinger" in c.name_as_credited for c in credits)
    assert any("Schützenkapelle" in c.name_as_credited for c in credits)


@pytest.mark.parametrize("text,expected", [
    ("Claudio Monteverdi - arr. for 5 mixed voices by Nadia Boulanger",
     [("Claudio Monteverdi", "author", None), ("Nadia Boulanger", "arranger", "arranger")]),
    ("Karl Loewe. Th. Fontane", [("Karl Loewe", "author", None), ("Th. Fontane", "author", None)]),
    ("[a] Musik: Paul Lincke, Text: Otto Wellmann",
     [("Paul Lincke", "composer", "composer"), ("Otto Wellmann", "lyricist", "lyricist")]),
    ("comp. Hans Meier", [("Hans Meier", "composer", "composer")]),
])
def test_round3_responsibility(text, expected):
    assert parsed(parse_responsibility(text)) == expected


# ---------------------------------------------------------------- fix round 4

@pytest.mark.parametrize("text", [
    "German. Yodle song", "Folk song. Jewish", "German. Chorus w. Yodle", "Klavierensemble",
    "Konkanim goan folk song", "Comedienne in English with orch.", "Chant duo", "Orchester mit Glockengeläute",
    "Operas", "Jazz-Orch. m. Ref. Ges.",
])
def test_round4_descriptor_names_nobody(text):
    """A segment that only describes the piece or its sound gives no credit, not even a whole-sentence one."""
    assert parse_note(text) == []
    assert credit_text.uncovered_words(text, []) == set()


@pytest.mark.parametrize("text,expected", [
    ("Blas-Orchester mit Gesangsquartett. Dirigent: Carl Woitschach",
     [("Carl Woitschach", "conductor", "conductor")]),
    ("Fox Trot. Vocal chorus by Louis Jordan", [("Louis Jordan", "vocal", "voice")]),
    ("Yves Tinayre, accomp. d'orchestre et orgue sous la direction d'Alex. Cellier",
     [("Yves Tinayre", "performer", None), ("Alex. Cellier", "conductor", "conductor")]),
    # A lone name as the subject, in a list or after "with" a named group still counts.
    ("Weiss-Ferdl", [("Weiss-Ferdl", "performer", None)]),
    ("Semprini with orchestra", [("Semprini", "performer", None)]),
    ("Ugolini mit seinen Solisten", [("Ugolini", "performer", None)]),
    ("Paul Morgan am Klavier", [("Paul Morgan", "instrumental", "piano")]),
    ("Vera Lynn accompanied by her own orchestra", [("Vera Lynn", "performer", None)]),
])
def test_round4_notes(text, expected):
    assert parsed(parse_note(text)) == expected


@pytest.mark.parametrize("text,name", [
    ("Schuricke-Terzett mit kleinem Orchester M. Tevelian", "Tevelian"),  # an initial: a person
    ("Die drei Boswell-Sisters mit Klavierbelgeitung", "Boswell-Sisters"),  # a named subject
])
def test_round4_with_rule_keeps_names(text, name):
    credits = parse_note(text)
    assert any(name in c.name_as_credited for c in credits)
    assert credit_text.uncovered_words(text, credits) == set()


# ---------------------------------------------------------------- fix round 5

@pytest.mark.parametrize("text,name", [
    ("Orchestra with Crosby", "Crosby"), ("Orchestra with Bryan", "Bryan"), ("Chorus with Sinatra", "Sinatra"),
    ("Chorus w. Bryan", "Bryan"), ("Orchester mit Huber", "Huber"), ("Orchester mit Tauber", "Tauber"),
    ("Chor mit Rothmayer", "Rothmayer"), ("Orchester mit Hubers", "Hubers"),
    ("Orchester mit Glockengeläute und Tauber", "Tauber"),
])
def test_round5_person_after_with_survives(text, name):
    """Only a genre or sound noun after "with" is a descriptor; a surname there stays (at least kept whole)."""
    credits = parse_note(text)
    assert any(name in c.name_as_credited for c in credits)
    assert credit_text.uncovered_words(text, credits) == set()


@pytest.mark.parametrize("label", ["Piano: ", "Sopran: ", "Dirigent: ", "Vocal chorus by "])
@pytest.mark.parametrize("surname", ["Huber", "Bryan", "Crosby", "March", "Bell", "Carol", "Song", "Waltz", "Air",
                                     "Melody", "Polka"])
def test_round5_role_slot_names_someone(label, surname):
    assert [c.name_as_credited for c in parse_note(label + surname)] == [surname]


@pytest.mark.parametrize("text,expected", [
    ("Chant duo Kark und Huber", [("Kark", "performer", None), ("Huber", "performer", None)]),
    ("Okarina-Duo Kerschbaumer und Scheimbauer",
     [("Kerschbaumer", "performer", None), ("Scheimbauer", "performer", None)]),
    ("Aksel Schiøtz. Piano: Herm. D. Koppel",
     [("Aksel Schiøtz", "performer", None), ("Herm. D. Koppel", "instrumental", "piano")]),
    ("Wilhelm Lang, Bass, mit Orchesterbegleitung. Dir.: Kapellmeister Siegfr. Mitlacher",
     [("Wilhelm Lang", "vocal", "bass"), ("Siegfr. Mitlacher", "conductor", "conductor")]),
    ("Adolf Steimel mit seinem Tanz-Orchester und Gesang:Herta Berlo",
     [("Adolf Steimel", "performer", None), ("Herta Berlo", "vocal", "voice")]),
    ("Harry Steier mit Chor und Orchester unt. Ltg. v. Kapellmstr. O. Dobrindt",
     [("Harry Steier", "performer", None), ("O. Dobrindt", "conductor", "conductor")]),
    ("Apollo Granforte - bar. Hilda Monti - sop.",
     [("Apollo Granforte", "vocal", "baritone"), ("Hilda Monti", "vocal", "soprano")]),
    ("M. Sheridan - soprano & A. Pertile - tenor",
     [("M. Sheridan", "vocal", "soprano"), ("A. Pertile", "vocal", "tenor")]),
    ("Slow-fox", []), ("Ges. u. Instr.", []), ("Chant, acc. orchestre", []), ("Orchestre d'Accordéons", []),
    ("Victor Cornelius, Klavier, mit kleiner Rhythmusgruppe", [("Victor Cornelius", "instrumental", "piano")]),
])
def test_round5_notes(text, expected):
    assert parsed(parse_note(text)) == expected


def test_round5_lone_word_after_person_with_role_is_not_a_person():
    text = "Fritz Vogelstrom, Tenor, Großherzogl. Badischer Hofopernsänger, Mannheim"
    credits = parse_note(text)
    assert "Mannheim" not in [c.name_as_credited for c in credits]
    assert credit_text.uncovered_words(text, credits) == set()


@pytest.mark.parametrize("text,expected", [
    ("V. Scotto", [("V. Scotto", "author", None)]),
    ("Moar, jr.", [("Moar, jr.", "author", None)]),
    ("von Pressel", [("Pressel", "author", None)]),
])
def test_round5_responsibility(text, expected):
    assert parsed(parse_responsibility(text)) == expected


@pytest.mark.parametrize("text,credits,lost", [
    ("M. Sheridan - soprano", ["Sheridan"], {"M."}),
    ("Bob Cats. I. Fazola, clar", ["Bob Cats", "Fazola"], {"I."}),
    ("Chanté par M. Lestelly", ["Lestelly"], set()),  # Monsieur in a French note
])
def test_round5_coverage_counts_initials(text, credits, lost):
    from catalogue.importers.model import PersonCredit
    assert credit_text.uncovered_words(text, [PersonCredit(n) for n in credits]) == lost


def test_responsibility_par_de_without_period():
    assert parsed(parse_responsibility("mus. de V. Alix, par de Roger Vaysse")) == [
        ("V. Alix", "composer", "composer"), ("Roger Vaysse", "lyricist", "lyricist")]


def test_responsibility_keeps_line_whole_when_a_by_phrase_sticks_to_a_name():
    line = "Jimmy Kennedy, Michael Carr, special version by Wingie Manone"
    assert parsed(parse_responsibility(line)) == [(line, "author", None)]


@pytest.mark.parametrize("text, name", [
    ("Accompagnement d'orchestre direction Enrique Cases", "Orchestre direction Enrique Cases"),
    ("Accompagnement d'orch. dir. Felix Chardon", "Orch. dir. Felix Chardon"),
    ("Accompagnement d'orchestra Carlo Sabaino, Milano", "Orchestra Carlo Sabaino, Milano"),
    ("Accompagnement d'Orchestre de l'Opéra", "Orchestre de l'Opéra"),
    ("Accompagnement d'orchestre Raymond Legrand", "Orchestre Raymond Legrand"),
])
def test_note_drops_leftover_d_before_ensemble(text, name):
    assert [c.name_as_credited for c in parse_note(text)] == [name]


@pytest.mark.parametrize("text", [
    "D'Freudeberger Dorfmusik", "D'Grinzinger", "D' lustigen Ischler", "L'Orchestre Symphonique de Chambre",
])
def test_note_keeps_article_d_and_l(text):
    assert [c.name_as_credited for c in parse_note(text)] == [text]


@pytest.mark.parametrize("text", ["d'Albert", "d'Annunzio"])
def test_responsibility_keeps_lowercase_d_names(text):
    assert [c.name_as_credited for c in parse_responsibility(text)] == [text]


@pytest.mark.parametrize("text, name", [
    ("d’orchestre Raymond Legrand", "Orchestre Raymond Legrand"),
    ("Accompagnement d'ensemble Dupont", "Ensemble Dupont"),
    ("Accompagnement d'chœur de Paris", "Chœur de Paris"),
])
def test_note_drops_leftover_curly_and_other_stems(text, name):
    assert [c.name_as_credited for c in parse_note(text)] == [name]


@pytest.mark.parametrize("text", ["d'Orchamps", "d'Triolet", "Accompagnement d'Orchamps"])
def test_note_keeps_d_before_surname_starting_with_a_stem(text):
    assert [c.name_as_credited for c in parse_note(text)] == [text]


def test_leftover_d_pattern_allows_space_and_whole_words_only():
    pattern = credit_text._LEFTOVER_D
    assert pattern.sub("", "d' orchestre X") == "orchestre X"
    assert pattern.sub("", "d'Orchamps") == "d'Orchamps"
    assert pattern.sub("", "d'Triolet") == "d'Triolet"
    assert pattern.sub("", "d'Chorley") == "d'Chorley"
    # Short stems still match as whole words.
    assert pattern.sub("", "d'Trio Pasdeloup") == "Trio Pasdeloup"
    assert pattern.sub("", "d'Chor der Staatsoper") == "Chor der Staatsoper"
    assert pattern.sub("", "d'Orch. Raymond Legrand") == "Orch. Raymond Legrand"
    assert "\x08" not in pattern.pattern
