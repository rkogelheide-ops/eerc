"""IDs removed from the catalogue without a successor answer 410 (#199)."""

import pytest

KINDS = ("disc", "recording", "person", "work")


@pytest.mark.parametrize("kind", KINDS)
def test_gone_id_answers_410(web, catalogue_db, kind):
    catalogue_db.execute("insert into id_gone (kind, id) values (%s, 999999)", (kind,))
    catalogue_db.commit()
    r = web.get(f"/en/{kind}/999999")
    assert r.status_code == 410
    assert "This entry was removed from the catalogue" in r.get_data(as_text=True)


@pytest.mark.parametrize("kind", KINDS)
def test_unknown_id_is_still_404(web, catalogue_db, kind):
    catalogue_db.execute("insert into id_gone (kind, id) values (%s, 999998)", ("disc" if kind != "disc" else "work",))
    catalogue_db.commit()
    assert web.get(f"/en/{kind}/999998").status_code == 404


def test_gone_page_is_german_in_german(web, catalogue_db):
    catalogue_db.execute("insert into id_gone (kind, id) values ('disc', 999999)")
    catalogue_db.commit()
    r = web.get("/de/disc/999999")
    assert r.status_code == 410 and "Eintrag entfernt" in r.get_data(as_text=True)


def test_is_gone_is_false_without_the_table(catalogue_db):
    # a live schema from before migration 022 has no id_gone: unknown IDs stay 404, not 500
    from catalogue.web.queries.common import is_gone
    catalogue_db.execute("create schema if not exists no_ids")
    catalogue_db.execute("set search_path = no_ids")
    try:
        assert is_gone(catalogue_db, "disc", 1) is False
    finally:
        catalogue_db.rollback()
        catalogue_db.execute("drop schema if exists no_ids")   # the rollback undid it already
        catalogue_db.commit()
