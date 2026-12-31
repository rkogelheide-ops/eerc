# Open author credits decided by title and surname (#380). No database.

from collections import Counter

from catalogue.name_linking import IndexRows, build_person_index, name_key
from catalogue.title_person_links import TitleEvidence, decide, one_side, title_keys

SON, FATHER, JOSEF, WALTER, WILLI, BARE, SCHISA, HUBER, SON_AGAIN, WRIGHT, BAND, BACH = range(1, 13)
PEOPLE = [dict(id=i, name=name, birth_text=birth, has_id=has_id, kind=kind) for i, name, birth, has_id, kind in [
    (SON, "Strauss, Johann", "1825-10-15", True, "person"),
    (FATHER, "Strauss, Johann", "1804-03-14", True, "person"),
    (JOSEF, "Strauss, Josef", "1827", True, "person"),
    (WALTER, "Kollo, Walter", "1878", True, "person"),
    (WILLI, "Kollo, Willi", "1904", True, "person"),
    (BARE, "Kollo", None, False, "person"),
    (SCHISA, "M. Schisa", None, False, "person"),
    (HUBER, "Huber, Werner", None, False, "person"),
    (SON_AGAIN, "Johann Strauss", "1825", True, "person"),
    (WRIGHT, "Wright, Lawrence", "1888", True, "person"),       # also credited as "Horatio Nicholls"
    (BAND, "Kollo", None, True, "ensemble"),
    (BACH, "Bach, Johann Sebastian", "1685-03-21", True, "person")]]


def evidence_of(name, title, credits, source="dnb"):
    """credits: (source, title, credited name, person, number of entries)"""
    wanted = {(key, name_key(name).surname) for key in title_keys(title, source)}
    return TitleEvidence(PEOPLE, [dict(source=s, title=t, name_as_credited=c, person_id=p, n=n)
                                  for s, t, c, p, n in credits], wanted)


def decided(name, title, *credits, source="dnb"):
    spellings = Counter()
    for _, _, credited, person, n in credits:
        spellings[person, credited] += n
    index = build_person_index(IndexRows(
        PEOPLE, [dict(person_id=p, name_as_credited=c, n=n) for (p, c), n in spellings.items()], []))
    return decide(name, title, source, evidence_of(name, title, credits, source), index)


def test_no_title_gives_no_keys():
    assert title_keys(None, "bnf") == title_keys("  ", "dnb") == ()
    assert decided("Kollo", None, ("discogs", "Das Veilchen", "Walter Kollo", WALTER, 1)) is None


def test_generic_titles_are_no_keys():
    for title in ("Ave Maria", "Allegro moderato", "1", "2. Satz: Andante", "Slow Fox-Trot", "Foxtrott", "Schluß"):
        assert title_keys(title, "dnb") == ()


def test_subtitle_of_a_generic_title_is_no_key():
    # DNB writes any subtitle after " : "; "lateinisch" would match unrelated sides
    assert title_keys("Ave Maria : lateinisch", "dnb") == ()


def test_subtitle_is_no_key():
    # DNB and SLUB write any subtitle after " : ", mostly a description: "slow fox-trot" would match
    # every other side called so
    assert title_keys("Das Veilchen : slow fox-trot", "dnb") == title_keys("Das Veilchen", "dnb")
    assert title_keys("Das Veilchen (The Violet) : Wienerlied", "dnb") == title_keys("Das Veilchen (The Violet)", "dnb")
    assert decided("Kollo", "Der Tanz : Wienerlied", ("discogs", "Wienerlied", "Walter Kollo", WALTER, 5)) is None


def test_one_side():
    assert one_side("Das Veilchen / Der Tanz", "dnb") and not one_side("Das Veilchen / Der Tanz", "sbn")
    assert not one_side(None, "dnb")


def test_title_decides_a_surname():
    assert decided("Kollo", "Das Veilchen : Foxtrot", ("discogs", "Das Veilchen", "Walter Kollo", WALTER, 1)) == WALTER


def test_another_title_or_surname_decides_nothing():
    assert decided("Kollo", "Der Tanz", ("discogs", "Das Veilchen", "Walter Kollo", WALTER, 1)) is None
    assert decided("Huber", "Das Veilchen", ("discogs", "Das Veilchen", "Walter Kollo", WALTER, 1)) is None


def test_spellings_share_evidence():
    assert decided("Strauß", "Das Veilchen", ("discogs", "Das Veilchen", "Johann Strauss", SON, 1)) == SON


def test_translation_counts():
    rows = [("discogs", "Das Veilchen (The Violet)", "Walter Kollo", WALTER, 2)]
    assert decided("Kollo", "The Violet", *rows) == WALTER
    assert decided("Kollo", "Das Veilchen (The Violet)", *rows) == WALTER


def test_entry_matching_twice_counts_once():
    credits = [("discogs", "Das Veilchen (The Violet)", "Walter Kollo", WALTER, 8), ("sbn", "Das Veilchen", "M. Kollo", SCHISA, 1)]
    evidence = evidence_of("Kollo", "Das Veilchen (The Violet)", credits)
    assert evidence.of("Kollo", "Das Veilchen (The Violet)", "dnb") == {WALTER: 8, SCHISA: 1}
    assert decided("Kollo", "Das Veilchen (The Violet)", *credits) is None


def test_share():
    assert decided("Kollo", "Das Veilchen", ("discogs", "Das Veilchen", "Walter Kollo", WALTER, 9),
                   ("sbn", "Das Veilchen", "M. Kollo", SCHISA, 1)) == WALTER
    assert decided("Kollo", "Das Veilchen", ("discogs", "Das Veilchen", "Walter Kollo", WALTER, 8),
                   ("sbn", "Das Veilchen", "M. Kollo", SCHISA, 1)) is None


def test_second_identified_namesake_blocks():
    assert decided("Kollo", "Das Veilchen", ("discogs", "Das Veilchen", "Walter Kollo", WALTER, 99),
                   ("discogs", "Das Veilchen", "Willi Kollo", WILLI, 1)) is None


def test_same_name_with_other_birth_year_is_a_rival():
    son = ("discogs", "Das Veilchen", "Johann Strauss", SON, 99)
    assert decided("Strauss", "Das Veilchen", son, ("bnf", "Das Veilchen", "Johann Strauss", FATHER, 1)) is None
    assert decided("Strauss", "Das Veilchen", son, ("bnf", "Das Veilchen", "Johann Strauss", SON_AGAIN, 1)) == SON


def test_bare_entries_and_ensembles_are_no_evidence():
    assert decided("Kollo", "Das Veilchen", ("discogs", "Das Veilchen", "Kollo", BARE, 50),
                   ("discogs", "Das Veilchen", "Kollo", BAND, 50),
                   ("discogs", "Das Veilchen", "Walter Kollo", WALTER, 1)) == WALTER


def test_own_source_is_no_evidence():
    assert decided("Kollo", "Das Veilchen", ("dnb", "Das Veilchen", "Walter Kollo", WALTER, 5)) is None


def test_given_name_must_fit():
    rows = [("discogs", "Das Veilchen", "Walter Kollo", WALTER, 1)]
    assert decided("W. Kollo", "Das Veilchen", *rows) == WALTER
    assert decided("Willi Kollo", "Das Veilchen", *rows) is None


def test_given_name_must_fit_the_main_name():
    # Josef is once credited as "Johann Strauss", so the index alone lets him in
    assert decided("Johann Strauss", "Das Veilchen", ("discogs", "Das Veilchen", "Johann Strauss", JOSEF, 2)) is None
    # a pseudonym has another surname than the main name: only the index counts
    assert decided("Horatio Nicholls", "Das Veilchen",
                   ("discogs", "Das Veilchen", "Horatio Nicholls", WRIGHT, 2)) == WRIGHT


def test_every_given_name_must_fit():
    rows = [("discogs", "Das Veilchen", "Johann Sebastian Bach", BACH, 5)]
    for name in ("Bach", "J. Bach", "J. S. Bach", "Joh. Seb. Bach", "Johann Sebastian Bach"):
        assert decided(name, "Das Veilchen", *rows) == BACH
    for name in ("Johann Christian Bach", "J. Chr. Bach", "J. C. Bach"):
        assert decided(name, "Das Veilchen", *rows) is None


def test_only_a_full_name_links_to_a_person_without_id():
    rows = [("discogs", "Das Veilchen", "Werner Huber", HUBER, 5)]
    assert decided("Werner Huber", "Das Veilchen", *rows) == HUBER
    for name in ("Huber", "W. Huber", "Wern. Huber"):
        assert decided(name, "Das Veilchen", *rows) is None


def test_credit_on_a_title_of_several_sides_stays_open():
    # DNB never splits; SBN does
    evidence = [("discogs", "Das Veilchen", "Walter Kollo", WALTER, 1)]
    assert decided("Kollo", "Das Veilchen / Der Tanz", *evidence, source="sbn") is None
