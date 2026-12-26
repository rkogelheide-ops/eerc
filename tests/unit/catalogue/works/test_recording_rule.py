# One work per recording: the rule (catalogue.works.recording_rule, #365).

from itertools import permutations

from catalogue.works.recording_rule import Entry, Work, decide, split
from catalogue.works.signals import EMPTY, text_signals


def e(mid, title, work, *composers, method="local", segment=None, conf=0.5, rejected=()):
    return Entry(mid, title, segment or title, work, method, conf, frozenset(composers), frozenset(rejected))


def w(id, title, composer=None, authority=False, links=1, ancestors=(), signals=EMPTY):
    return Work(id, title, composer, authority, links, ancestors, signals)


def works(*ws):
    return {x.id: x for x in ws}


def moves(entries, ws):
    return {m.mention_id: m.to_work for m in decide(entries, ws)[0]}


def reasons(entries, ws):
    return {h.mention_id: h.reason for h in decide(entries, ws)[1]}


# --- when entries name the same piece ---

def test_a_missing_composer_moves_to_the_named_one():
    ws = works(w(1, "En dansant la samba"), w(2, "En dansant la samba", "johnson"))
    assert moves([e(1, "En Dansant La Samba", 1), e(2, "En dansant la samba", 2, "johnson", "poterat")], ws) == {1: 2}


def test_segment_unites_a_title_with_an_addition():
    ws = works(w(1, "Gitarren-Ständchen", "lincke", links=5), w(2, "Guitarren-Ständchen", "lincke"))
    es = [e(1, "Gitarren-Ständchen : Walzerlied, op. 120", 1, "lincke", "samson", segment="Gitarren-Ständchen"),
          e(2, "Guitarren-Ständchen", 2, "lincke")]
    found, _ = decide(es, ws)
    assert [(m.mention_id, m.to_work, m.how) for m in found] == [(2, 1, "segment")]


def test_numbers_need_a_work_that_carries_them():
    a, b = "Concerto no. 1 in E flat major", "Klavierkonzert Nr. 1 in Es-Dur"
    es = [e(1, a, 1, "liszt"), e(2, b, 2, "liszt", method="composer_fuzzy")]
    good = w(2, "Konzerte, Klavier, R 455 (Es-Dur)", "liszt", True, signals=text_signals("Konzerte, Klavier (Es-Dur)"))
    bad = w(2, "Litaneien", "liszt", True, signals=text_signals("Litaneien"))
    assert [(m.to_work, m.how) for m in decide(es, works(w(1, a, "liszt"), good))[0]] == [(2, "numbers")]
    assert moves(es, works(w(1, a, "liszt"), bad)) == {}


def test_contradicting_numbers_stay():
    ws = works(w(1, "Walzer, Nr. 15", "brahms"), w(2, "Walzer, Nr. 5", "brahms"))
    assert moves([e(1, "Walzer op. 39, Nr. 15", 1, "brahms"), e(2, "Walzer op. 39, Nr. 5", 2, "brahms")], ws) == {}


def test_empty_titles_are_not_alike():
    es = [e(1, "?", 1), e(2, "...", 2)]
    assert moves(es, works(w(1, "?"), w(2, "..."))) == {} and not split(es, {})


# --- when composers fit ---

def test_contradicting_composers_stay():
    ws = works(w(1, "Serenata", "drigo"), w(2, "Serenata", "toselli"))
    es = [e(1, "Serenata", 1, "drigo"), e(2, "Serenata", 2, "toselli")]
    assert moves(es, ws) == {} and "composer" in reasons(es, ws).values()


def test_no_composer_between_two_composers_stays():
    ws = works(w(1, "American Tune"), w(2, "American Tune", "brown"), w(3, "American Tune", "sylva"))
    es = [e(1, "American Tune", 1), e(2, "American Tune", 2, "brown"), e(3, "American Tune", 3, "sylva")]
    assert 1 not in moves(es, ws) and reasons(es, ws)[1] == "ambiguous"


def test_one_letter_apart_is_the_same_composer():
    def found(a, b):
        return moves([e(1, "Vagabundenlied", 1, a), e(2, "Vagabundenlied", 2, b)],
                     works(w(1, "Vagabundenlied", a), w(2, "Vagabundenlied", b)))
    assert found("berking", "berkin") == {2: 1}
    assert found("bach", "back") == {}


def test_placeholders_are_no_composer():
    ws = works(w(1, "Santa Lucia", "uberliefert", links=9), w(2, "Santa Lucia", "cottrau"))
    assert moves([e(1, "Santa Lucia", 1, "uberliefert"), e(2, "Santa Lucia", 2, "cottrau")], ws) == {1: 2}


# --- which work wins ---

def test_authority_work_wins_over_more_local_entries():
    ws = works(w(1, "Carioca", links=50), w(2, "The carioca", "youmans", authority=True))
    es = [e(1, "Carioca", 1), e(3, "Carioca", 1), e(2, "Carioca", 2, "youmans", method="composer_exact")]
    assert moves(es, ws) == {1: 2, 3: 2}


def test_the_composer_most_entries_credit_wins():
    ws = works(w(1, "Serenata", "drigo", links=99), w(2, "Serenata", "toselli"))
    assert moves([e(1, "Serenata", 1, "drigo", "toselli"), e(2, "Serenata", 2, "toselli")], ws) == {1: 2}


def test_the_part_wins_over_its_whole():
    ws = works(w(1, "Schwanengesang", "schubert", True), w(2, "Ständchen", "schubert", True, ancestors=(1,)))
    es = [e(1, 'Ständchen aus "Schwanengesang"', 1, "schubert", method="composer_exact"),
          e(2, 'Ständchen : aus "Schwanengesang"', 2, "schubert", method="composer_exact")]
    assert moves(es, ws) == {1: 2}


# --- when an entry does not move ---

def test_two_authority_works_stay():
    ws = works(w(1, "La mer", "debussy", True), w(2, "La mer", "debussy", True))
    es = [e(i, "La mer", i, "debussy", method="composer_exact") for i in (1, 2)]
    assert moves(es, ws) == {} and reasons(es, ws) == {2: "authority"}


def test_a_guessed_authority_work_is_no_target():
    ws = works(w(1, "In The House - Blues"), w(2, "In the house", "heringer", True))
    es = [e(1, "In The House-Blues", 1), e(2, "In the house", 2, method="title_only")]
    assert moves(es, ws) == {}


def test_title_only_gives_way_to_a_credited_composer():
    ws = works(w(1, "König-Karl-Marsch", "eilenberg", True), w(2, "König Karl Marsch", "unrath"))
    unrath = e(2, "König-Karl-Marsch", 2, "unrath")
    assert moves([e(1, "König Karl-Marsch", 1, method="title_only"), unrath], ws) == {1: 2}
    assert moves([e(1, "König Karl-Marsch", 1, "eilenberg", method="composer_exact"), unrath], ws) == {}


def test_a_generic_local_title_is_no_target():
    ws = works(w(1, "Die geschiedene Frau"), w(2, "Potpourri", "fall"))
    es = [e(1, 'Potpourri : aus der Operette "Die geschiedene Frau"', 1),
          e(2, 'Potpourri (Aus Der Operette "Die Geschiedene Frau")', 2, "fall")]
    assert moves(es, ws) == {}


def test_a_rejected_target_is_skipped():
    ws = works(w(1, "Carioca"), w(2, "Carioca", "youmans"))
    assert moves([e(1, "Carioca", 1, rejected=(2,)), e(2, "Carioca", 2, "youmans")], ws) == {}


# --- several works ---

CHAIN = [e(1, "Mein Herz sagt ja", 1), e(2, "Mein Herz sagt ja Tango", 2),
         e(3, "Mein Herz sagt ja Tango Foxtrot Lied", 3, "schroder", method="composer_exact")]
CHAIN_WORKS = works(w(1, "Mein Herz sagt ja"), w(2, "Mein Herz sagt ja Tango", links=2),
                    w(3, "Mein Herz sagt ja Tango Foxtrot Lied", "schroder", True))


def test_a_chain_ends_on_one_work():
    assert moves(CHAIN, CHAIN_WORKS) == {1: 3, 2: 3}
    assert split(CHAIN, {}) and not split(CHAIN, {1: 3, 2: 3})


def test_order_does_not_matter():
    first = decide(CHAIN, CHAIN_WORKS)
    assert all(decide(list(p), CHAIN_WORKS) == first for p in permutations(CHAIN))


# --- every entry of the target counts, whatever its mention id ---

def test_any_entry_of_the_target_can_make_the_composers_fit():
    ws = works(w(1, "La Marseillaise", "isle"), w(2, "La Marseillaise", "varney", True))
    for first, second in ((("varney",), ("varney", "isle")), (("varney", "isle"), ("varney",))):
        es = [e(1, "La Marseillaise", 1, "isle"), e(2, "La Marseillaise", 2, *first, method="composer_exact"),
              e(3, "La Marseillaise", 2, *second, method="composer_exact")]
        assert moves(es, ws) == {1: 2} and 1 not in reasons(es, ws)


def test_numbers_the_work_lacks_do_not_hide_an_equal_title():
    title, other = "Concerto no. 1 in E flat major", "Klavierkonzert Nr. 1 in Es-Dur"
    ws = works(w(1, title, "liszt"), w(2, "Litaneien", "liszt", True, signals=text_signals("Litaneien")))
    for a, b in ((title, other), (other, title)):
        es = [e(1, title, 1, "liszt"), e(2, a, 2, "liszt", method="composer_fuzzy"),
              e(3, b, 2, "liszt", method="composer_fuzzy")]
        assert [(m.mention_id, m.to_work, m.how) for m in decide(es, ws)[0]] == [(1, 2, "title")]


def test_a_move_is_weak_when_only_weak_links_lead_to_the_target():
    ws = works(w(1, "Wolfserzählung"), w(2, "Tiefland", "albert", True))
    x, weak = e(1, "Wolfserzählung", 1), e(2, "Wolfserzählung", 2, "albert", method="parent_only")
    strong = e(3, "Wolfserzählung", 2, "albert", method="composer_exact")
    assert [m.weak for m in decide([x, weak], ws)[0]] == [True]
    assert [m.weak for m in decide([x, weak, strong], ws)[0]] == [False]
