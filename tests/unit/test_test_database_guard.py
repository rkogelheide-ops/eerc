# tests/unit/test_test_database_guard.py - tests for the safety check that
# keeps tests away from real data
#
# The integration and browser tests empty the items table before every
# test. Pointed at the wrong database by mistake, they would delete your
# development data. assert_test_database() (tests/helpers.py) prevents that:
# it only accepts databases whose name ends in "_test".

import pytest

from tests.helpers import assert_test_database


def test_refuses_non_test_database():
    # "catalogue" is the development database: must be refused.
    with pytest.raises(RuntimeError):
        assert_test_database("postgresql://u:p@db:5432/catalogue")


def test_refuses_missing_url():
    # No database URL at all is refused too, instead of failing later.
    with pytest.raises(RuntimeError):
        assert_test_database(None)


def test_accepts_test_database():
    # Must not raise.
    assert_test_database("postgresql://u:p@db-test:5432/catalogue_test")
