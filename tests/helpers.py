# tests/helpers.py - small helper functions shared by the tests

from urllib.parse import urlparse


def assert_test_database(url):
    """Stop unless url points to a database whose name ends in "_test".

    Tests that empty tables call this first, so a wrong database URL (e.g.
    the development database) can never lose real data.

    urlparse splits a URL into its parts. For
        postgresql://user:password@db-test:5432/catalogue_test
    the "path" is "/catalogue_test"; without the leading "/" that is the
    database name.
    """
    name = urlparse(url).path.lstrip("/") if url else ""
    if not name.endswith("_test"):
        raise RuntimeError(
            f"Refusing to run tests against database {name!r}: "
            "its name must end in '_test'. Run the tests with "
            "'docker compose run --rm test', which uses the test database."
        )
