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
