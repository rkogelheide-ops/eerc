# Review page of the quality sample (#261): clicks are saved into the items CSV at once.

from catalogue.quality_review import create_app
from catalogue.quality_sample import ITEM_COLUMNS, read_csv, write_csv


def line(rid, kind, key, batch="1", status=""):
    return {"batch": batch, "recording_id": rid, "era": "undated", "family": "generic", "source": "dnb",
            "kind": kind, "key": key, "item": f"{kind} <{key}>", "detail": "why", "link": "http://x/1",
            "status": status, "verdict": "", "note": ""}


def client(tmp_path, lines):
    path = tmp_path / "items.csv"
    write_csv(path, ITEM_COLUMNS, lines)
    return create_app(path).test_client(), path


def test_batch_page_shows_items_escaped_and_person_buttons(tmp_path):
    c, _ = client(tmp_path, [line("7", "entry", "e"), line("7", "person", "p"), line("8", "work", "gone", status="gone")])
    page = c.get("/batch/1").get_data(as_text=True)
    assert "entry &lt;e&gt;" in page and "<e>" not in page
    assert page.count('data-v="merged"') == 1                # persons only
    assert "work &lt;gone&gt;" not in page                     # gone items are not shown
    assert "0 of 1" in page
    assert c.get("/batch/9").status_code == 404


def test_click_saves_verdict_and_clearing_works(tmp_path):
    c, path = client(tmp_path, [line("7", "entry", "e"), line("7", "person", "p")])
    res = c.post("/api/verdict", json={"i": 1, "verdict": "merged"}).get_json()
    assert res["verdict"] == "merged" and res["progress"] == {"recordings": 1, "done": 0}
    assert [l["verdict"] for l in read_csv(path)] == ["", "merged"]
    c.post("/api/verdict", json={"i": 1, "verdict": ""})
    assert [l["verdict"] for l in read_csv(path)] == ["", ""]
    assert c.post("/api/verdict", json={"i": 0, "verdict": "merged"}).status_code == 400   # not a person
    assert c.post("/api/verdict", json={"i": 5, "verdict": "ok"}).status_code == 404


def test_rest_ok_fills_only_open_items_and_notes_are_saved(tmp_path):
    c, path = client(tmp_path, [line("7", "entry", "e"), line("7", "work", "w"), line("8", "entry", "f")])
    c.post("/api/verdict", json={"i": 1, "verdict": "wrong"})
    res = c.post("/api/rest-ok", json={"recording_id": "7"}).get_json()
    assert res["changed"] == [0] and res["progress"] == {"recordings": 2, "done": 1}
    c.post("/api/note", json={"i": 1, "note": "GND duplicate"})
    saved = read_csv(path)
    assert [l["verdict"] for l in saved] == ["ok", "wrong", ""]
    assert saved[1]["note"] == "GND duplicate"
    assert "Batch 1</a>: 1 of 2" in c.get("/").get_data(as_text=True)
