from catalogue.importers import dnb
from catalogue.labels import default_registry
from rebuild.samples import (block_key, draw_label_blocks, draw_random, gate_labels, read_sample,
                             sampled_records, write_sample)
from tests.catalogue_helpers import FIXTURES


def test_random_sample_takes_the_share_of_every_source():
    keys = draw_random({"dnb": [f"dnb:{i}" for i in range(1000)], "bnf": [f"bnf:{i}" for i in range(100)]},
                       0.1, 195)
    assert sum(k.startswith("dnb:") for k in keys) == 100 and sum(k.startswith("bnf:") for k in keys) == 10


def test_label_blocks_take_whole_labels_and_skip_excluded():
    blocks = {"label:1": {"a", "b"}, "label:2": {"c"}, "label:3": {"d", "e", "f"}}
    keys = draw_label_blocks(blocks, 0.3, 195, exclude={"label:3"})
    assert keys in ({"a", "b"}, {"c"}, {"a", "b", "c"}) and not keys & {"d", "e", "f"}


def test_draws_are_repeatable_with_the_same_seed():
    sources = {"dnb": [f"dnb:{i}" for i in range(500)]}
    blocks = {f"label:{i}": {f"r{i}a", f"r{i}b"} for i in range(50)}
    assert draw_random(sources, 0.1, 195) == draw_random(sources, 0.1, 195)
    assert draw_label_blocks(blocks, 0.2, 195, set()) == draw_label_blocks(blocks, 0.2, 195, set())
    assert draw_random(sources, 0.1, 195) != draw_random(sources, 0.1, 196)


def test_block_key_prefers_family_then_label_then_raw_name():
    assert block_key("gramophone", 7, "HMV") == "family:gramophone"
    assert block_key(None, 7, "HMV") == "label:7"
    assert block_key(None, None, "  Odeon ") == "raw:odeon"
    assert block_key(None, None, None) == "none"


def test_gate_labels_resolve_the_gate_tables(tmp_path):
    (tmp_path / "table-02.csv").write_text("Titel,Label\nA,\n", encoding="utf-8")
    registry = default_registry()
    keys = gate_labels(tmp_path, registry, tables=("2", "F"))
    gramophone = registry.resolve("Gramophone")
    expected = block_key(gramophone.family, gramophone.label_id, "Gramophone")
    assert expected in keys and block_key(registry.resolve("Beka").family, registry.resolve("Beka").label_id,
                                          "Beka") in keys


def test_samples_round_trip_through_a_file(tmp_path):
    write_sample(tmp_path / "s.txt", {"dnb:2", "bnf:1"})
    assert (tmp_path / "s.txt").read_text(encoding="utf-8") == "bnf:1\ndnb:2\n"
    assert read_sample(tmp_path / "s.txt") == {"dnb:2", "bnf:1"}


def test_sampled_records_filter_the_fixture_harvest():
    keys = {"dnb:" + next(dnb.read(FIXTURES)).external_id}
    assert [r.external_id for r in sampled_records(dnb, FIXTURES, keys)] == [k[4:] for k in keys]


def test_connected_records_add_the_records_sharing_a_recording_or_a_disc(rebuild_url, fixture_store):
    from rebuild.db import connect_build
    from rebuild.samples import connected_records
    from tests.rebuild_helpers import build_through
    schema = build_through(rebuild_url, "b1", store=fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        _check_connected_records(conn, connected_records)


def _check_connected_records(today_conn, connected_records):
    row = today_conn.execute(
        "select m.recording_id, min(m.id) mention_id from mention m where m.recording_id is not null"
        " group by 1 having count(distinct m.source_record_id) > 1 limit 1").fetchone()
    expected = {r["k"] for r in today_conn.execute(
        "select s.code || ':' || r.external_id k from mention m join source_record r on r.id = m.source_record_id"
        " join source s on s.id = r.source_id where m.recording_id = %s", (row["recording_id"],))}
    found = connected_records(today_conn, {row["mention_id"]})
    assert len(expected) > 1 and expected <= found

