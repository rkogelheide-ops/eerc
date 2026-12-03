import json
import os
from datetime import date, datetime

from catalogue.authorities.store import AuthorityStore
from catalogue.authorities.takeover import take_over

SHA = "a" * 40


def write(path, data, day=date(2026, 12, 1)):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data) if not isinstance(data, str) else data, encoding="utf-8")
    stamp = datetime(day.year, day.month, day.day, 12).timestamp()
    os.utime(path, (stamp, stamp))


def b(qid, **values):
    row = {"item": {"value": f"http://www.wikidata.org/entity/{qid}"}}
    row.update({k: {"value": v} for k, v in values.items()})
    return row


def answer(*bindings):
    return {"results": {"bindings": list(bindings)}}


def test_found_items_filed_under_every_value(tmp_path):
    old = tmp_path / "old"
    write(old / "gnd" / f"gnd-{SHA}.json", answer(b("Q1", gnd="1"), b("Q1", gnd="2", viaf="9")))
    write(old / "discogs" / f"discogs-{'b' * 40}.json", answer(b("Q5", discogs="50", gnd="5")))
    store = AuthorityStore(tmp_path / "store")
    counts = take_over(store, [old])
    for gnd in ("1", "2"):
        value, present = store.get("wikidata-by-gnd", gnd)
        assert present and [i["wikidata"] for i in value] == ["Q1"] and value[0]["viaf"] == ["9"]
    assert store.get("wikidata-by-discogs", "50")[0][0]["gnd"] == ["5"]
    assert store.get("wikidata-by-gnd", "5") == (None, False)   # filed only under the looked-up type
    assert store.entries("wikidata-by-gnd")["1"]["at"] == "2026-12-01"
    assert counts["wikidata-by-gnd"] == 2 and counts["wikidata-by-discogs"] == 1


def test_isni_values_normalised(tmp_path):
    write(tmp_path / "isni" / f"isni-{SHA}.json", answer(b("Q7", isni="0000 0001 2345 6789")))
    store = AuthorityStore(tmp_path / "store")
    take_over(store, [tmp_path / "isni"])
    assert store.get("wikidata-by-isni", "0000000123456789")[1]


def test_name_files_and_map_taken_over_with_null(tmp_path):
    old = tmp_path / "person-names"
    write(old / "gnd-names.json", {"1": "One", "2": None})
    write(old / "gnd-3.json", {"name": "Three"})
    write(old / "gnd-4.json", {"name": None})
    write(old / "wikidata-Q9.json", {"name": None})
    write(old / "wikidata-Q8.json", {"name": "Acht"})
    store = AuthorityStore(tmp_path / "store")
    take_over(store, [old])
    assert {k: v["v"] for k, v in store.entries("gnd-names").items()} == {"1": "One", "2": None, "3": "Three",
                                                                          "4": None}
    assert {k: v["v"] for k, v in store.entries("wikidata-labels").items()} == {"Q9": None, "Q8": "Acht"}


def test_labels_taken_over_without_null(tmp_path):
    write(tmp_path / f"labels-{SHA}.json", answer(b("Q1", de="Caruso"), b("Q2")))
    store = AuthorityStore(tmp_path / "store")
    take_over(store, [tmp_path])
    assert store.get("wikidata-labels", "Q1") == ("Caruso", True)
    assert store.get("wikidata-labels", "Q2") == (None, False)


def test_no_empty_answers_invented(tmp_path):
    write(tmp_path / "gnd" / f"gnd-{SHA}.json", answer())
    store = AuthorityStore(tmp_path / "store")
    take_over(store, [tmp_path])
    assert store.entries("wikidata-by-gnd") == {}


def test_newer_store_entry_wins(tmp_path):
    write(tmp_path / "old" / "gnd-names.json", {"1": "Old"}, day=date(2026, 11, 1))
    store = AuthorityStore(tmp_path / "store")
    store.put("gnd-names", "1", "New", date(2026, 12, 3))
    store.put("gnd-names", "2", "Older", date(2026, 1, 1))
    write(tmp_path / "old" / "gnd-2.json", {"name": "Taken"}, day=date(2026, 11, 1))
    take_over(store, [tmp_path / "old"])
    assert store.get("gnd-names", "1") == ("New", True)
    assert store.get("gnd-names", "2") == ("Taken", True)


def test_broken_file_is_skipped(tmp_path):
    write(tmp_path / "gnd-names.json", "{")
    write(tmp_path / "gnd-1.json", {"name": "One"})
    store = AuthorityStore(tmp_path / "store")
    counts = take_over(store, [tmp_path])
    assert counts["skipped"] == 1 and store.get("gnd-names", "1") == ("One", True)
