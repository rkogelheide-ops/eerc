# SBN importer (OPAC SBN, mainly ICBSA). Fixture: real records, tests/fixtures/catalogue/README.md.

from catalogue.importers import sbn
from catalogue.importers.model import IssueData
from tests.catalogue_helpers import FIXTURES, pick

BRUNSWICK = "IT\\ICCU\\DDS\\1855683"      # 2 sides, 2 matrices, 922
NO_MATRIX = "IT\\ICCU\\DDS\\0554632"      # 2 sides, no matrix
DIFFER = "IT\\ICCU\\DDS\\0515474"         # 2 sides, 1 matrix
LEVEL0 = "IT\\ICCU\\DDS\\0574564"         # no side records, 6 matrices
CYLINDER = "IT\\ICCU\\DDS\\0832434"


def fixture(external_id):
    return pick(sbn, external_id)


def names(mention):
    return [p.name_as_credited for p in mention.persons]


def test_read_yields_discs_only():
    ids = [r.external_id for r in sbn.read(FIXTURES)]
    assert BRUNSWICK in ids and CYLINDER in ids
    assert "IT\\ICCU\\DDS\\2072129" not in ids      # the side record
    assert len(ids) == 9


def test_equal_counts_pair_sides_and_matrices():
    ms = sbn.derive(fixture(BRUNSWICK))
    assert [(m.matrix_raw, m.side, m.title) for m in ms] == [
        ("E 362..", "1", "Oh, Donna Clara!"), ("E 36253", "2", "Esule")]
    assert {(m.label, m.catalog_no) for m in ms} == {("Brunswick", "58268")}


def test_side_persons_with_sbn_hints_and_roles():
    side1, side2 = sbn.derive(fixture(BRUNSWICK))
    formisano = next(p for p in side1.persons if p.name_as_credited == "Formisano, Ciro")
    assert (formisano.role, formisano.authority_hints, formisano.source_text) == (
        "590", ["sbn:DDSV025927"], "T=Tenore")
    assert next(p for p in side1.persons if p.name_as_credited == "Caeser, Irving").role == "230"
    assert "Nicolò, Mario" in names(side2)
    assert "Caeser, Irving" not in names(side2)


def test_recording_date_from_922():
    m = sbn.derive(fixture(BRUNSWICK))[0]
    # The place in 922 $s is kept apart from the date (#193).
    assert (m.date_text, m.year_from, m.year_to) == ("1931-03-16", 1931, 1931)
    assert m.recording_place == "New York"


def test_place_without_922_is_none():
    [m] = sbn.derive(fixture(NO_MATRIX))
    assert m.recording_place is None


def test_922_s_without_letters_is_no_place():
    # Real record: 922 $p "3", $s "1917-1919"; the years stay with the date.
    rec = {"df": [["922", " ", " ", [["p", "3"], ["s", "1917-1919"]]]]}
    assert (sbn._date(rec), sbn._place(rec)) == ("3, 1917-1919", None)


def test_no_matrix_gives_one_mention_with_all_side_persons():
    [m] = sbn.derive(fixture(NO_MATRIX))
    assert m.matrix_raw == ""
    assert m.title == "The Waltz in swing time / No regrets"
    assert names(m) == ["Kern", "Fields", "Johnny Green Orchestra", "Ingraham", "Artie Shaw Orchestra",
                        "Tobias, Charles"]
    assert (m.label, m.catalog_no) == ("Brunswwick", "5058")


def test_publisher_credits_are_left_out():
    # 712 "Brunswick Records" with relator 650 (publisher) is the label, not a performer.
    for mention in sbn.derive(fixture(NO_MATRIX)) + sbn.derive(fixture(LEVEL0)):
        assert "Brunswick Records" not in names(mention)


def test_counts_differ_one_mention_per_matrix_with_all_persons():
    [m] = sbn.derive(fixture(DIFFER))
    assert m.matrix_raw == "4974"
    assert m.title == "Sing song girl / Can't you see I'm lonely"
    assert "Colonial Club Orchestra" in names(m) and "Orchestra Ben Bernie" in names(m)


def test_level0_disc_uses_disc_persons():
    ms = sbn.derive(fixture(LEVEL0))
    assert [m.matrix_raw for m in ms] == ["16002", "16003", "16004", "16005", "16006", "16007"]
    assert names(ms[0]) == ["Rahmaninov, Sergej Vasilʹevič", "Sokoloff, Nikolai", "The Cleveland Orchestra"]
    assert ms[0].persons[1].role == "250"


def test_cylinder_imports():
    [m] = sbn.derive(fixture(CYLINDER))
    assert m.matrix_raw == ""
    assert (m.label, m.catalog_no) == ("Cylindres Pathe'", "3092")
    assert (m.year_from, m.year_to) == (None, None)       # 210 $d "19..": a century gives no year (#221)
    assert m.title == "Les Mousquetaires au Couvent"


def test_bare_record_falls_back_to_100():
    payload = {"leader": "00000njm0 2200000   4500", "cf": {"001": "IT\\ICCU\\XXX\\0000001"}, "df": [
        ["100", " ", " ", [["a", "20151215d1925    ||||0itac50      ba"]]],
        ["200", "1", " ", [["a", "Bare"]]],
        ["899", " ", " ", [["1", "RM0200"]]]]}
    [m] = sbn.derive(payload)
    assert (m.matrix_raw, m.title, m.year_from, m.year_to) == ("", "Bare", 1925, 1925)
    assert m.label is None and m.persons == []


def dated(*fields):
    """A bare record with these extra data fields; returns (date_text, year_from, year_to)."""
    payload = {"leader": "00000njm0 2200000   4500", "cf": {"001": "IT\\ICCU\\XXX\\0000002"},
               "df": [*fields, ["200", "1", " ", [["a", "Dated"]]]]}
    [m] = sbn.derive(payload)
    return m.date_text, m.year_from, m.year_to


def coded(value):
    """A 100 $a with date type and dates 1 and 2 (positions 8-16)."""
    return ["100", " ", " ", [["a", f"20151215{value}||||0itac50      ba"]]]


def test_coded_type_f_is_a_range_between_date1_and_date2():
    # Type f: "date of publication uncertain, between date 1 and date 2" (#281).
    assert dated(coded("f19001950")) == ("1900-1950", None, None)
    assert dated(coded("f19401955")) == ("1940-1955", None, None)
    assert dated(coded("f19331934")) == ("1933-1934", 1933, 1934)


def test_coded_type_f_without_a_later_date2_keeps_date1():
    # Same year, reversed or open date 2: no range, date 1 as before #281.
    assert dated(coded("f19251925")) == ("1925", 1925, 1925)
    assert dated(coded("f19501930")) == ("1950", 1950, 1950)
    assert dated(coded("f1925uuuu")) == ("1925", 1925, 1925)


def test_coded_other_types_keep_date1():
    assert dated(coded("d1925    ")) == ("1925", 1925, 1925)
    assert dated(coded("g19251930")) == ("1925", 1925, 1925)


def test_bare_1900_gives_no_year():
    # SBN uses a bare 1900 as a placeholder (#281); the date text stays as written.
    assert dated(coded("d1900    ")) == ("1900", None, None)
    assert dated(["922", " ", " ", [["p", "1900"]]]) == ("1900", None, None)
    assert dated(["210", " ", " ", [["d", "1900"]]]) == ("1900", None, None)


def test_1900_with_more_than_the_bare_year_keeps_it():
    assert dated(["210", " ", " ", [["d", "[1900]"]]]) == ("[1900]", 1900, 1900)
    assert dated(["210", " ", " ", [["d", "1900?"]]]) == ("1900?", 1900, 1900)
    assert dated(["922", " ", " ", [["p", "1900"], ["q", "28/6"]]]) == ("1900-06-28", 1900, 1900)


def test_copies_per_holding_library():
    [c] = sbn.derive(fixture(BRUNSWICK))[0].copies
    assert (c.institution, c.rism_siglum, c.shelfmark) == (
        "Istituto Centrale per i Beni Sonori ed Audiovisivi", None, None)
    payload = {"leader": "00000njm0", "cf": {"001": "x"}, "df": [["899", " ", " ", [["1", "XX0000"]]]]}
    assert sbn.derive(payload)[0].copies[0].institution == "SBN library XX0000"


def test_issues_and_record_title():
    payload = fixture(BRUNSWICK)
    assert sbn.issues(payload) == [IssueData("Brunswick", "58268")]
    assert sbn.record_title(payload) == "Oh, Donna Clara! / Esule"
    assert sbn.record_title(fixture(NO_MATRIX)) == "The Waltz in swing time"


def test_catalog_url_https():
    assert sbn.derive(fixture(BRUNSWICK))[0].catalog_url == "https://id.sbn.it/bid/DDS1855683"


def test_strip_nonsort():
    assert sbn.strip_nonsort("\x88The \x89Waltz") == "The Waltz"


def test_sbn_id_in_wikidata_form():
    # Wikidata P396 stores "DDSV025927" (format \D{2}[A-Z0-3]V\d{6}), SBN writes IT\ICCU\DDSV\025927.
    assert sbn.sbn_id("IT\\ICCU\\DDSV\\025927") == "DDSV025927"
    assert sbn.sbn_id("DDSV025927") == "DDSV025927"


def test_set_numbering_in_071_c_falls_back_to_210_label():
    # In record sets 071 ind1 0 $c sometimes holds "disco 1" / "parte 2" instead of the label.
    payload = {"leader": "00000njm0", "cf": {"001": "x"}, "df": [
        ["071", "0", "1", [["a", "S 10340"], ["c", "disco 1"]]],
        ["210", " ", " ", [["c", "La Voce del Padrone"]]]]}
    [m] = sbn.derive(payload)
    assert (m.label, m.catalog_no) == ("La Voce del Padrone", "S 10340")
    assert sbn.issues(payload)[0].label_raw == "La Voce del Padrone"


def test_side_numbering_falls_back_and_label_with_number_is_trimmed():
    payload = {"leader": "00000njm0", "cf": {"001": "x"}, "df": [
        ["071", "0", "1", [["a", "GQ 100"], ["c", "Disco 1 - lato A"]]],
        ["071", "0", "1", [["a", "GQ 101"], ["c", "La Voce del Padrone, disco 2"]]],
        ["210", " ", " ", [["c", "Grammofono"]]]]}
    assert [i.label_raw for i in sbn.issues(payload)] == ["Grammofono", "La Voce del Padrone"]


def test_library_names_for_the_harvested_codes():
    # Names from Wikidata (ISIL, P791), fetched once on 2026-12-13; BA0557 is not in Wikidata.
    payload = {"leader": "00000njm0", "cf": {"001": "x"}, "df": [
        ["899", " ", " ", [["1", "MI1342"]]], ["899", " ", " ", [["1", "BA0557"]]]]}
    assert [c.institution for c in sbn.derive(payload)[0].copies] == [
        "Biblioteca della Casa di riposo per musicisti Fondazione Giuseppe Verdi", "SBN library BA0557"]
