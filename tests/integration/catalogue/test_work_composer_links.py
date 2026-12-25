# Rule W (#299) on the database: surname-only library credits linked to the composer of the
# work linked to the same mention, marked work_composer.

import pytest

from catalogue.work_composer_links import link_by_work
from tests.catalogue_helpers import World


@pytest.fixture
def world(catalogue_db):
    return World(catalogue_db)


def _wagner_side(world, name="Wagner", category="author", source="dnb"):
    wagner = world.person("Wagner, Richard", gnd="118594117")
    m = world.mention(world.recording(), source=source)
    c = world.credit(m, name, category)
    return wagner, m, c


def test_surname_credit_is_linked_to_the_work_composer(world):
    wagner, m, c = _wagner_side(world)
    world.work_link(m, world.work(wagner))
    counts = link_by_work(world.conn)
    assert counts["changed"] == 1 and counts["work_composer"] == 1 and counts["cleared"] == 0
    assert world.link(c) == (wagner, "work_composer", "composer")


def test_second_run_writes_nothing(world):
    wagner, m, c = _wagner_side(world)
    world.work_link(m, world.work(wagner))
    link_by_work(world.conn)
    again = link_by_work(world.conn)
    assert (again["changed"], again["cleared"], again["work_composer"]) == (0, 0, 1)
    assert world.link(c) == (wagner, "work_composer", "composer")


def test_authority_and_name_links_are_untouched(world):
    wagner, m, _ = _wagner_side(world)
    siegfried = world.person("Wagner, Siegfried", gnd="118628771")
    world.work_link(m, world.work(wagner))
    named = world.credit(m, "Wagner", "author")
    world.conn.execute("update mention_person set person_id = %s, link_method = 'unique_name', role_category ="
                       " 'composer' where mention_id = %s and position = %s", (siegfried, *named))
    linked = world.credit(m, "Wagner", "composer", siegfried)
    link_by_work(world.conn)
    assert world.link(named) == (siegfried, "unique_name", "composer")
    assert world.link(linked) == (siegfried, "authority", "composer")


def test_credits_with_authority_hints_are_untouched(world):
    wagner, m, _ = _wagner_side(world)
    world.work_link(m, world.work(wagner))
    hinted = world.credit(m, "Wagner", "author", hints=["gnd:x"])
    link_by_work(world.conn)
    assert world.link(hinted) == (None, None, "author")


def test_rejected_work_link_does_not_count(world):
    wagner, m, c = _wagner_side(world)
    world.work_link(m, world.work(wagner), status="rejected")
    link_by_work(world.conn)
    assert world.link(c) == (None, None, "author")


def test_excluded_work_link_method_does_not_count(world):
    wagner, m, c = _wagner_side(world)
    world.work_link(m, world.work(wagner), method="title_only")
    link_by_work(world.conn)
    assert world.link(c) == (None, None, "author")


def test_redirected_work_uses_the_surviving_composer(world):
    wagner, m, c = _wagner_side(world)
    ravel = world.person("Ravel, Maurice", gnd="118598279")
    survivor = world.work(wagner, "Survivor")
    world.work_link(m, world.work(ravel, "Merged away", redirect_to=survivor))
    link_by_work(world.conn)
    assert world.link(c) == (wagner, "work_composer", "composer")


def test_work_without_composer_person_gives_no_link(world):
    _, m, c = _wagner_side(world)
    world.work_link(m, world.work(None))
    counts = link_by_work(world.conn)
    assert counts["work_composer"] == 0
    assert world.link(c) == (None, None, "author")


def test_discography_credits_are_not_linked(world):
    wagner, m, c = _wagner_side(world, source="discogs")
    world.work_link(m, world.work(wagner))
    link_by_work(world.conn)
    assert world.link(c) == (None, None, "author")


def test_link_is_cleared_when_the_work_link_is_gone(world):
    wagner, m, c = _wagner_side(world)
    world.work_link(m, world.work(wagner))
    link_by_work(world.conn)
    world.conn.execute("delete from mention_work where mention_id = %s", (m,))
    counts = link_by_work(world.conn)
    assert counts["cleared"] == 1 and counts["work_composer"] == 0
    assert world.link(c) == (None, None, "author")


def test_lyricist_credit_keeps_its_category_when_cleared(world):
    wagner, m, c = _wagner_side(world, category="lyricist")
    world.conn.execute("update mention_person set role_term = 'Text' where (mention_id, position) = (%s, %s)", c)
    world.work_link(m, world.work(wagner))
    link_by_work(world.conn)
    assert world.link(c) == (wagner, "work_composer", "lyricist")
    world.conn.execute("delete from mention_work where mention_id = %s", (m,))
    link_by_work(world.conn)
    assert world.link(c) == (None, None, "lyricist")


def test_scope_limits_the_pass(world):
    wagner, first, c1 = _wagner_side(world)
    second = world.mention(world.recording())
    c2 = world.credit(second, "Wagner", "author")
    for m in (first, second):
        world.work_link(m, world.work(wagner))
    link_by_work(world.conn, {first})
    assert world.link(c1) == (wagner, "work_composer", "composer")
    assert world.link(c2) == (None, None, "author")


def test_without_commit_the_caller_can_roll_back(world):
    wagner, m, c = _wagner_side(world)
    world.work_link(m, world.work(wagner))
    world.conn.commit()
    assert link_by_work(world.conn, commit=False)["changed"] == 1
    world.conn.rollback()
    assert world.link(c) == (None, None, "author")


def test_dry_run_leaves_the_database_unchanged(world, catalogue_db_url, monkeypatch, capsys):
    from catalogue.work_composer_links import main
    monkeypatch.setenv("CATALOGUE_DATABASE_URL", catalogue_db_url)
    wagner, m, c = _wagner_side(world)
    world.work_link(m, world.work(wagner))
    world.conn.commit()
    assert main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "changed 1" in out and "work_composer 1" in out
    assert world.link(c) == (None, None, "author")


def test_without_dry_run_the_command_refuses(capsys):
    from catalogue.work_composer_links import main
    assert main([]) == 2
    assert "B3b" in capsys.readouterr().err


def test_dry_run_sample_limits_the_scope(world, catalogue_db_url, monkeypatch, capsys):
    from catalogue.work_composer_links import main
    monkeypatch.setenv("CATALOGUE_DATABASE_URL", catalogue_db_url)
    wagner = world.person("Wagner, Richard", gnd="118594117")
    for _ in range(3):
        m = world.mention(world.recording())
        world.credit(m, "Wagner", "author")
        world.work_link(m, world.work(wagner))
    world.conn.commit()
    assert main(["--dry-run", "--sample", "2"]) == 0
    assert "work_composer 2" in capsys.readouterr().out


def test_dry_run_checks_the_credit_sample_with_the_new_links(world, catalogue_db_url, monkeypatch, capsys, tmp_path):
    import json
    from catalogue.work_composer_links import main
    monkeypatch.setenv("CATALOGUE_DATABASE_URL", catalogue_db_url)
    wagner = world.person("Wagner, Richard", gnd="118594117")
    ravel = world.person("Ravel, Maurice", gnd="118598279")
    record = world.conn.execute("insert into source_record (source_id, external_id, payload, payload_hash)"
                                " select id, 'idn1', '{}', '' from source where code = 'dnb' returning id"
                                ).fetchone()["id"]
    m = world.conn.execute("insert into mention (source_record_id, normalizer_version) values (%s, 'test')"
                           " returning id", (record,)).fetchone()["id"]
    for position, name in ((1, "Wagner"), (2, "Ravel")):
        world.conn.execute("insert into mention_person (mention_id, position, name_as_credited, role_category,"
                           " source_text) values (%s, %s, %s, 'author', 'Wagner - Ravel')", (m, position, name))
    world.work_link(m, world.work(wagner))
    world.work_link(m, world.work(ravel, "Other"))
    world.conn.commit()
    sample = tmp_path / "sample.jsonl"
    sample.write_text(json.dumps({"idn": "idn1", "field": "245c", "text": "Wagner - Ravel", "credits": [
        {"name": "Wagner", "gnd": "118594117"}, {"name": "Ravel", "gnd": None}]}) + "\n", encoding="utf-8")
    assert main(["--dry-run", "--check-sample", str(sample)]) == 1
    out = capsys.readouterr().out
    assert "wrong 1" in out and "Ravel" in out and "missed 0" in out
    assert world.link((m, 1)) == (None, None, "author")
