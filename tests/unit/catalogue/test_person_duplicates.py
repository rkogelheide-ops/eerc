# Person duplicates (#62): which persons without an authority name merge into the one
# GND/Wikidata-named person with the same name key, and what blocks a merge.

from catalogue.person_duplicates import Decision, birth_year, find_duplicates, load_exceptions

COLUMNS = ("name_source", "gnd", "wikidata", "discogs", "bnf", "sbn", "viaf", "musicbrainz", "birth_text")


def p(id, name, **kw):
    return {"id": id, "name": name} | {k: None for k in COLUMNS} | kw


def anchor(id, name, **kw):
    return p(id, name, name_source="gnd", gnd=f"g{id}", **kw)


def no_years(ids):
    return {}


def years(mapping):
    return lambda ids: {i: y for i, y in mapping.items() if i in ids}


def test_a_discogs_person_merges_into_the_gnd_person():
    out = find_duplicates([anchor(1, "Rose, Fred"), p(2, "Fred Rose", discogs="9")], no_years, set())
    assert out == [Decision(2, 1, "merge")]


def test_inverted_names_take_part():
    out = find_duplicates([anchor(1, "Mario Rossi"), p(2, "Rossi, Mario", sbn="X")], no_years, set())
    assert out == [Decision(2, 1, "merge")]


def test_a_nameless_gnd_counts_as_absent():
    out = find_duplicates([anchor(1, "Liszt, Franz"), p(2, "Liszt, Franz", gnd="1587889374")], no_years, set(),
                          dead_gnds={"1587889374"})
    assert out == [Decision(2, 1, "merge")]


def test_a_gnd_not_known_to_be_dead_blocks():
    # not in the store yet (never fetched, or lobid failed): it may resolve, so no merge
    out = find_duplicates([anchor(1, "Liszt, Franz"), p(2, "Liszt, Franz", gnd="1587889374")], no_years, set())
    assert out == [Decision(2, 1, "unknown_gnd")]


def test_an_anchor_conflict_still_counts_among_the_candidates():
    persons = [anchor(1, "Rose, Fred", bnf="X"), p(2, "Fred Rose", bnf="Y", discogs="7"), p(3, "Rose, Fred", discogs="8")]
    assert find_duplicates(persons, no_years, set()) == [
        Decision(2, 1, "anchor_conflict"), Decision(3, 1, "candidate_conflict")]


def test_wikidata_or_named_candidates_are_not_candidates():
    persons = [anchor(1, "Rose, Fred"), p(2, "Fred Rose", wikidata="Q5"),
               p(3, "Fred Rose", name_source="wikidata", discogs="9")]
    # 3 is an anchor itself, so the key has two anchors and nothing else to merge
    assert find_duplicates(persons, no_years, set()) == []


def test_numbered_discogs_names_are_skipped():
    persons = [anchor(1, "Mitchell, Billy"), p(2, "Billy Mitchell (6)", discogs="9"),
               p(3, "Billy Mitchell (6) ", discogs="8")]
    assert find_duplicates(persons, no_years, set()) == []


def test_pseudo_and_unreadable_names_are_skipped():
    persons = [anchor(1, "Unknown Artist"), p(2, "Unknown Artist", discogs="1"),
               anchor(3, "Gigli, Beniamino"), p(4, "Gigli, tenor, Caniglia", discogs="2"),
               anchor(5, "Orchestra Conducted By Max"), p(6, "Orchestra Conducted By Max", discogs="3")]
    assert find_duplicates(persons, no_years, set()) == []


def test_anchor_without_given_name_is_no_anchor():
    assert find_duplicates([anchor(1, "Caruso"), p(2, "Caruso", discogs="9")], no_years, set()) == []


def test_several_anchors_block():
    persons = [anchor(1, "Rose, Fred"), anchor(2, "Fred Rose"), p(3, "Fred Rose", discogs="9")]
    assert find_duplicates(persons, no_years, set()) == [Decision(3, 1, "several_anchors")]


def test_a_different_id_of_the_same_kind_blocks():
    persons = [anchor(1, "Rose, Fred", discogs="1"), p(2, "Fred Rose", discogs="2")]
    assert find_duplicates(persons, no_years, set()) == [Decision(2, 1, "anchor_conflict")]


def test_candidates_with_different_ids_block_the_whole_key():
    persons = [anchor(1, "Rose, Fred"), p(2, "Fred Rose", discogs="2"), p(3, "Rose, Fred", discogs="3")]
    assert find_duplicates(persons, no_years, set()) == [
        Decision(2, 1, "candidate_conflict"), Decision(3, 1, "candidate_conflict")]


def test_several_candidates_without_clash_all_merge():
    persons = [anchor(1, "Rose, Fred"), p(2, "Fred Rose", discogs="2"), p(3, "Rose, Fred", sbn="X")]
    assert find_duplicates(persons, no_years, set()) == [Decision(2, 1, "merge"), Decision(3, 1, "merge")]


def test_life_dates_block_a_credit_before_age_ten():
    persons = [anchor(1, "Rose, Fred", birth_text="1900-01-01"), p(2, "Fred Rose", discogs="2"),
               anchor(3, "Hasse, Hans", birth_text="1900"), p(4, "Hans Hasse", discogs="4")]
    out = find_duplicates(persons, years({2: 1909, 4: 1910}), set())
    assert out == [Decision(2, 1, "life_dates"), Decision(4, 3, "merge")]


def test_birth_year_parsing():
    texts = ("1899-09-26", "1873", "-0500", "um 1880", "", None)
    assert [birth_year(t) for t in texts] == [1899, 1873, -500, None, None, None]


def test_exception_blocks_the_pair():
    out = find_duplicates([anchor(1, "Rose, Fred"), p(2, "Fred Rose", discogs="9")], no_years,
                          {("discogs:9", "gnd:g1")})
    assert out == [Decision(2, 1, "exception")]


def test_unknown_exception_ids_are_ignored():
    out = find_duplicates([anchor(1, "Rose, Fred"), p(2, "Fred Rose", discogs="9")], no_years,
                          {("discogs:404", "gnd:404")})
    assert out == [Decision(2, 1, "merge")]


def test_load_exceptions_reads_the_file(tmp_path):
    path = tmp_path / "exceptions.csv"
    path.write_text("drop,keep,reason\ndiscogs:9,gnd:1,two singers\n", encoding="utf-8")
    assert load_exceptions(path) == {("discogs:9", "gnd:1")}


def test_the_shipped_exceptions_file_names_authority_ids():
    from catalogue.person_duplicates import EXCEPTION_KINDS
    pairs = load_exceptions()
    assert ("bnf:13802478g", "wikidata:Q3121956") in pairs   # sample check #62, case 43
    for pair in pairs:
        for side in pair:
            kind, _, value = side.partition(":")
            assert kind in EXCEPTION_KINDS and value, side
