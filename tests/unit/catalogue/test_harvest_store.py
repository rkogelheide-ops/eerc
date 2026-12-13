import pytest

from catalogue.harvest_store import HarvestError, download_harvest, sync_down, sync_up
from tests.fake_blob import FakeClient


def test_rejects_bad_date(tmp_path):
    with pytest.raises(HarvestError, match="date"):
        download_harvest(FakeClient({}), "30.11.2026", "dnb", tmp_path)


def test_rejects_unknown_source(tmp_path):
    with pytest.raises(HarvestError, match="source"):
        download_harvest(FakeClient({}), "2026-11-30", "nope", tmp_path)


def test_import_missing_folder_fails_before_database(tmp_path):
    client = FakeClient({"2026-11-30/bnf_records.jsonl": b"{}"})
    with pytest.raises(HarvestError, match="dnb_records_full.jsonl"):
        download_harvest(client, "2026-11-30", "dnb", tmp_path)
    assert client.downloaded == []          # checked before any download


def test_one_missing_file_stops_before_any_download(tmp_path):
    client = FakeClient({"2026-11-30/slub_index.json": b"{}"})
    with pytest.raises(HarvestError, match="slub_persons.jsonl"):
        download_harvest(client, "2026-11-30", "slub", tmp_path)
    assert client.downloaded == []


def test_downloads_required_files_only(tmp_path):
    client = FakeClient({"2026-11-30/slub_index.json": b"{}", "2026-11-30/slub_persons.jsonl": b"",
                         "2026-11-30/other.txt": b"x", "2026-11-29/slub_index.json": b"old"})
    paths = download_harvest(client, "2026-11-30", "slub", tmp_path)
    assert sorted(p.name for p in paths) == ["slub_index.json", "slub_persons.jsonl"]
    assert (tmp_path / "slub_index.json").read_bytes() == b"{}"


def test_failed_download_raises_harvest_error(tmp_path):
    client = FakeClient({"2026-11-30/slub_index.json": b"{}", "2026-11-30/slub_persons.jsonl": b""})
    client.fail_on("slub_persons.jsonl")
    with pytest.raises(HarvestError, match="slub_persons.jsonl"):
        download_harvest(client, "2026-11-30", "slub", tmp_path)


def test_sync_down_copies_missing_files_with_their_folders(tmp_path):
    (tmp_path / "gnd").mkdir()
    (tmp_path / "gnd" / "a.json").write_bytes(b"local")
    client = FakeClient({"gnd/a.json": b"remote", "gnd/b.json": b"new", "isni/c.json": b"c"})
    assert sync_down(client, tmp_path) == 2
    assert (tmp_path / "gnd" / "a.json").read_bytes() == b"local"   # existing files kept
    assert (tmp_path / "gnd" / "b.json").read_bytes() == b"new"
    assert (tmp_path / "isni" / "c.json").read_bytes() == b"c"


def test_sync_up_uploads_only_new_files(tmp_path):
    (tmp_path / "gnd").mkdir()
    (tmp_path / "gnd" / "a.json").write_bytes(b"a")
    (tmp_path / "gnd" / "b.json").write_bytes(b"b")
    client = FakeClient({"gnd/a.json": b"a"})
    assert sync_up(client, tmp_path) == 1
    assert client.uploaded == ["gnd/b.json"]


def test_sync_down_skips_what_the_filter_says(tmp_path):
    client = FakeClient({"x/a.json": b"a", "x/b.json": b"b"})
    assert sync_down(client, tmp_path, "x/", skip=lambda name: name.endswith("a.json")) == 1
    assert sorted(p.name for p in (tmp_path / "x").iterdir()) == ["b.json"]


def test_sync_up_replaces_the_named_files(tmp_path):
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "map.json").write_bytes(b"new")
    (tmp_path / "x" / "old.json").write_bytes(b"old")
    client = FakeClient({"x/map.json": b"stale", "x/old.json": b"old"})
    assert sync_up(client, tmp_path, "x/", replace={"x/map.json"}) == 1
    assert client.blobs["x/map.json"] == b"new"
    assert client.uploaded == ["x/map.json"]


def test_sbn_needs_records_and_done_marker(tmp_path):
    client = FakeClient({"2026-12-13/sbn_records.jsonl": b""})
    with pytest.raises(HarvestError, match="sbn_done.json"):
        download_harvest(client, "2026-12-13", "sbn", tmp_path)
