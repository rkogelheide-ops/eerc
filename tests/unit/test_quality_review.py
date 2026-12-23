# Review page of the quality sample (#261): one recording per view, clicks saved into the items CSV at once.

import json

from catalogue.quality_review import create_app
from catalogue.quality_sample import ITEM_COLUMNS, read_csv, write_csv

PERSON = {"name": "Erwin <Halletz>", "life": "1923–2008", "roles": ["composer", "performer"],
          "ids": {"gnd": "134396367"},
          "credits": [{"name": "Erwin Halletz", "role": "Music By", "source": "Discogs", "n": 1}]}


def line(rid, kind, key, data=None, batch="1", status=""):
    return {"batch": batch, "recording_id": rid, "era": "undated", "family": "generic", "source": "dnb",
            "kind": kind, "key": key, "label": f"{kind} {key}", "data": json.dumps(data or {}),
            "link": "http://x/1", "status": status, "verdict": "", "reason": "", "note": ""}


def sample():
    return [line("7", "recording", "", {"matrix_key": "k|A|1|", "unlinked": [
                 {"name": "Axel Mahrberg", "role": "Text", "source": "DNB", "n": 2}]}),
            line("7", "entry", "e", {"source": "DNB", "id": "1", "label": "Odeon", "number": "5",
                                     "matrix": "xB 1", "take": "", "side": "", "title": "Ave", "date": ""}),
            line("7", "person", "4685", PERSON),
            line("7", "work", "9", {"title": "Ave", "composer": "", "gnd": "", "authority": False,
                                    "source_titles": ["Ave"], "how": ["title only"], "also": [], "notes": []},
                 status="gone"),
            line("8", "entry", "f", {"source": "DNB", "id": "2", "label": "", "number": "", "matrix": "",
                                     "take": "", "side": "", "title": "", "date": ""}),
            line("9", "entry", "g", {"source": "DNB", "id": "3", "label": "", "number": "", "matrix": "",
                                     "take": "", "side": "", "title": "", "date": ""}, batch="2")]


def client(tmp_path, lines=None):
    path = tmp_path / "items.csv"
    write_csv(path, ITEM_COLUMNS, lines or sample())
    return create_app(path).test_client(), path


def test_recording_page_shows_sources_beside_eerc_escaped(tmp_path):
    c, _ = client(tmp_path)
    page = c.get("/r/7").get_data(as_text=True)
    assert "Erwin &lt;Halletz&gt;" in page and "<Halletz>" not in page
    assert "Music By" in page and "composer, performer" in page and "GND 134396367" in page
    assert "Not linked to a person" in page and "Axel Mahrberg" in page and "2×" in page
    assert "matrix <b>xB 1</b>" in page
    assert "<h2>Work</h2>" not in page                           # the gone work is not shown
    assert page.count("data-reason=") == 4                       # person reasons only
    assert "recording 1 of 2" in page and 'href="/r/8"' in page
    assert c.get("/r/99").status_code == 404


def test_verdict_reason_and_note_are_saved(tmp_path):
    c, path = client(tmp_path)
    res = c.post("/api/verdict", json={"i": 2, "verdict": "wrong"}).get_json()
    assert res["verdict"] == "wrong" and res["done"] is False
    c.post("/api/reason", json={"i": 2, "reason": "wrong_name"})
    c.post("/api/reason", json={"i": 2, "reason": "mixed"})
    c.post("/api/reason", json={"i": 2, "reason": "mixed"})      # second click takes it back
    c.post("/api/note", json={"i": 2, "note": "Discogs name"})
    saved = read_csv(path)[2]
    assert (saved["verdict"], saved["reason"], saved["note"]) == ("wrong", "wrong_name", "Discogs name")
    c.post("/api/verdict", json={"i": 2, "verdict": "ok"})         # a right verdict drops the reasons
    assert (read_csv(path)[2]["verdict"], read_csv(path)[2]["reason"]) == ("ok", "")
    assert c.post("/api/reason", json={"i": 1, "reason": "mixed"}).status_code == 400   # entries have none
    assert c.post("/api/verdict", json={"i": 1, "verdict": "merged"}).status_code == 400
    assert c.post("/api/verdict", json={"i": 0, "verdict": "ok"}).status_code == 404    # context line
    assert c.post("/api/verdict", json={"i": 3, "verdict": "ok"}).status_code == 404    # gone


def test_rest_right_fills_open_items_and_goes_to_the_next_open_recording(tmp_path):
    c, path = client(tmp_path)
    c.post("/api/verdict", json={"i": 2, "verdict": "unsure"})
    res = c.post("/api/rest-ok", json={"recording_id": "7"}).get_json()
    assert res["next"] == "/r/8"
    assert [l["verdict"] for l in read_csv(path)] == ["", "ok", "unsure", "", "", ""]
    overview = c.get("/").get_data(as_text=True)
    assert "Batch 1: 1 of 2 recordings checked" in overview and 'href="/r/8"' in overview
    c.post("/api/rest-ok", json={"recording_id": "8"})
    assert c.post("/api/rest-ok", json={"recording_id": "9"}).get_json()["next"] == "/"
    assert "All recordings are checked" in c.get("/").get_data(as_text=True)


def test_a_failed_save_changes_nothing(tmp_path, monkeypatch):
    c, path = client(tmp_path)
    store = c.application.config["STORE"]

    def locked():
        raise PermissionError("file is open in Excel")
    monkeypatch.setattr(store, "save", locked)
    assert c.post("/api/verdict", json={"i": 1, "verdict": "wrong"}).status_code == 503
    assert store.lines[1]["verdict"] == ""
    monkeypatch.undo()
    c.post("/api/verdict", json={"i": 2, "verdict": "ok"})
    assert [l["verdict"] for l in read_csv(path)][1:3] == ["", "ok"]   # the failed click never reaches the file


def test_bad_requests_and_unsafe_links(tmp_path):
    lines = sample()
    lines[1]["link"] = "javascript:alert(1)"
    c, _ = client(tmp_path, lines)
    assert c.post("/api/verdict", json={"i": "x", "verdict": "ok"}).status_code == 400
    assert c.post("/api/verdict", data="not json", content_type="application/json").status_code == 400
    assert "javascript:" not in c.get("/r/7").get_data(as_text=True)


def test_empty_file(tmp_path):
    c, _ = client(tmp_path, [line("7", "recording", "")])
    assert "no recordings to check" in c.get("/").get_data(as_text=True)
