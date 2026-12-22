from datetime import date

import pytest

from catalogue.authorities.store import KINDS, AuthorityStore, StoreError, merge_entries


def test_put_get_save_reload(tmp_path):
    store = AuthorityStore(tmp_path)
    assert store.get("gnd-names", "1") == (None, False)
    store.put("gnd-names", "1", "One", date(2026, 12, 3))
    store.put("gnd-names", "2", None, date(2026, 12, 3))
    store.put("wikidata-by-gnd", "1", [{"wikidata": "Q1"}], date(2026, 12, 3))
    assert store.save() == {"gnd-names.json", "wikidata-by-gnd.json"}
    again = AuthorityStore(tmp_path)
    assert again.get("gnd-names", "1") == ("One", True)
    assert again.get("gnd-names", "2") == (None, True)
    assert again.entries("wikidata-by-gnd") == {"1": {"v": [{"wikidata": "Q1"}], "at": "2026-12-03"}}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["gnd-names.json", "wikidata-by-gnd.json"]


def test_due_lists_missing_then_oldest_capped(tmp_path):
    store = AuthorityStore(tmp_path)
    store.put("gnd-names", "mid", "M", date(2026, 6, 1))
    store.put("gnd-names", "old", "O", date(2026, 1, 1))
    store.put("gnd-names", "fresh", "F", date(2027, 5, 1))
    ids = ["fresh", "new", "mid", "old", "new"]
    assert store.due("gnd-names", ids, date(2027, 6, 1), max_age_days=180, refresh_cap=1) == ["new", "old"]
    assert store.due("gnd-names", ids, date(2027, 6, 1), max_age_days=180, refresh_cap=5) == ["new", "old", "mid"]


def test_merge_keeps_newer_entry():
    ours = {"a": {"v": 1, "at": "2026-12-03"}, "b": {"v": 1, "at": "2026-01-01"}, "c": {"v": 1, "at": "2026-05-05"}}
    theirs = {"a": {"v": 2, "at": "2026-01-01"}, "b": {"v": 2, "at": "2026-12-03"}, "c": {"v": 2, "at": "2026-05-05"},
              "d": {"v": 2, "at": "2026-01-01"}}
    assert merge_entries(ours, theirs) == {"a": {"v": 1, "at": "2026-12-03"}, "b": {"v": 2, "at": "2026-12-03"},
                                           "c": {"v": 1, "at": "2026-05-05"}, "d": {"v": 2, "at": "2026-01-01"}}


def test_broken_file_raises(tmp_path):
    (tmp_path / "gnd-names.json").write_text("{", encoding="utf-8")
    with pytest.raises(StoreError):
        AuthorityStore(tmp_path)


def test_missing_folder_is_an_empty_store(tmp_path):
    store = AuthorityStore(tmp_path / "nothing" / "here")
    assert store.is_empty()
    store.put("wikidata-labels", "Q1", "Caruso", date(2026, 12, 3))
    assert not store.is_empty()


def test_save_writes_only_changed_files(tmp_path):
    store = AuthorityStore(tmp_path)
    store.put("gnd-names", "1", "One", date(2026, 12, 3))
    store.save()
    assert store.save() == set()
    store.put("wikidata-labels", "Q1", "L", date(2026, 12, 3))
    assert store.save() == {"wikidata-labels.json"}
    assert set(KINDS) == {"wikidata-by-gnd", "wikidata-by-bnf", "wikidata-by-isni", "wikidata-by-discogs",
                          "wikidata-by-sbn", "gnd-names", "wikidata-labels", "gnd-failures", "gnd-profiles",
                          "wikidata-genders"}


def test_remove_drops_an_entry(tmp_path):
    store = AuthorityStore(tmp_path)
    store.put("gnd-failures", "1", "HTTP 500", date(2026, 12, 3))
    store.save()
    store.remove("gnd-failures", "1")
    store.remove("gnd-failures", "2")                                # absent: nothing happens
    assert store.save() == {"gnd-failures.json"}
    assert AuthorityStore(tmp_path).get("gnd-failures", "1") == (None, False)
