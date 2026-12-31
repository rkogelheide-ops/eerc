# Record page layout: credits shared by all sides are shown once, the rest per side.

from dataclasses import replace

import pytest

from catalogue.web.model import Credit, Statement
from catalogue.web.sides import _blocks, record_layout

_BASE = Statement(
    mention_id=1, source_code="discogs", source_name="Discogs", source_kind="discography",
    external_id="r1", label="Odeon", matrix_raw="Be 7123", matrix_variants=(), side="A",
    catalog_no="O-1234", take=None, title="Celeste Aida", date_text=None, year_from=None, year_to=None,
    catalog_url=None, recording_id=10, link_status="confirmed", link_method="matrix_exact",
    matrix_uncertain=False, credits=(), copies=(),
)

_mention_ids = iter(range(100, 10_000))


def statement(**overrides) -> Statement:
    return replace(_BASE, mention_id=next(_mention_ids), **overrides)


def credit(name: str, category: str, person_id: int | None = None, term: str | None = None) -> Credit:
    return Credit(name=name, role_raw=None, category=category, person_id=person_id, person_name=None,
                  role_term=term)


CARUSO = credit("Enrico Caruso", "vocal", 1, "tenor")
ORCHESTRA = credit("Orchestra", "ensemble")
VERDI = credit("Giuseppe Verdi", "composer", 2)
DONIZETTI = credit("Gaetano Donizetti", "composer", 3)


def names(entries) -> list[str]:
    return [e["name"] for e in entries]


def test_identical_credits_go_to_shared_block():
    layout = record_layout([
        statement(credits=(CARUSO,)),
        statement(side="B", matrix_raw="Be 7124", recording_id=11, credits=(CARUSO,)),
    ])
    assert names(layout.performers) == ["Enrico Caruso"]
    assert [s.performers for s in layout.sides] == [[], []]


def test_differing_composers_stay_on_their_side():
    layout = record_layout([
        statement(credits=(CARUSO, VERDI)),
        statement(side="B", matrix_raw="Be 7124", recording_id=11, credits=(CARUSO, DONIZETTI)),
    ])
    assert layout.composers == []
    assert [names(s.composers) for s in layout.sides] == [["Giuseppe Verdi"], ["Gaetano Donizetti"]]
    assert names(layout.performers) == ["Enrico Caruso"]


def test_same_person_in_another_role_is_not_shared():
    conductor = credit("Enrico Caruso", "conductor", 1)
    layout = record_layout([
        statement(credits=(CARUSO,)),
        statement(side="B", matrix_raw="Be 7124", recording_id=11, credits=(conductor,)),
    ])
    assert layout.performers == []
    assert [names(s.performers) for s in layout.sides] == [["Enrico Caruso"], ["Enrico Caruso"]]


def test_single_side_puts_everything_in_shared():
    layout = record_layout([statement(credits=(CARUSO, VERDI))])
    assert names(layout.performers) == ["Enrico Caruso"] and names(layout.composers) == ["Giuseppe Verdi"]
    assert layout.sides[0].performers == [] and layout.sides[0].composers == []


def test_nothing_shared():
    layout = record_layout([
        statement(credits=(CARUSO,)),
        statement(side="B", matrix_raw="Be 7124", recording_id=11, credits=(ORCHESTRA,)),
    ])
    assert layout.performers == []
    assert [names(s.performers) for s in layout.sides] == [["Enrico Caruso"], ["Orchestra"]]


def test_entries_of_two_sources_merge_per_side():
    layout = record_layout([
        statement(source_code="dnb", credits=(CARUSO,)),
        statement(source_code="discogs", credits=(CARUSO,)),
    ])
    assert len(layout.sides) == 1
    assert layout.performers[0]["sources"] == ["dnb", "discogs"]


def test_shared_entry_collects_sources_of_all_sides():
    layout = record_layout([
        statement(source_code="dnb", credits=(CARUSO,)),
        statement(source_code="discogs", side="B", matrix_raw="Be 7124", recording_id=11, credits=(CARUSO,)),
    ])
    assert layout.performers[0]["sources"] == ["dnb", "discogs"]


def test_grouping_falls_back_to_matrix_then_side():
    by_matrix = record_layout([
        statement(recording_id=None, matrix_raw=" Be 7123"),
        statement(recording_id=None, matrix_raw="be 7123", source_code="dnb"),
    ])
    assert len(by_matrix.sides) == 1
    by_side = record_layout([
        statement(recording_id=None, matrix_raw="", side="A"),
        statement(recording_id=None, matrix_raw="", side="A", source_code="dnb"),
        statement(recording_id=None, matrix_raw="", side=None),
    ])
    assert len(by_side.sides) == 2


def test_side_block_takes_fields_of_its_first_statement():
    layout = record_layout([statement(title="Celeste Aida", matrix_uncertain=True)])
    side = layout.sides[0]
    assert (side.side, side.matrix_raw, side.recording_id, side.title, side.matrix_uncertain) == (
        "A", "Be 7123", 10, "Celeste Aida", True)


def test_side_date_is_first_given_date_or_year():
    layout = record_layout([
        statement(source_code="dnb", year_from=1907),
        statement(date_text="1907-03-02", year_from=1907),
        statement(side="B", matrix_raw="Be 7124", recording_id=11),
    ])
    assert [s.date for s in layout.sides] == ["1907-03-02", None]
    assert record_layout([statement(year_from=1907)]).sides[0].date == "1907"


def test_record_without_statements_has_empty_layout():
    layout = record_layout([])
    assert (layout.performers, layout.composers, layout.sides) == ([], [], [])


def test_sides_join_on_scope_free_matrix_key():
    layout = record_layout([
        statement(recording_id=10, side_key="KI|1067|"), statement(recording_id=11, side_key="KI|1067|"),
        statement(recording_id=12, side_key="KI|1068|"), statement(recording_id=13, side_key="KI|1068|"),
    ])
    assert len(layout.sides) == 2


def test_side_key_chains_recordings():
    layout = record_layout([
        statement(recording_id=10, side_key="a"), statement(recording_id=11, side_key="a"),
        statement(recording_id=11, side_key=None),
    ])
    assert len(layout.sides) == 1


def test_matrixless_mention_joins_block_of_same_letter():
    s1 = replace(_BASE, mention_id=1, side="A", recording_id=7, matrix_raw="M1")
    s2 = replace(_BASE, mention_id=2, source_code="bnf", side="A", recording_id=None, matrix_raw="")
    assert len(record_layout([s1, s2]).sides) == 1


def test_certain_letter_wins_over_uncertain():
    s1 = replace(_BASE, mention_id=1, side="B", side_uncertain=True, recording_id=7)
    s2 = replace(_BASE, mention_id=2, side="A", recording_id=7)
    assert record_layout([s1, s2]).sides[0].side == "A"


def test_missing_side_named():
    assert record_layout([replace(_BASE, side="A")]).missing_side == "B"


def test_old_raw_values_are_normalised():
    lay = record_layout([replace(_BASE, mention_id=1, side="1", recording_id=7),
                         replace(_BASE, mention_id=2, side="2", recording_id=8)])
    assert [b.side for b in lay.sides] == ["A", "B"] and lay.missing_side is None


def test_single_sided_disc_names_no_missing_side():
    lay = record_layout([replace(_BASE, side="A", side_raw="215 monoface")])
    assert lay.single_sided and lay.missing_side is None


def test_no_frame_when_a_block_has_no_letter():
    lay = record_layout([replace(_BASE, side="A", recording_id=7),
                         replace(_BASE, mention_id=2, side=None, recording_id=8)])
    assert lay.missing_side is None


def test_blocks_sorted_a_before_b():
    lay = record_layout([replace(_BASE, mention_id=1, side="B", recording_id=8),
                         replace(_BASE, mention_id=2, side="A", recording_id=7)])
    assert [b.side for b in lay.sides] == ["A", "B"]


def test_odd_side_tokens_keep_raw_value_and_name_no_missing_side():
    lay = record_layout([replace(_BASE, mention_id=1, side="C", recording_id=7),
                         replace(_BASE, mention_id=2, side="AA", recording_id=8)])
    assert [b.side for b in lay.sides] == ["C", "AA"] and lay.missing_side is None
    lay = record_layout([replace(_BASE, mention_id=1, side="A", recording_id=7),
                         replace(_BASE, mention_id=2, side="C", recording_id=8)])
    assert lay.missing_side is None


def test_two_blocks_on_the_same_letter_name_no_missing_side():
    lay = record_layout([replace(_BASE, mention_id=1, side="A", recording_id=7, matrix_raw="X 1"),
                         replace(_BASE, mention_id=2, side="A", recording_id=8, matrix_raw="X 2")])
    assert len(lay.sides) == 2 and lay.missing_side is None


# ------------------------------------------------------------------ entries without a matrix (#254)

def disc(source, a, b, matrices=False, **kw):
    """Side A and B of one entry, by title."""
    return [statement(source_code=source, external_id=source, side=letter, title=title,
                      recording_id=n if matrices else None, matrix_raw=f"M{n}" if matrices else "", **kw)
            for n, (letter, title) in enumerate((("A", a), ("B", b)), 1)]


def titles_per_block(statements):
    return [sorted({s.title for s in block}) for block in _blocks(statements)]


def test_swapped_entry_goes_to_the_side_with_its_title():
    blocks = titles_per_block(disc("discogs", "Line", "Nola", matrices=True) + disc("bnf", "NOLA", "LINE"))
    assert blocks == [["LINE", "Line"], ["NOLA", "Nola"]]


def test_swapped_entries_without_any_matrix():
    assert titles_per_block(disc("bnf", "Line", "Nola") + disc("sbn", "Nola", "Line")) == [["Line"], ["Nola"]]


def test_letter_decides_when_titles_do_not():
    blocks = titles_per_block(disc("discogs", "Line", "Nola", matrices=True) + disc("bnf", "Eins", "Zwei"))
    assert blocks == [["Eins", "Line"], ["Nola", "Zwei"]]


def test_two_sides_of_one_entry_stay_two_blocks():
    blocks = _blocks(disc("discogs", "Waltz", "Nola", matrices=True) + disc("bnf", "Waltz", "Waltz"))
    assert [sum(s.source_code == "bnf" for s in b) for b in blocks] == [1, 1]


def test_letter_comes_from_the_side_with_the_matrix():
    layout = record_layout(disc("discogs", "Line", "Nola", matrices=True)
                           + disc("bnf", "Nola", "Line") + disc("sbn", "Nola", "Line"))
    assert [(s.side, s.title) for s in layout.sides] == [("A", "Line"), ("B", "Nola")]


def test_performer_of_a_swapped_entry_is_on_the_right_side():
    bnf = disc("bnf", "Nola", "Line")
    bnf[0] = replace(bnf[0], credits=(CARUSO,))
    layout = record_layout(disc("discogs", "Line", "Nola", matrices=True) + bnf)
    assert [names(s.performers) for s in layout.sides] == [[], ["Enrico Caruso"]]


def test_letter_never_overrules_a_title_that_fits_two_blocks():
    """The matrix side stands there in two spellings: the title fits both, the letter fits "Nola"."""
    other = statement(source_code="dnb", external_id="d", side="A", title="Line", recording_id=9, matrix_raw="M9")
    blocks = titles_per_block(disc("discogs", "Line", "Nola", matrices=True) + [other] + disc("bnf", "Nola", "Line"))
    assert blocks == [["Line"], ["Nola"], ["Line"]]


def linked(source, a, b, first=1):
    """Side A and B as two records of one source, as the DNB and SLUB give them."""
    return [statement(source_code=source, external_id=f"{source}{first + n}", side=letter, title=title,
                      recording_id=None, matrix_raw="") for n, (letter, title) in enumerate((("A", a), ("B", b)))]


@pytest.mark.parametrize("a, b", [("Faust", "Faust"), ("Rigoletto : Fantasie, I. Teil", "Rigoletto : Fantasie, II. Teil"),
                                  ("Steirerbuam : Ländler", "Linzerbuam : Ländler")])
def test_linked_side_records_with_like_titles_stay_two_sides(a, b):
    layout = record_layout(linked("dnb", a, b))
    assert [(s.side, s.title) for s in layout.sides] == [("A", a), ("B", b)] and layout.missing_side is None


def test_linked_side_records_never_share_a_block():
    blocks = _blocks(disc("discogs", "Waltz", "Nola", matrices=True) + linked("dnb", "Waltz", "Waltz"))
    assert [[s.side for s in b if s.source_code == "dnb"] for b in blocks] == [["A"], ["B"]]


def test_side_record_stays_off_the_side_of_its_partner_with_a_matrix():
    first, second = linked("dnb", "Faust", "Faust")
    assert len(_blocks([replace(first, matrix_raw="M1", recording_id=1), second])) == 2


def test_two_linked_copies_share_two_blocks():
    blocks = titles_per_block(linked("dnb", "Line", "Nola") + linked("dnb", "NOLA", "LINE", first=3))
    assert blocks == [["LINE", "Line"], ["NOLA", "Nola"]]


@pytest.mark.parametrize("ours, entry, expected", [
    (("Faust: Duet", "Faust: Waltz"), ("Faust", "Faust: Duet"), ["B", "A"]),     # "Faust" fits both, the other only one
    (("Nola", "Waltz"), ("Waltz", "Waltz"), ["A", "B"]),                         # both fit one: the letter chooses
    (("Line", "Nola"), ("Nola", "Eins"), ["B", "A"]),                            # one side is left for "Eins"
])
def test_an_entry_never_adds_a_third_side(ours, entry, expected):
    blocks = _blocks(disc("discogs", *ours, matrices=True) + disc("bnf", *entry))
    assert [[s.side for s in b if s.source_code == "bnf"] for b in blocks] == [[letter] for letter in expected]
