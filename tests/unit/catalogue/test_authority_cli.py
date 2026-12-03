import json

from catalogue.authorities import __main__ as cli
from catalogue.authorities.store import AuthorityStore
from tests.fake_blob import FakeClient

SHA = "c" * 40


def test_cli_parses_kinds_and_limit():
    args = cli.parser().parse_args(["fetch", "--kinds", "gnd", "names", "--limit", "2000"])
    assert (args.command, args.kinds, args.limit) == ("fetch", ["gnd", "names"], 2000)
    args = cli.parser().parse_args(["fetch"])
    assert (args.kinds, args.limit, str(args.dir)) == (list(cli.STEPS), None, str(cli.DEFAULT_STORE))
    args = cli.parser().parse_args(["takeover", "--container", "D:/old", "old2"])
    assert args.container and [str(f) for f in args.folders] == ["D:/old", "old2"]


def test_fetch_uploads_checkpoints_and_result(tmp_path, monkeypatch):
    client = FakeClient({"authorities/gnd-names.json": json.dumps({"0": {"v": "Zero", "at": "2026-12-01"}}).encode()})
    uploads = []
    original = cli.remote.upload
    monkeypatch.setattr(cli.remote, "upload", lambda *a, **k: uploads.append(1) or original(*a, **k))

    def fake_fetch(conn, store, *, today, steps, limit, checkpoint):
        assert store.get("gnd-names", "0") == ("Zero", True) and steps == ["names"] and limit == 5
        store.put("gnd-names", "1", "One", today)
        store.save()
        checkpoint()
        store.put("gnd-names", "2", "Two", today)
        store.save()
        checkpoint()
        return {"names": {"asked": 2, "stored": 2, "failed": 0}}

    monkeypatch.setattr(cli, "fetch_authorities", fake_fetch)
    cli.run_fetch(client, tmp_path, steps=["names"], limit=5, conn=object())
    stored = json.loads(client.blobs["authorities/gnd-names.json"])
    assert sorted(stored) == ["0", "1", "2"]
    assert len(uploads) == 2


def test_takeover_from_container_and_folders(tmp_path):
    answer = {"results": {"bindings": [{"item": {"value": "http://www.wikidata.org/entity/Q1"},
                                        "gnd": {"value": "1"}}]}}
    client = FakeClient({f"gnd/gnd-{SHA}.json": json.dumps(answer).encode(),
                         "person-names/gnd-names.json": b'{"1": "One"}',
                         "harvest-like/other.json": b"{}"})
    local = tmp_path / "local"
    local.mkdir()
    (local / "gnd-2.json").write_text('{"name": "Two"}', encoding="utf-8")
    counts = cli.run_takeover(client, tmp_path / "store", [local], container=True)
    assert counts["gnd-names"] == 2 and counts["wikidata-by-gnd"] == 1
    names = json.loads(client.blobs["authorities/gnd-names.json"])
    assert {k: v["v"] for k, v in names.items()} == {"1": "One", "2": "Two"}
    assert names["1"]["at"] == client.modified.date().isoformat()
    assert AuthorityStore(tmp_path / "store").get("wikidata-by-gnd", "1")[1]


def test_pull_downloads_the_store(tmp_path):
    client = FakeClient({"authorities/wikidata-labels.json": b'{"Q1": {"v": "L", "at": "2026-12-03"}}'})
    cli.main(["pull", "--dir", str(tmp_path)], client=client)
    assert AuthorityStore(tmp_path).get("wikidata-labels", "Q1") == ("L", True)
