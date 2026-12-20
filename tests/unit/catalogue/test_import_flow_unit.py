# _merge_equal_keys: dedup of the mentions of one record.

from catalogue.importers.flow import _merge_equal_keys, _Pending
from catalogue.importers.model import MentionData
from catalogue.matrix import MatrixKey


def pending(raw, side):
    data = MentionData(matrix_raw=raw, label=None, catalog_no=None, title=None, date_text=None,
                       year_from=None, year_to=None, catalog_url=None, side=side)
    return _Pending(1, "x", data, MatrixKey(family="unknown", raw=raw))


def test_empty_raw_is_kept_once_per_side():
    out = _merge_equal_keys([pending("", "A"), pending("", "B")])
    assert [p.data.side for p in out] == ["A", "B"]


def test_repeated_nonempty_raw_is_kept_once_even_on_other_sides():
    out = _merge_equal_keys([pending("M 1", "A"), pending("M 1", "B")])
    assert [p.data.side for p in out] == ["A"]


# matrix_field_issues: Gramophone catalogue numbers from the matrix field (#131).

from catalogue.importers.flow import issue_rows, matrix_field_issues   # noqa: E402
from catalogue.importers.model import IssueData   # noqa: E402
from catalogue.labels import default_registry   # noqa: E402

REGISTRY = default_registry()


def mention(raw, label, catalog_no, variants=()):
    return MentionData(matrix_raw=raw, label=label, catalog_no=catalog_no, title=None, date_text=None,
                       year_from=None, year_to=None, catalog_url=None, matrix_variants=list(variants))


def test_matrix_field_catalogue_number_becomes_an_issue():
    m = mention("4-32247", "Disque Pour Gramophone", "U 3")
    assert matrix_field_issues(REGISTRY, [m]) == [IssueData("Disque Pour Gramophone", "4-32247", kind="matrix_field")]


def test_catalogue_number_token_in_a_combined_value_becomes_an_issue():
    m = mention("32-1232 / Cc 18857", "His Master's Voice", "D 1234")
    assert matrix_field_issues(REGISTRY, [m]) == [IssueData("His Master's Voice", "32-1232", kind="matrix_field")]


def test_own_number_and_other_families_give_no_issue():
    own = mention("2-52696 11258b", "Gramophone Concert Record", "G.C.-2-52696")
    victor = mention("4-32247", "Victor", "16358")
    plain = mention("16534u", "His Master's Voice", "4-32247")
    assert matrix_field_issues(REGISTRY, [own, victor, plain]) == []


def test_the_same_number_on_two_sides_gives_one_issue():
    a, b = mention("4-32247", "Disque Pour Gramophone", "U 3"), mention("4-32247", "Disque Pour Gramophone", "U 3")
    assert len(matrix_field_issues(REGISTRY, [a, b])) == 1


def test_matrix_field_rows_follow_the_stated_issues():
    rows = issue_rows(REGISTRY, 1, [IssueData("Disque Pour Gramophone", "U 3"),
                                    IssueData("Disque Pour Gramophone", "4-32247", kind="matrix_field")])
    assert [r[9] for r in rows] == ["disc", "matrix_field"] and rows[1][7] == "label:7||4-32247|"
