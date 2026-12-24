# Matching title segments to works (catalogue.works.matching).

import pytest

from catalogue.works.matching import WorkIndex, match
from catalogue.works.model import WorkMatch
from catalogue.works.rules import ALL
from catalogue.works.signals import text_signals
from catalogue.works.text import normalize
from catalogue.works.titles import parse_title

TITLES = [
    (1, "O mio babbino caro", "preferred", "puccini"),
    (1, "O mein teures Väterchen", "translation", "puccini"),
    (2, "Gianni Schicchi", "preferred", "puccini"),
    (3, "Il trittico", "preferred", "puccini"),
    (4, "Vissi d'arte", "preferred", "puccini"),
    (5, "Tosca", "preferred", "puccini"),
    (6, "Sonny boy", "preferred", "henderson"),
    (7, "Ave Maria", "preferred", "schubert"),
    (8, "Ave Maria", "preferred", "gounod"),
    (9, "Mother o mine my dear", "preferred", None),
]


@pytest.fixture(scope="module")
def index():
    return WorkIndex.from_rows([(w, normalize(t), k, c) for w, t, k, c in TITLES], parents={1: 2, 2: 3, 4: 5})


def run(index, title, source="dnb", keys=(), side=None):
    return match(parse_title(title, source), set(keys), index, side)


def test_translation_title_links_aria(index):
    assert run(index, "O mein teures Väterchen", keys={"puccini"}) == [
        WorkMatch(1, "O mein teures Väterchen", "translation", "composer_exact", 0.9, False)]


def test_translation_part_of_title_links_as_translation(index):
    [m] = run(index, "Oh! My Beloved Daddy (O mio babbino caro)", "discogs", keys={"puccini"})
    assert (m.work_id, m.title_kind, m.method) == (1, "translation", "composer_exact")


def test_fuzzy_spelling(index):
    [m] = run(index, "O mio babino caro", keys={"puccini"})
    assert (m.work_id, m.method, m.title_kind) == (1, "composer_fuzzy", "original")
    assert 0.6 <= m.confidence < 0.9


def test_parent_only_when_aria_unknown(index):
    [m] = run(index, "Gianni Schicchi : Lauretta-Arie", "discogs", keys={"puccini"})
    assert (m.work_id, m.method, m.confidence) == (2, "parent_only", 0.5)


def test_both_sides_title_links_both_works_uncertain(index):
    found = run(index, "Vissi D'arte (Love And Music) / O Mio Babbino Caro (O My Beloved Daddy)", "discogs",
                keys={"puccini"})
    assert {(m.work_id, m.side_uncertain) for m in found} == {(4, True), (1, True)}


@pytest.mark.parametrize("side", ["B", "2", "Side 2"])
def test_known_side_picks_one_segment(index, side):
    found = run(index, "Vissi D'arte (Love And Music) / O Mio Babbino Caro (O My Beloved Daddy)", "discogs",
                keys={"puccini"}, side=side)
    assert [(m.work_id, m.side_uncertain) for m in found] == [(1, False)]


def test_unknown_side_value_counts_as_none(index):
    found = run(index, "Vissi D'arte / O Mio Babbino Caro", "discogs", keys={"puccini"}, side="X")
    assert {m.work_id for m in found} == {1, 4} and all(m.side_uncertain for m in found)


def test_potpourri_links_contained_in(index):
    [m] = run(index, "Fantasie : aus \"Tosca\", II. Teil", keys={"puccini"})
    assert (m.work_id, m.title_kind) == (5, "contained_in")


def test_composer_selects_among_same_titles(index):
    assert [m.work_id for m in run(index, "Ave Maria", keys={"gounod"})] == [8]


def test_short_title_without_composer_not_matched(index):
    assert run(index, "Ave Maria") == []


def test_title_only_unique_long_title(index):
    assert run(index, "Sonny boy") == []          # 2 words, 9 characters
    [m] = run(index, "Mother o mine my dear")
    assert (m.work_id, m.method, m.confidence) == (9, "title_only", 0.4)


def test_title_only_needs_a_unique_work(index):
    # "Ave Maria" is not long enough anyway; a long title shared by two works must not link.
    two = WorkIndex.from_rows([(1, "the long lost chord of mine", "preferred", "a"),
                               (2, "the long lost chord of mine", "preferred", "b")], parents={})
    assert match(parse_title("The long lost chord of mine", "dnb"), set(), two, None) == []


def test_other_composer_gets_no_link(index):
    assert run(index, "O mio babbino caro", keys={"verdi"}) == []


def test_movement_designation_is_not_a_work_title():
    # Real case (sample 2026-12-05): the GND variant "1. Satz" of Chopin's concerto no. 1
    # linked a side of concerto no. 2.
    index = WorkIndex.from_rows([(10, normalize("Allegro maestoso"), "preferred", "chopin"),
                                 (10, normalize("1. Satz"), "variant", "chopin")], parents={})
    segments = parse_title("Klavierkonzert Nr. 2 in F-moll, op. 21 : 1. Satz, 3. Teil", "dnb")
    assert match(segments, {"chopin"}, index, None) == []


def test_exact_title_shared_by_many_works_of_the_composer_is_ambiguous():
    index = WorkIndex.from_rows([(w, normalize("Ouvertüre"), "variant", "suppe") for w in range(20, 25)], parents={})
    assert match(parse_title("Ouvertüre", "dnb"), {"suppe"}, index, None) == []


# Issue #105: sides that land on the opera instead of the aria, and local duplicates of anchors.
OPERA = [
    (20, "Rigoletto", "preferred", "verdi"),
    (21, "La donna è mobile", "preferred", "verdi"),
    (21, "O wie so trügerisch", "variant", "verdi"),
    (21, "Rigoletto. La donna è mobile", "preferred", "verdi"),
    (22, "Rigoletto", "preferred", "liszt"),               # a paraphrase: same title, no parts
    (23, "La donna e mobile", "preferred", "malipiero"),   # same title, not a part of anything
    (24, "Caro nome", "preferred", "verdi"),
    (29, "Questa o quella", "preferred", "verdi"),
    (25, "Faust", "preferred", "gounod"), (26, "Faust", "preferred", "spohr"),
    (27, "Le veau d'or", "preferred", "gounod"), (28, "Liebe ist ein Traum", "preferred", "spohr"),
    (30, "Caprice espagnol", "preferred", "moszkowski"),
    (31, "Ich harre des Herrn", "preferred", "krieger"),
    (32, "Ich harre des Herrn", "preferred", "mendelssohn"),
    (33, "Ein ganz anderes Lied", "preferred", "meyer"),
    (40, "La bohème", "preferred", "puccini"),
    (41, "Che gelida manina", "preferred", "puccini"),
]


@pytest.fixture(scope="module")
def opera():
    return WorkIndex.from_rows([(w, normalize(t), k, c) for w, t, k, c in OPERA],
                               parents={21: 20, 24: 20, 29: 20, 27: 25, 28: 26, 41: 40})


def one(found):
    [m] = found
    return m.work_id, m.method


def test_work_colon_part_lands_on_the_part(opera):
    # DNB "Rigoletto : La donna è mobile": the subtitle names the aria, the aria wins.
    assert one(run(opera, "Rigoletto : La donna è mobile", keys={"verdi"})) == (21, "parent_part")
    assert run(opera, "Rigoletto : La donna è mobile", keys={"verdi"})[0].title_kind == "original"


# Issue #247: "Opera : \"Aria\"" reads the quoted aria as the parent; its parts must still be searched.
def test_quoted_part_after_opera_lands_on_the_part(opera):
    assert one(run(opera, 'La bohème : "Che gelida manina"', keys={"puccini"})) == (41, "parent_part")
    assert one(run(opera, 'Rigoletto : "Ach, wie so trügerisch"', keys={"verdi"})) == (21, "parent_part")


def test_quoted_opera_after_aria_still_lands_on_the_aria(opera):
    assert one(run(opera, 'La donna è mobile : "Rigoletto"', keys={"verdi"})) == (21, "composer_exact")


def test_quoted_part_after_opera_without_composer(opera):
    assert one(run(opera, 'Rigoletto : "La donna è mobile"')) == (21, "parent_part")


def test_quoted_unknown_part_keeps_the_opera(opera):
    assert one(run(opera, 'Rigoletto : "Arie der Maddalena"', keys={"verdi"})) == (20, "composer_exact")


def test_opera_without_a_part_named_stays_on_the_opera(opera):
    assert one(run(opera, "Rigoletto", keys={"verdi"})) == (20, "composer_exact")


def test_from_clause_finds_the_part_by_similarity(opera):
    m = run(opera, "Ach wie so trügerisch : aus \"Rigoletto\"", keys={"verdi"})
    assert one(m) == (21, "composer_fuzzy") or one(m) == (21, "parent_part")


def test_part_named_inside_a_longer_title(opera):
    found = run(opera, "Canzone des Herzogs: O wie so trügerisch : aus \"Rigoletto\"", keys={"verdi"})
    assert one(found) == (21, "parent_part")


def test_parent_names_the_opera_when_no_composer_is_credited(opera):
    # Only Verdi's "Rigoletto" has parts; Liszt's paraphrase of the same title has none.
    assert one(run(opera, "Ach wie so trügerisch : aus \"Rigoletto\"")) == (21, "parent_part")
    assert one(run(opera, "Rigoletto : O wie so trügerisch")) == (21, "parent_part")


def test_parent_without_known_part_links_the_opera_weakly(opera):
    assert one(run(opera, "Arie der Maddalena : aus \"Rigoletto\"")) == (20, "parent_only")


def test_bare_opera_title_without_composer(opera):
    assert one(run(opera, "Rigoletto", "discogs")) == (20, "title_only")


def test_two_operas_of_one_title_stay_ambiguous(opera):
    assert run(opera, "Faust", "discogs") == []
    assert run(opera, "Arie : aus \"Faust\"") == []


def test_shared_title_without_composer_prefers_the_part_of_an_opera(opera):
    # "La donna è mobile": Verdi's aria and Malipiero's comedy; only the aria is a part.
    assert one(run(opera, "La donna è mobile", "discogs")) == (21, "title_only")


def test_composer_spelling_variant(opera):
    assert one(run(opera, "Caprice espagnol", keys={"moszowski"})) == (30, "composer_variant")


def test_spelling_variant_only_for_a_composer_without_works():
    # "mayer" has works of its own: no fall-back to "meyer".
    index = WorkIndex.from_rows([(1, "ein ganz anderes lied", "preferred", "meyer"),
                                 (2, "ganz was anderes", "preferred", "mayer")], parents={})
    assert match(parse_title("Ein ganz anderes Lied", "dnb"), {"mayer"}, index, None) == []


def test_short_composer_keys_get_no_variant(opera):
    index = WorkIndex.from_rows([(1, "the blue train", "preferred", "bach")], parents={})
    assert match(parse_title("The blue train", "dnb"), {"back"}, index, None) == []


def test_same_title_other_composer_is_no_variant(opera):
    assert run(opera, "Ich harre des Herrn", keys={"mendelsohn"}) != [] and \
        one(run(opera, "Ich harre des Herrn", keys={"mendelsohn"})) == (32, "composer_variant")
    assert run(opera, "Ich harre des Herrn", keys={"brahms"}) == []


@pytest.fixture(scope="module")
def serenade():
    rows = [(40, "Eine kleine Nachtmusik", "preferred", "mozart"), (41, "Allegro", "preferred", "mozart"),
            (41, "1. Satz", "variant", "mozart"), (42, "Menuetto, 4. Satz", "preferred", "mozart"),
            (50, "Serenade", "preferred", "kreuder"), (51, "Liebeslied", "preferred", "kreuder")]
    return WorkIndex.from_rows([(w, normalize(t), k, c) for w, t, k, c in rows], parents={41: 40, 42: 40, 51: 50})


@pytest.mark.parametrize("title", ["Eine kleine Nachtmusik : 1. Satz: \"Allegro\"",
                                   "Eine kleine Nachtmusik : I. Satz: Allegro",
                                   "\"Eine kleine Nachtmusik\". Serenade, G-Dur : I. Teil, Allegro"])
def test_tempo_movement_with_designation_only(serenade, title):
    assert one(run(serenade, title, keys={"mozart"})) == (41, "parent_part")


def test_tempo_word_after_another_movement_name_is_not_that_movement(serenade):
    # Real case: "IV. Teil. Rondo - Allegro" went to the first movement "Allegro".
    found = run(serenade, "\"Eine kleine Nachtmusik\". Serenade, G-Dur : IV. Teil. Rondo - Allegro", keys={"mozart"})
    assert one(found) == (40, "composer_exact")


def test_generic_parent_title_names_no_work(serenade):
    # Real case (BnF, no composer): "Serenade : Eine Kleine Nachtmusik K 525" went to Kreuder's "Serenade".
    assert one(run(serenade, "Serenade : Eine Kleine Nachtmusik K 525", "bnf")) == (40, "title_only")


@pytest.fixture(scope="module")
def stage():
    rows = [(60, "Carmen", "preferred", "bizet"), (61, "Prélude", "preferred", "bizet"),
            (61, "Vorspiel 1. Akt", "variant", "bizet"), (62, "Vorspiel 3. Akt", "preferred", "bizet"),
            (70, "Žárlivost", "preferred", "janacek"), (70, "Jalousie", "variant", "janacek"),
            (71, "Ouvertura", "preferred", "janacek"),
            (80, "Mignon", "preferred", "thomas"), (81, "Connais-tu le pays", "preferred", "thomas"),
            (84, "Je suis Titania", "preferred", "thomas"), (85, "Légères hirondelles", "preferred", "thomas"),
            (86, "Souvenir", "preferred", "kupkovic"), (87, "Pianissimo", "preferred", "kupkovic"),
            (82, "Gloria", "preferred", "vivaldi"), (83, "Domine Deus", "preferred", "vivaldi"),
            (90, "Pagliacci", "preferred", "leoncavallo"), (90, "Paillasse", "variant", "leoncavallo"),
            (91, "Vesti la giubba", "preferred", "leoncavallo")]
    return WorkIndex.from_rows([(w, normalize(t), k, c) for w, t, k, c in rows],
                               parents={61: 60, 62: 60, 71: 70, 81: 80, 84: 80, 85: 80, 83: 82, 91: 90, 87: 86})


def test_roman_act_number_counts_as_its_digit(stage):
    assert one(run(stage, "\"Carmen\" : Vorspiel zum I. Akt", keys={"bizet"})) == (61, "parent_part")


def test_bare_variant_title_without_composer_is_no_stage_work(stage):
    # Real cases: "Jalousie" (Gade's tango) went to Janáček's "Žárlivost" through a GND variant.
    assert run(stage, "Jalousie", "discogs") == []
    assert one(run(stage, "Mignon", "discogs")) == (80, "title_only")


def test_liturgical_title_names_no_single_work(stage):
    assert run(stage, "Gloria", "discogs") == []


def test_explicit_parent_may_use_a_variant_title(stage):
    assert one(run(stage, "Paillasse : Vesti la giubba", "bnf")) == (91, "parent_part")


def test_bare_title_of_a_work_with_few_parts_is_too_common(stage):
    # Real case: "Souvenir" (no composer) went to Kupkovič's "Souvenir", a work with one part.
    assert run(stage, "Souvenir", "discogs") == []
    assert run(stage, "Andante", "discogs") == []


@pytest.fixture(scope="module")
def particle_index():
    rows = [(20, "Danse espagnole", "preferred", "falla"), (21, "Rose Room", "preferred", "de rose")]
    return WorkIndex.from_rows([(w, normalize(t), k, c) for w, t, k, c in rows], parents={})


def test_particle_key_falls_back(particle_index):
    [found] = run(particle_index, "Danse espagnole", keys=["de falla"])
    assert (found.work_id, found.method) == (20, "composer_variant")


def test_particle_key_kept_when_known(particle_index):
    [found] = run(particle_index, "Rose Room", keys=["de rose"])
    assert (found.work_id, found.method) == (21, "composer_exact")


def test_particle_fallback_needs_equal_title(particle_index):
    assert run(particle_index, "Danse espagnol No. 1", keys=["de falla"]) == []


def person_index(works):
    """works: (id, title, composer person id); no composer keys, as the build loads them."""
    return WorkIndex.from_rows([(w, normalize(t), "preferred", None) for w, t, _ in works], parents={},
                               composer_persons={w: p for w, _, p in works})


MATTINATA = [(30, "Mattinata", 154), (31, "Mattinata", 999), (32, "Vesti la giubba", 154)]


def test_person_match_links_work_of_credited_composer():
    found = match(parse_title("Vesti la giubba", "dnb"), set(), person_index(MATTINATA), None, frozenset({154}))
    assert [(m.work_id, m.method, m.confidence) for m in found] == [(32, "composer_person", 0.7)]


def test_person_match_not_with_composer_keys():
    found = match(parse_title("Mattinata", "dnb"), {"verdi"}, person_index(MATTINATA), None, frozenset({154}))
    assert all(m.method != "composer_person" for m in found)


def test_person_match_needs_equal_title():
    assert match(parse_title("Mattinata d'amore", "dnb"), set(), person_index(MATTINATA), None,
                 frozenset({154})) == []


def test_person_match_ambiguous():
    works = [(40 + i, "Vesti la giubba", 154) for i in range(4)]
    assert match(parse_title("Vesti la giubba", "dnb"), set(), person_index(works), None, frozenset({154})) == []


def test_person_match_on_generic_title_needs_accompanist():
    # Review #1: Kreisler playing someone's "Humoreske" must not reach his own "Humoreske".
    index = person_index(MATTINATA)
    assert match(parse_title("Mattinata", "dnb"), set(), index, None, frozenset({154})) == []
    found = match(parse_title("Mattinata", "dnb"), set(), index, None, frozenset({154}), frozenset({154}))
    assert [(m.work_id, m.method) for m in found] == [(30, "composer_person")]


# --- contradiction filter (#180) ---------------------------------------------------------------------------

CLASSICAL = [
    (20, "Sonaten, Klavier, op. 22 (B-Dur)", "preferred", "beethoven"),
    (21, "Rondo", "preferred", "beethoven"),
    (21, "Klaviersonate Nr. 9 E-Dur Rondo", "variant", "beethoven"),
    (30, "Scherzo", "preferred", "schubert"),
    (30, "III. Satz, Scherzos", "variant", "schubert"),
    (31, "Sonaten, Klavier, D 845", "preferred", "schubert"),
    (40, "Fuga", "preferred", "bach"),
    (40, "Praeludium Dur", "variant", "bach"),
    (41, "Präludium und Fuge, Orgel, BWV 534 (f-Moll)", "preferred", "bach"),
    (50, "Humoresken, Klavier, B 187", "preferred", "dvorak"),
    (57, "Humoresken, Klavier, B 187. Nr. 7", "preferred", "dvorak"),
    (57, "Humoresque 7", "variant", "dvorak"),
    (57, "Humoreske 7", "variant", "dvorak"),
    (58, "Humoresken, Klavier, B 187. Nr. 8", "preferred", "dvorak"),
    (58, "Humoresque 8", "variant", "dvorak"),
    (58, "Humoreske 8", "variant", "dvorak"),
    (60, "Sonaten, Klavier, op. 28 (D-Dur)", "preferred", "beethoven"),
    (60, "Pastorale", "variant", "beethoven"),
    (61, "Sinfonien, Nr. 6, op. 68 (F-Dur)", "preferred", "beethoven"),
    (61, "Pastorale", "variant", "beethoven"),
]
CLASSICAL_PARENTS = {21: 20, 30: 31, 40: 41, 57: 50, 58: 50}
CLASSICAL_INFO = {20: (None, "sonate", None), 50: ("op. 101", None, None), 31: (None, "sonate", "Sonaten, Klavier, D 845"), 40: ("BWV 534/2", None, None),
                  60: (None, "sonate", None), 61: (None, "symphonie", None)}


@pytest.fixture(scope="module")
def classical():
    return WorkIndex.from_rows([(w, normalize(t), k, c) for w, t, k, c in CLASSICAL], CLASSICAL_PARENTS,
                               work_info=CLASSICAL_INFO)


def linked(index, title, source="dnb", keys=(), signals=True, **kw):
    rules = ALL if signals else ALL - {"signals"}
    return {m.work_id for m in match(parse_title(title, source), set(keys), index, None, rules=rules, **kw)}


def assert_dropped(index, title, work_ids, source="dnb", keys=()):
    """Without the signals rule the works are linked today; with it they are not."""
    assert set(work_ids) <= linked(index, title, source, keys, signals=False)
    assert not set(work_ids) & linked(index, title, source, keys)


def test_fuzzy_skips_work_with_other_opus(classical):
    assert_dropped(classical, "Klaviersonate Nr. 9 E-Dur, op. 14, Nr. 1 : 3. Satz: Rondo", {21}, keys={"beethoven"})


def test_fuzzy_skips_piano_sonata_for_symphony_scherzo(classical):
    assert_dropped(classical, "VII. [Sinfonie], C-Dur : III. Satz: Scherzo", {30}, keys={"schubert"})


def test_fuzzy_skips_fugue_in_other_key(classical):
    assert_dropped(classical, "Praeludium G-Dur / Fuge a-Moll", {40}, "discogs", keys={"bach"})


def test_unnumbered_humoresque_links_the_set_weakly(classical):
    [m] = run(classical, "Humoresque", "discogs", keys={"dvorak"})
    assert (m.work_id, m.method) == (50, "parent_only")


def test_numbered_humoresque_links_its_number(classical):
    assert {m.work_id for m in run(classical, "Humoreske, op. 101, no. 7", "discogs", keys={"dvorak"})} == {57}


def test_exact_title_of_two_works_is_narrowed_by_genre(classical):
    assert {m.work_id for m in run(classical, "Sinfonie Nr. 6 F-Dur : Pastorale", keys={"beethoven"})} == {61}


def test_switch_off_keeps_todays_links(classical):
    assert linked(classical, "Humoresque", "discogs", {"dvorak"}, signals=False) == {57, 58}
    assert linked(classical, "Humoresque", "discogs", {"dvorak"}) == {50}


def test_numbered_set_needs_two_numbered_parts(classical):
    assert (classical.numbered_set(57), classical.numbered_set(21), classical.numbered_set(50)) == (50, None, None)


def test_work_signals_inherit_from_ancestors(classical):
    assert ("op", "22") in classical.signals(21).catalogue and "sonata" in classical.signals(21).genres


def test_parse_without_validates_names():
    from catalogue.works.rules import ALL, parse_without
    assert parse_without(["signals"]) == ALL - {"signals"}
    with pytest.raises(ValueError):
        parse_without(["nope"])


def test_parse_without_starts_from_the_enabled_rules(monkeypatch):
    from catalogue.works import rules
    monkeypatch.setattr(rules, "ENABLED", frozenset({"signals"}))
    assert rules.parse_without([]) == {"signals"}         # a rule taken out of ENABLED stays out
    assert rules.parse_without(["signals"]) == frozenset()


def test_merge_duplicates_switches_only_its_own_rule():
    from catalogue.works.__main__ import parser
    assert parser().parse_args(["merge-duplicates", "--without", "duplicates"]).without == ["duplicates"]
    with pytest.raises(SystemExit):
        parser().parse_args(["merge-duplicates", "--without", "signals"])   # no effect on a merge: refused


def test_original_case_title_gives_catalogue_number(classical):
    assert ("d", "845") in classical.signals(31).catalogue          # catalogue_no is None, the title has it


def test_fuzzy_skips_scherzo_of_sonata_with_other_d_number(classical):
    assert 30 not in {m.work_id for m in run(classical, "Sonate D 850 : Scherzoo", keys={"schubert"})}


EXTRA = [
    (1, "Fruhlingsstimmen", "preferred", "strauss"),
    (2, "Fruhlingsstimmen, Walz", "preferred", "strauss"),
    (70, "Pastorale", "preferred", "x"),
    (71, "Pastorale", "preferred", "x"),
    (80, "Humoresque Nr. 3", "preferred", "dvorak"),
    (57, "Humoresque Nr. 7", "preferred", "dvorak"),
    (58, "Humoresque Nr. 8", "preferred", "dvorak"),
    (57, "Humoreske Nr. 7", "variant", "dvorak"),
    (58, "Humoreske Nr. 8", "variant", "dvorak"),
]


@pytest.fixture(scope="module")
def more():
    return WorkIndex.from_rows([(w, normalize(t), k, c) for w, t, k, c in EXTRA], {57: 50, 58: 50},
                               work_info={1: ("op. 5", None, None), 80: ("op. 99", None, None),
                                          50: ("op. 101", None, None), 70: (None, "sonate", None),
                                          71: (None, "symphonie", None)})


def test_next_best_candidate_wins_after_a_drop(more):
    assert linked(more, "Fruhlingsstimmem, op. 9", keys={"strauss"}, signals=False) == {1}
    assert linked(more, "Fruhlingsstimmem, op. 9", keys={"strauss"}) == {2}


def test_exact_hits_that_all_contradict_stay(more):
    extra = text_signals("Streichquartett")
    assert linked(more, "Pastorale", keys={"x"}, extra=extra) == {70, 71}


def test_mixed_drop_does_not_return_the_set(more):
    side = text_signals("op. 101")
    assert linked(more, "Humoresque", keys={"dvorak"}, extra=side) == set()


def test_extra_signals_narrow_a_fuzzy_match(more):
    assert linked(more, "Humoreske", keys={"dvorak"}, extra=text_signals("op. 101, no. 7")) == {57}


def test_digest_changes_with_rules():
    from catalogue.works.build import _digest
    m = {"code": "dnb", "title": "t", "side": None}
    args = ("v", m, {"k"}, "k", (frozenset(), frozenset()))
    assert _digest(*args, ALL) != _digest(*args, ALL - {"signals"})
