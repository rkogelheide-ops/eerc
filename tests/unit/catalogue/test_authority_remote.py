import json

import pytest

from catalogue.authorities import remote
from tests.fake_blob import FakeClient


def entries(**ids):
    return {k: {"v": v, "at": "2026-12-03"} for k, v in ids.items()}


def blob(client, name):
    return json.loads(client.blobs[remote.PREFIX + name])


def test_download_returns_etags_and_none_for_missing(tmp_path):
    client = FakeClient({"authorities/gnd-names.json": json.dumps(entries(a="A")).encode(), "other/x": b"1"})
    etags = remote.download(client, tmp_path)
    assert etags["gnd-names.json"] == client.etag("authorities/gnd-names.json")
    assert etags["wikidata-labels.json"] is None
    assert json.loads((tmp_path / "gnd-names.json").read_text(encoding="utf-8")) == entries(a="A")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["gnd-names.json"]


def test_upload_creates_then_updates(tmp_path):
    client = FakeClient({})
    etags = remote.download(client, tmp_path)
    (tmp_path / "gnd-names.json").write_text(json.dumps(entries(a="A")), encoding="utf-8")
    etags = remote.upload(client, tmp_path, etags, ["gnd-names.json"])
    assert blob(client, "gnd-names.json") == entries(a="A")
    (tmp_path / "gnd-names.json").write_text(json.dumps(entries(a="A", b="B")), encoding="utf-8")
    etags = remote.upload(client, tmp_path, etags, ["gnd-names.json"])
    assert blob(client, "gnd-names.json") == entries(a="A", b="B")
    assert etags["gnd-names.json"] == client.etag("authorities/gnd-names.json")


def test_conflict_merges_and_retries(tmp_path):
    client = FakeClient({"authorities/gnd-names.json": json.dumps(entries(a="A")).encode()})
    etags = remote.download(client, tmp_path)
    client.touch("authorities/gnd-names.json", json.dumps(entries(a="A", b="B")).encode())   # another writer
    (tmp_path / "gnd-names.json").write_text(json.dumps(entries(a="A", c="C")), encoding="utf-8")
    etags = remote.upload(client, tmp_path, etags, ["gnd-names.json"])
    assert blob(client, "gnd-names.json") == entries(a="A", b="B", c="C")
    assert json.loads((tmp_path / "gnd-names.json").read_text(encoding="utf-8")) == entries(a="A", b="B", c="C")


def test_conflict_on_create_merges_too(tmp_path):
    client = FakeClient({})
    etags = remote.download(client, tmp_path)
    client.touch("authorities/gnd-names.json", json.dumps(entries(b="B")).encode())
    (tmp_path / "gnd-names.json").write_text(json.dumps(entries(c="C")), encoding="utf-8")
    remote.upload(client, tmp_path, etags, ["gnd-names.json"])
    assert blob(client, "gnd-names.json") == entries(b="B", c="C")


def test_gives_up_after_three_conflicts(tmp_path):
    client = FakeClient({"authorities/gnd-names.json": b"{}"})
    etags = remote.download(client, tmp_path)
    client.touch_on_every_upload("authorities/gnd-names.json")
    (tmp_path / "gnd-names.json").write_text(json.dumps(entries(c="C")), encoding="utf-8")
    with pytest.raises(remote.StoreConflict):
        remote.upload(client, tmp_path, etags, ["gnd-names.json"])
