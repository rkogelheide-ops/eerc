# BnF importer (UNIMARC records of the BnF audiovisual department).
# Fixture: two synthetic records, then real records for the sides (#253).

import pytest

from catalogue.importers import bnf
from catalogue.importers.model import IssueData, PersonCredit
from tests.catalogue_helpers import FIXTURES, pick

ARK1 = "ark:/12148/cb99000001q"
ARK2 = "ark:/12148/cb99000002d"
TWO_MATRIX_ARK = "ark:/12148/cb38022678z"     # 2 matrices, 2 titles, 1 disc


def fixture(external_id):
    return pick(bnf, external_id)


def test_read_uses_ark_as_external_id():
    assert [r.external_id for r in bnf.read(FIXTURES)][:2] == [ARK1, ARK2]


def test_two_matrix_values_with_label_fallback():
    ms = bnf.derive(fixture(ARK1))
    assert [(m.matrix_raw, m.label, m.catalog_no) for m in ms] == [
        ("Ki 9001-1", "Odéon", "166.901"), ("Ki 9002", "Odéon", "166.901")]


def test_title_date_and_url():
    m = bnf.derive(fixture(ARK1))[0]
    assert m.title == "Chanson inventée"           # two titles, two matrices: one side each (#253)
    assert (m.date_text, m.year_from, m.year_to) == ("[1931]", 1931, 1931)
    assert m.catalog_url == "https://catalogue.bnf.fr/" + ARK1


def test_undated_record_falls_back_to_100():
    [m] = bnf.derive(fixture(ARK2))
    assert (m.date_text, m.year_from, m.year_to) == ("19xx", None, None)    # a century gives no year (#221)
    assert m.label == "Pathé"


def _record(*subfields_210, coded="20021001d1945    u  y0frey50      ba"):
    return {"df": [["100", " ", " ", [["a", coded]]], ["210", " ", " ", [list(sf) for sf in subfields_210]]]}


def test_date_skips_a_place_in_an_earlier_d():
    # "[Hayes] $d [Middlesex] $c [the Gramophone Co] $d [[ca 1945]]": the first $d continues the place (#214).
    rec = _record(("a", "[Hayes]"), ("d", "[Middlesex]"), ("c", "[the Gramophone Co]"), ("d", "[[ca 1945]]"))
    assert bnf._date(rec) == "[[ca 1945]]"


def test_date_without_a_year_in_210_falls_back_to_100():
    assert bnf._date(_record(("a", "[Chatou]"), ("d", "[Chatou]]"), ("c", "Pathé"))) == "1945"
    assert bnf._date(_record(("d", "[[s.d.]]"))) == "1945"


@pytest.mark.parametrize("d", [
    "[1950 (DL)]", "[DL 1951]", "[DL1951]", "1952 (DL)", "[[1955] (DL)]", "[1945 [D.L.]]", "[Dl 1950]", "[1940 DL]",
])
def test_legal_deposit_date_gives_no_recording_year(d):
    # "DL": the year a copy (often a reissue) was deposited, not when it was recorded (#65).
    # The date text stays as the source writes it.
    [m] = bnf.derive(_record(("d", d)))
    assert (m.date_text, m.year_from, m.year_to) == (d, None, None)


def test_recording_year_marked_enr_stays():
    [m] = bnf.derive(_record(("d", "[1937 (enr.)]")))
    assert (m.year_from, m.year_to) == (1937, 1937)


def test_copies_skip_digitised_item_and_use_gallica():
    [c] = bnf.derive(fixture(ARK1))[0].copies
    assert (c.institution, c.rism_siglum, c.shelfmark) == ("Bibliothèque nationale de France", "F-Pn", "D-99001")
    assert c.digitised and c.listen_url == "http://gallica.bnf.fr/ark:/12148/bpt6k9900001x"
    [c2] = bnf.derive(fixture(ARK2))[0].copies
    assert (c2.shelfmark, c2.digitised, c2.listen_url) == ("D-99002", False, None)


def test_person_credits():
    persons = bnf.derive(fixture(ARK1))[0].persons
    assert persons[0] == PersonCredit("Exemple, Jeanne", "721", ["bnf:99000101", "isni:0000000099990001"])
    assert persons[1] == PersonCredit("Modèle, Paul", "250", ["bnf:99000102", "isni:0000000099990002"])
    assert bnf.derive(fixture(ARK2))[0].persons == [PersonCredit("Orchestre imaginaire", "590", ["bnf:99000201"])]


def test_record_without_matrix_gives_one_empty_mention():
    record = {"cf": {"003": "http://catalogue.bnf.fr/ark:/12148/cb1"},
              "df": [["200", "1", " ", [["a", "T"]]]]}
    [m] = bnf.derive(record)
    assert (m.matrix_raw, m.label, m.catalog_no, m.copies) == ("", None, None, [])


def test_record_title_is_the_mention_title():
    assert bnf.record_title(fixture(ARK1)) == "Chanson inventée / Valse imaginaire"


def test_issues_are_the_071_ind1_0_disc_numbers():
    from catalogue.importers.model import IssueData
    assert bnf.issues(fixture(ARK1)) == [IssueData("Odéon", "166.901")]


# Sides (#253): one mention per side for entries that name the sides by their 200 titles or 071 matrices.

def _sides_record(*title_subfields, matrices=(), disc="1 disque"):
    df = [["071", "1", "1", [["a", m]]] for m in matrices]
    df.append(["200", "1", " ", [list(sf) for sf in title_subfields]])
    if disc:
        df.append(["215", " ", " ", [["a", disc]]])
    return {"cf": {"003": "http://catalogue.bnf.fr/ark:/12148/cb1"}, "df": df}


def test_two_titles_give_sides_a_and_b():
    a, b = bnf.derive(fixture("ark:/12148/cb37764949k"))
    assert (a.side, a.title, a.matrix_raw, a.side_uncertain) == ("A", "La Jambe en bois : polka", "", True)
    assert (b.side, b.title, b.side_uncertain) == ("B", "Dans mon aéroplane : valse", True)
    assert (a.side_raw, b.side_raw) == ("200$a", "200$c")
    assert a.persons == b.persons            # all 7xx on both sides (spec, "Calls made")
    assert (a.label, a.catalog_no) == (b.label, b.catalog_no) == ("Aérophone", "1109/1110")


def test_two_titles_in_a_and_c_with_one_disc():
    a, b = bnf.derive(fixture("ark:/12148/cb377926863"))
    assert [(m.side, m.title) for m in (a, b)] == [("A", "MINE"), ("B", "SLAM BLUES")]


def test_record_title_stays_the_whole_entry():
    assert bnf.record_title(fixture("ark:/12148/cb377926863")) == "MINE"
    assert bnf.record_title(fixture(TWO_MATRIX_ARK)) == "PLANTONS LA VIGNE / VIVE LA CHAMPAGNE"


def test_one_title_double_sided_gives_side_a_only():
    [m] = bnf.derive(fixture("ark:/12148/cb37893247h"))
    assert (m.side, m.side_uncertain, m.side_raw) == ("A", True, "200$a")


def test_monoface_is_side_a():
    [m] = bnf.derive(fixture("ark:/12148/cb37888777t"))
    assert (m.side, m.side_raw) == ("A", "215 monoface")   # the disc page reads this (Task 7)


@pytest.mark.parametrize("ark", ["ark:/12148/cb378983261", "ark:/12148/cb37893185s"])
def test_more_than_two_titles_or_several_discs_stay_one_mention(ark):
    ms = bnf.derive(fixture(ark))
    assert len(ms) == 1
    assert all(m.side is None and m.side_raw is None for m in ms)


def test_two_matrices_go_to_sides_in_order():
    a, b = bnf.derive(fixture(TWO_MATRIX_ARK))
    assert (a.side, b.side) == ("A", "B") and a.matrix_raw != b.matrix_raw
    assert [(m.matrix_raw, m.title, m.side_raw, m.side_uncertain) for m in (a, b)] == [
        ("Part 13077", "PLANTONS LA VIGNE", "071", True), ("Part 13078", "VIVE LA CHAMPAGNE", "071", True)]


def test_one_title_two_matrices_both_carry_the_title():
    a, b = bnf.derive(_sides_record(("a", "X"), matrices=("M1", "M2")))
    assert [(m.side, m.title, m.matrix_raw, m.side_raw) for m in (a, b)] == [
        ("A", "X", "M1", "071"), ("B", "X", "M2", "071")]


def test_two_titles_one_matrix_is_not_split():
    [m] = bnf.derive(_sides_record(("a", "X"), ("c", "Y"), matrices=("M1",)))
    assert (m.side, m.matrix_raw, m.title) == (None, "M1", "X")


def test_two_matrices_on_several_discs_are_not_sided():
    ms = bnf.derive(_sides_record(("a", "X"), ("a", "Y"), matrices=("M1", "M2"), disc="2 disques"))
    assert [(m.side, m.matrix_raw) for m in ms] == [(None, "M1"), (None, "M2")]


def test_numbers_marked_disque_count_as_discs():
    # "disque 1", "disque 2": a set of two discs, even where 215 says "1 disque".
    rec = _sides_record(("a", "X"))
    rec["df"] += [["071", "0", "1", [["b", "L"], ["a", "DB 1"], ["c", "disque 1"]]],
                  ["071", "0", "1", [["b", "L"], ["a", "DB 2"], ["c", "disque 2"]]]]
    [m] = bnf.derive(rec)
    assert m.side is None


def test_c_without_a_is_not_split():
    [m] = bnf.derive(_sides_record(("c", "X"), ("c", "Y")))
    assert m.side is None


def test_side_title_fields_in_order():
    rec = _sides_record(("a", "X"), ("b", "Enregistrement sonore"), ("f", "F1"), ("c", "Y"), ("g", "G2"))
    assert bnf._side_titles(rec) == [("X", "200$a"), ("Y", "200$c")]


@pytest.mark.parametrize("disc, count, monoface", [
    ("1 disque", 1, False), ("2 disques", 2, False), ("Disque(s)", None, False),
    ("1 disque monoface (3 min 10 s)", 1, True), ("1 disque audio/monoface", 1, True), (None, None, False),
])
def test_disc_count_and_monoface_from_215(disc, count, monoface):
    rec = _sides_record(("a", "X"), disc=disc)
    assert (bnf._disc_count(rec), bnf._monoface(rec)) == (count, monoface)


def test_face_numbers_are_not_issue_numbers():
    numbers = [i.catalog_raw for i in bnf.issues(fixture("ark:/12148/cb37764949k"))]
    assert numbers == ["1109/1110"]


@pytest.mark.parametrize("c", ["n ° de fac", "n °de face", "n° de face", "Face", "NO DE FACE"])
def test_issues_skip_face_numbers_next_to_a_disc_number(c):
    rec = {"df": [["071", "0", "1", [["b", "L"], ["a", "1"]]], ["071", "0", "1", [["b", "L"], ["a", "2"], ["c", c]]]]}
    assert bnf.issues(rec) == [IssueData("L", "1")]


def test_face_numbers_stay_when_they_are_the_only_numbers():
    # Early Zonophone: the face numbers are the entry's only numbers and its catalogue key.
    numbers = [i.catalog_raw for i in bnf.issues(fixture("ark:/12148/cb380711086"))]
    assert numbers == ["X 26752", "X 29253"]


def test_disc_numbers_marked_disque_stay():
    assert bnf.issues(fixture("ark:/12148/cb378962624")) == [IssueData("Gramophone", "K-6332")]


@pytest.mark.parametrize("c", ["disque 2", "n° d'album", "Pochette", "pelure"])
def test_issues_keep_disc_album_and_sleeve_numbers(c):
    rec = {"df": [["071", "0", "1", [["b", "L"], ["a", "1"]]], ["071", "0", "1", [["b", "L"], ["a", "2"], ["c", c]]]]}
    assert [i.catalog_raw for i in bnf.issues(rec)] == ["1", "2"]


def test_side_titles_are_nfc_normalised():
    rec = _sides_record(("a", "Café"), ("c", "Y"))
    assert bnf._side_titles(rec)[0] == ("Café", "200$a")


# Names per side (#278): a name stays on the side whose title statement holds it.

@pytest.mark.parametrize("ark, side_a, side_b", [
    # "Edvard Grieg par lui même ..." $c "Les deux alouettes" $g "Leschetizky, p"
    ("cb379520592", [("Grieg, Edvard", "230"), ("Grieg, Edvard", "590")], [("Leschetizky, Theodor", "590")]),
    # one composer per title; the orchestra after the last title plays both
    ("cb38308579k", [("Lanner, Joseph", "230"), ("Kerby, Paul", "250"), ("Wiener Symphoniker", "545")],
     [("Waldteufel, Émile", "230"), ("Kerby, Paul", "250"), ("Wiener Symphoniker", "545")]),
    # side A is "Ranolfy, chant", who has no name field
    ("cb37911628c", [], [("Gelnard", "721")]),
])
def test_names_stay_on_the_side_that_states_them(ark, side_a, side_b):
    a, b = bnf.derive(fixture("ark:/12148/" + ark))
    assert [(p.name_as_credited, p.role) for p in a.persons] == side_a
    assert [(p.name_as_credited, p.role) for p in b.persons] == side_b


@pytest.mark.parametrize("ark, names", [
    ("cb392650263", ["Gardel, Carlos", "Ricardo, José", "Barbieri, Guillermo"]),   # named after the last title only
    ("cb46848660z", ["Weber, Marek"]),                                             # the other title states nobody
    ("cb379485648", ["Djamal, Laila"]),                                            # the same piece in Arabic script
])
def test_names_stay_on_both_sides_without_evidence(ark, names):
    a, b = bnf.derive(fixture("ark:/12148/" + ark))
    assert [p.name_as_credited for p in a.persons] == [p.name_as_credited for p in b.persons] == names


# 200 and performers of real records; the authors' name fields are left out
@pytest.mark.parametrize("titles, performers", [
    # cb38076482n: Lasry is named on side A as arranger, on side B as conductor
    ([("a", "Romance d'autrefois"), ("f", "Grassi - Rubinstein - arr. Lasry"), ("c", "Exil"),
      ("f", "P. Gérard - Moslay"), ("g", "Renée Lebas, chant"), ("g", "Albert Lasry, dir.")],
     [("Lebas", "Renée", "721"), ("Lasry", "Albert", "250")]),
    # cb38058647r: the author Serge Varenne on side A, the singer Max Varenne on side B
    ([("a", "LES GUINGUETTES"), ("f", "Léon TERRET et Serge VARENNE"), ("c", "SANS FACON"),
      ("f", "Claude CHANOT et Poly MORPHE"), ("g", "l'orchestre J. MEDINGER avec Max VARENNE, chant au refrain")],
     [("Varenne", "Max", "721"), ("Médinger", "Jean", "250")]),
    # cb37849399f: the composer Gladys Hampton on side A, the conductor Lionel Hampton on side B
    ([("a", "SAD FEELING"), ("f", "Gladys HAMPTON, comp."), ("c", "HAMP'S GUMBO"),
      ("f", "L. HAMPTON, C. HAMMER, M. WHITE, comp."), ("g", "Lionel HAMPTON and his orchestra, groupe instr."),
      ("g", "vocal chorus by Sonny PARKER")],
     [("Hampton", "Lionel", "250"), ("Parker", "Sonny", "721")]),
])
def test_a_shared_surname_does_not_make_an_author_the_sides_performer(titles, performers):
    record = _sides_record(*titles)
    record["df"] += [["702", " ", "|", [["a", a], ["b", b], ["4", role]]] for a, b, role in performers]
    a, b = bnf.derive(record)
    assert a.persons == b.persons and len(a.persons) == 2


# 200 and performers of real records (#278): "[et al.]" shortens a line-up, so a name missing there proves nothing.
WELLS = [("a", "Japanese sandman"), ("f", "Dicky Wells and his orchestra, groupe instr."), ("c", "I got rhythm"),
         ("g", "Bill Dillard, Bille Coleman, Shad Collins, trp... [et al.]")]                          # cb39050402f
V_DISC = [("a", "Jammin' on a V-disc"), ("f", "New York Stars, groupe instr."),
          ("g", "Roy Ross and his Ragamuffins, groupe instr."), ("c", "Stand still Stanley"),
          ("g", "Bob Haggart and his boys, groupe instr. [Bob Haggart, cb ; Peanuts Hucko, clar... et al.]")]


def _persons_per_side(titles, *names):
    record = _sides_record(*titles)
    record["df"] += [["702", " ", "|", [["a", name], ["4", "545"]]] for name in names]
    return [[p.name_as_credited for p in m.persons] for m in bnf.derive(record)]


def test_a_shortened_line_up_moves_no_member_of_a_band_on_both_sides():
    names = ["Dillard", "Coleman", "Dickie Wells and his orchestra"]
    assert _persons_per_side(WELLS, *names) == [names, names]


def test_a_shortened_line_up_of_two_different_bands_still_splits():         # cb45448569z
    assert _persons_per_side(V_DISC, "Haggart", "Hucko", "New York Stars") == [["New York Stars"], ["Haggart", "Hucko"]]


def test_a_full_line_up_still_splits_next_to_a_shared_performer():
    full = WELLS[:-1] + [("g", "Bill Dillard, Bille Coleman, trp")]
    names = ["Dillard", "Coleman", "Dickie Wells and his orchestra"]
    assert _persons_per_side(full, *names) == [names[2:], names]
