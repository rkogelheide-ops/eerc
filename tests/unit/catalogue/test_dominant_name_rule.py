# The dominant name rule (#364): a credit links to the person who holds nearly all authority
# credits written the same way.

from catalogue.dominant_name_links import Candidate, contradicted, dominant, group_of, name_string, role_kind
from catalogue.name_linking import _Group, _Index, name_key

P = {
    1: Candidate("Strauss, Johann", "1825-10-15", True, "person"),
    2: Candidate("Strauss, Johann", "1804-03-14", True, "person"),
    3: Candidate("Weber, Marek", "1888-10-25", True, "person"),
    4: Candidate("Orchestra Marek Weber", None, False, "ensemble"),
    5: Candidate("Schubert, Franz", "1797-01-31", True, "person"),
    6: Candidate("Schubert", None, False, "person"),
    7: Candidate("Huber, Werner", None, False, "person"),
    8: Candidate("Unknown", None, False, "placeholder"),
    9: Candidate("Strauss", "1825-10-15", True, "person"),   # duplicate of 1, shorter form
}


def test_spellings_share_one_string():
    assert name_string("Strauß, Johann") == name_string("Johann Strauss") == "johann strauss"
    assert name_string("M. Weber (7)") == "m weber"


def test_missing_category_is_performing():
    assert role_kind(None) == role_kind("other") == role_kind("vocal") == "performing"
    assert role_kind("author") == role_kind("arranger") == "authoring"
    assert role_kind("ensemble") is None


def test_empty_string_is_not_decided():
    assert name_string("?") == "" and dominant("?", {3: 50}, P) is None


def test_no_evidence_gives_no_link():
    assert dominant("Marek Weber", {}, P) is None


def test_share_and_minimum():
    assert dominant("Marek Weber", {3: 95, 4: 5}, P) == 3
    assert dominant("Marek Weber", {3: 94, 4: 6}, P) is None
    assert dominant("Marek Weber", {3: 3}, P) == 3
    assert dominant("Marek Weber", {3: 2}, P) is None


def test_bare_entries_do_not_count_for_a_surname_alone():
    assert dominant("Schubert", {5: 10, 6: 90}, P) == 5
    assert dominant("Schubert", {5: 2, 6: 90}, P) is None   # only 2 credits remain
    assert dominant("Franz Schubert", {5: 10, 6: 90}, P) is None


def test_weak_names_need_an_identified_person():
    assert dominant("Werner Huber", {7: 20}, P) == 7
    for name in ("Huber", "W. Huber", "Wern. Huber"):
        assert dominant(name, {7: 20}, P) is None


def test_only_kind_person_is_linked():
    assert dominant("Orchestra Marek Weber", {4: 20}, P) is None
    assert dominant("Unknown Artist", {8: 20}, P) is None


def test_namesake_guard():
    assert dominant("Johann Strauss", {1: 96, 2: 4}, P) is None
    assert dominant("Johann Strauss", {1: 990, 2: 10}, P) is None   # exactly 1 %
    assert dominant("Johann Strauss", {1: 991, 2: 9}, P) == 1
    assert dominant("Johann Strauss", {1: 97, 9: 3}, P) == 1        # same birth date: no rival


def _index(names: dict[int, str]) -> _Index:
    by_surname: dict[str, dict[int, _Group]] = {}
    for pid, name in names.items():
        key = name_key(name)
        by_surname.setdefault(key.surname, {})[pid] = _Group(firsts={key.given[0]} if key.given else set())
    return _Index(by_surname=by_surname, categories={}, composer_lyricist={}, has_id=set())


JOHANN, JOSEF, RAVEL = 85, 1129, 900
IDX = _index({JOHANN: "Strauss, Johann", JOSEF: "Strauss, Josef", RAVEL: "Ravel, Maurice"})


def test_another_fitting_person_on_the_side_contradicts():
    assert contradicted("Strauss", JOHANN, {JOSEF}, IDX)
    assert not contradicted("Strauss", JOHANN, {JOSEF, JOHANN}, IDX)
    assert not contradicted("Strauss", JOHANN, {RAVEL}, IDX)
    assert not contradicted("Johann Strauss", JOHANN, {JOSEF}, IDX)
    assert not contradicted("Strauss", JOHANN, set(), IDX)


def test_groups_of_the_reports():
    assert group_of("Mozart") == group_of("von Suppé") == "surname"
    assert group_of("L. Mozart") == "full"
    assert group_of('"Fats" Waller') == group_of("Orchestra with Crosby") == "not linkable"


def test_a_missing_birth_date_makes_a_namesake():
    undated = {1: Candidate("Müller, Hans", None, True, "person"), 2: Candidate("Müller, Hans", None, True, "person")}
    assert dominant("Hans Müller", {1: 96, 2: 4}, undated) is None


def test_only_a_shorter_form_of_the_name_is_no_namesake():
    def bach(other: str) -> int | None:
        people = {1: Candidate("Bach, Johann Sebastian", "1685-03-31", True, "person"),
                  2: Candidate(other, "1735-09-05", True, "person")}
        return dominant("J. Bach", {1: 96, 2: 4}, people)

    assert bach("Bach, Johann Christian") is None
    assert bach("Bach, Johann Sebastian Friedrich") is None   # longer, not shorter
    for shorter in ("Bach", "Bach, J.", "Bach, Joh. Seb."):
        assert bach(shorter) == 1
