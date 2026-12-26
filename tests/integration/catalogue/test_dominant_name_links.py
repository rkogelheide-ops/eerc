# The dominant name rule (#364) on the database: open credits linked to the person who holds nearly
# all authority credits written the same way, marked dominant_name.

import pytest

from catalogue.dominant_name_links import link_by_dominance
from tests.catalogue_helpers import World


@pytest.fixture
def world(catalogue_db):
    return World(catalogue_db)


def _known(world, name, credit, category, n=3, **ids) -> int:
    """A person with n authority credits written as `credit`."""
    person = world.person(name, **ids)
    for _ in range(n):
        world.elsewhere(person, credit, category)
    return person


def _berlin(world):
    berlin = _known(world, "Berlin, Irving", "Irving Berlin", "composer", n=60, gnd="118509624")
    _known(world, "I. Berlin", "I. Berlin", "composer", n=1, discogs="153947")
    return berlin


def _set_link(world, credit, person, method):
    world.conn.execute("update mention_person set person_id = %s, link_method = %s"
                       " where (mention_id, position) = (%s, %s)", (person, method, *credit))


def _strauss(world):
    """Johann holds "Joh. Strauss"; Josef once stands as "Johann Strauss", so he fits "Joh." too."""
    johann = _known(world, "Strauss, Johann", "Joh. Strauss", "composer", gnd="118618997")
    josef = _known(world, "Strauss, Josef", "Johann Strauss", "composer", n=1, gnd="118755285")
    return johann, josef


def test_dominant_person_is_linked_despite_a_stray_entry(world):
    berlin = _berlin(world)
    credit = world.credit(world.mention(world.recording()), "Irving Berlin", "author")
    counts = link_by_dominance(world.conn)
    assert (counts["dominant_name"], counts["changed"], counts["cleared"], counts["credits"]) == (1, 1, 0, 1)
    assert world.link(credit) == (berlin, "dominant_name", "composer")


def test_discogs_credits_are_linked_too(world):
    berlin = _berlin(world)
    credit = world.credit(world.mention(world.recording(), source="discogs"), "Irving Berlin", "composer")
    link_by_dominance(world.conn)
    assert world.link(credit) == (berlin, "dominant_name", "composer")


def test_role_kinds_are_separate(world):
    _berlin(world)
    credit = world.credit(world.mention(world.recording()), "Irving Berlin", "vocal")
    link_by_dominance(world.conn)
    assert world.link(credit) == (None, None, "vocal")


def test_other_links_hints_and_ensembles_are_untouched(world):
    _berlin(world)
    other = world.person("Someone Else", gnd="1")
    m = world.mention(world.recording())
    by_name = world.credit(m, "Irving Berlin", "author")
    _set_link(world, by_name, other, "unique_name")
    by_authority = world.credit(m, "Irving Berlin", "composer", other)
    hinted = world.credit(m, "Irving Berlin", "author", hints=["gnd:x"])
    ensemble = world.credit(m, "Irving Berlin", "ensemble")
    link_by_dominance(world.conn)
    assert world.link(by_name) == (other, "unique_name", "author")
    assert world.link(by_authority) == (other, "authority", "composer")
    assert world.link(hinted) == (None, None, "author")
    assert world.link(ensemble) == (None, None, "ensemble")


def test_name_links_are_no_evidence(world):
    berlin = world.person("Berlin, Irving", gnd="118509624")
    for _ in range(10):
        _set_link(world, world.credit(world.mention(world.recording()), "Irving Berlin", "composer"), berlin,
                  "unique_name")
    credit = world.credit(world.mention(world.recording()), "Irving Berlin", "author")
    link_by_dominance(world.conn)
    assert world.link(credit) == (None, None, "author")


def test_composer_of_the_work_contradicts(world):
    johann, josef = _strauss(world)
    side, control = world.mention(world.recording()), world.mention(world.recording())
    credit, free = world.credit(side, "Joh. Strauss", "author"), world.credit(control, "Joh. Strauss", "author")
    world.work_link(side, world.work(josef))
    counts = link_by_dominance(world.conn)
    assert counts["contradicted"] == 1
    assert world.link(credit) == (None, None, "author")
    assert world.link(free) == (johann, "dominant_name", "composer")


def test_person_on_the_recording_contradicts(world):
    johann, josef = _strauss(world)
    recording = world.recording()
    world.credit(world.mention(recording, source="slub"), "Strauss, Josef", "composer", josef)
    credit = world.credit(world.mention(recording), "Joh. Strauss", "author")
    counts = link_by_dominance(world.conn)
    assert counts["contradicted"] == 1
    assert world.link(credit) == (None, None, "author")


def test_mention_without_recording_is_linked(world):
    berlin = _berlin(world)
    credit = world.credit(world.mention(None), "Irving Berlin", "author")
    link_by_dominance(world.conn)
    assert world.link(credit) == (berlin, "dominant_name", "composer")


def test_link_is_cleared_when_the_evidence_is_gone(world):
    berlin = _berlin(world)
    credit = world.credit(world.mention(world.recording()), "Irving Berlin", "author")
    link_by_dominance(world.conn)
    world.conn.execute("delete from mention_person where person_id = %s and link_method = 'authority'", (berlin,))
    counts = link_by_dominance(world.conn)
    assert (counts["cleared"], counts["dominant_name"]) == (1, 0)
    assert world.link(credit) == (None, None, "author")


def test_second_run_writes_nothing(world):
    berlin = _berlin(world)
    credit = world.credit(world.mention(world.recording()), "Irving Berlin", "author")
    link_by_dominance(world.conn)
    again = link_by_dominance(world.conn)
    assert (again["changed"], again["cleared"], again["dominant_name"]) == (0, 0, 1)
    assert world.link(credit) == (berlin, "dominant_name", "composer")


def test_scope_limits_the_pass(world):
    berlin = _berlin(world)
    first, second = world.mention(world.recording()), world.mention(world.recording())
    c1, c2 = (world.credit(m, "Irving Berlin", "author") for m in (first, second))
    link_by_dominance(world.conn, {first})
    assert world.link(c1) == (berlin, "dominant_name", "composer")
    assert world.link(c2) == (None, None, "author")


def test_without_commit_the_caller_can_roll_back(world):
    _berlin(world)
    credit = world.credit(world.mention(world.recording()), "Irving Berlin", "author")
    world.conn.commit()
    assert link_by_dominance(world.conn, commit=False)["changed"] == 1
    world.conn.rollback()
    assert world.link(credit) == (None, None, "author")


def test_without_write_nothing_changes(world):
    _berlin(world)
    credit = world.credit(world.mention(world.recording()), "Irving Berlin", "author")
    counts = link_by_dominance(world.conn, commit=False, write=False)
    assert counts["changed"] == 1
    assert world.link(credit) == (None, None, "author")


# ------------------------------------------------------------------ dry run

@pytest.fixture
def cli(catalogue_db_url, monkeypatch):
    from catalogue.dominant_name_links import main
    monkeypatch.setenv("CATALOGUE_DATABASE_URL", catalogue_db_url)
    return main


def test_dry_run_leaves_the_database_unchanged(world, cli, capsys):
    _berlin(world)
    credit = world.credit(world.mention(world.recording()), "Irving Berlin", "author")
    world.conn.commit()
    assert cli(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "dominant_name 1" in out and "changed 1" in out
    assert world.link(credit) == (None, None, "author")


def test_without_dry_run_the_command_refuses(cli, capsys):
    assert cli([]) == 2
    assert "B3c" in capsys.readouterr().err


def test_dry_run_sample_limits_the_scope(world, cli, capsys):
    _berlin(world)
    for _ in range(3):
        world.credit(world.mention(world.recording()), "Irving Berlin", "author")
    world.conn.commit()
    assert cli(["--dry-run", "--sample", "2"]) == 0
    assert "dominant_name 2" in capsys.readouterr().out


def test_agreement_compares_with_links_found_another_way(world, cli, capsys):
    berlin = _berlin(world)
    verdi = _known(world, "Verdi, Giuseppe", "Verdi", "composer", gnd="118626523")
    double = world.person("Irving Berlin", discogs="9")   # a duplicate entry with the same name agrees
    m = world.mention(world.recording())
    _set_link(world, world.credit(m, "Irving Berlin", "composer"), berlin, "recording_context")
    _set_link(world, world.credit(m, "Irving Berlin", "composer"), double, "recording_context")
    _set_link(world, world.credit(m, "Verdi", "composer"), berlin, "work_composer")
    world.conn.commit()
    assert cli(["--dry-run", "--agreement"]) == 0
    out = capsys.readouterr().out
    assert "full n 2 agree 100.0 %" in out and "surname n 1 agree 0.0 %" in out
    assert verdi != berlin


def test_review_writes_a_repeatable_random_sample(world, cli, tmp_path):
    import csv
    berlin = _berlin(world)
    for _ in range(105):
        world.credit(world.mention(world.recording()), "Irving Berlin", "author")
    world.conn.commit()
    files = [tmp_path / "a.csv", tmp_path / "b.csv"]
    for file in files:
        assert cli(["--dry-run", "--review", str(file)]) == 0
    assert files[0].read_bytes() == files[1].read_bytes()
    with open(files[0], encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 100
    assert list(rows[0]) == ["source", "external_id", "mention_id", "title", "name", "category", "group", "person_id",
                             "person_name", "birth", "gnd", "wikidata", "credits", "share"]
    assert (rows[0]["person_id"], rows[0]["group"], rows[0]["credits"]) == (str(berlin), "full", "60")


def test_dry_run_checks_the_credit_sample_with_the_new_links(world, cli, capsys, tmp_path):
    import json
    _berlin(world)
    record = world.conn.execute("insert into source_record (source_id, external_id, payload, payload_hash)"
                                " select id, 'idn1', '{}', '' from source where code = 'dnb' returning id"
                                ).fetchone()["id"]
    m = world.conn.execute("insert into mention (source_record_id, normalizer_version) values (%s, 'test')"
                           " returning id", (record,)).fetchone()["id"]
    world.conn.execute("insert into mention_person (mention_id, position, name_as_credited, role_category,"
                       " source_text) values (%s, 1, 'Irving Berlin', 'author', 'Irving Berlin')", (m,))
    world.conn.commit()
    sample = tmp_path / "sample.jsonl"
    for gnd, code, text in (("118509624", 0, "wrong 0 missed 0"), (None, 1, "wrong 1")):
        sample.write_text(json.dumps({"idn": "idn1", "field": "245c", "text": "Irving Berlin", "credits": [
            {"name": "Irving Berlin", "gnd": gnd}]}) + "\n", encoding="utf-8")
        assert cli(["--dry-run", "--check-sample", str(sample)]) == code
        assert text in capsys.readouterr().out
