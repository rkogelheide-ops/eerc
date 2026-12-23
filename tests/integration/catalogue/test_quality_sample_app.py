# Quality sample review app (#261): pages, saved clicks and the framed EERC page.

import json
from types import SimpleNamespace

import pytest

from catalogue.quality_sample.app import create_review_app
from catalogue.quality_sample.draw import draw, write_sample
from tests.integration.catalogue.test_quality_sample_db import fixture
from tests.integration.catalogue.test_recording_evidence_db import credit, recording_of


@pytest.fixture
def verdicts_path(tmp_path):
    return tmp_path / "verdicts.json"


@pytest.fixture
def sampled(catalogue_db, tmp_path):
    p, _ = fixture(catalogue_db)
    credit(catalogue_db, "a", None, None, name="Bruno Balz", role="lyricist", position=2)
    catalogue_db.commit()
    rid = recording_of(catalogue_db, "a")
    rows = [r for r in draw(catalogue_db, size=10, batches=1, seed="s") if r["recording_id"] == rid]
    rows[0]["rank"] = 1
    write_sample(tmp_path / "sample.json", rows)
    from catalogue.quality_sample.rows import review
    key = next(r.key for r in review(catalogue_db, rid).rows if r.kind == "person" and r.linked_id == p)
    return SimpleNamespace(rid=rid, person_key=key, sample_path=tmp_path / "sample.json")


@pytest.fixture
def app_client(catalogue_db_url, sampled, verdicts_path):
    app = create_review_app(catalogue_db_url, sampled.sample_path, verdicts_path)
    app.config["TESTING"] = True
    return app.test_client()


def test_index_lists_batches(app_client, sampled):
    html = app_client.get("/").get_data(as_text=True)
    assert "Batch 1" in html and 'href="/r/1"' in html


def test_page_shows_record_rows_and_site(app_client, sampled):
    html = app_client.get("/r/1").get_data(as_text=True)
    assert "1 · Entries" in html and "2 · Works" in html and "3 · People" in html
    assert f'src="/eerc/en/recording/{sampled.rid}"' in html and "<mark" in html
    assert "Should be Bruno Balz" not in html          # no candidate in this fixture
    assert "Person missing in EERC" in html and "Unlinked is right" in html
    assert "lyricist" not in html                       # site label "Lyrics", not the internal value


def test_unknown_rank_is_404(app_client, sampled):
    assert app_client.get("/r/99").status_code == 404


def test_click_saves_and_rejects_unknown(app_client, sampled, verdicts_path):
    key = sampled.person_key
    assert app_client.post("/r/1/item", json={"key": key, "verdict": "wrong", "reason": "x"}).status_code == 200
    assert json.loads(verdicts_path.read_text())["recordings"][str(sampled.rid)]["items"][key]["verdict"] == "wrong"
    assert app_client.post("/r/1/item", json={"key": "nope", "verdict": "right"}).status_code == 400
    assert app_client.post("/r/1/item", json={"key": key, "verdict": "mixed-up"}).status_code == 400


def test_saved_verdict_shows_selected(app_client, sampled):
    app_client.post("/r/1/item", json={"key": sampled.person_key, "verdict": "wrong"})
    html = app_client.get("/r/1").get_data(as_text=True)
    assert 'data-verdict="wrong" class="bad on"' in html


def test_rest_right_and_note(app_client, sampled, verdicts_path):
    app_client.post("/r/1/note", json={"note": "511 not read"})
    assert app_client.post("/r/1/rest").get_json() == {"open": 0}
    saved = json.loads(verdicts_path.read_text())["recordings"][str(sampled.rid)]
    assert saved["note"] == "511 not read" and {v["verdict"] for v in saved["items"].values()} == {"right"}
    assert "511 not read" in app_client.get("/r/1").get_data(as_text=True)


def test_eerc_page_can_be_framed(app_client, sampled):
    r = app_client.get(f"/eerc/en/recording/{sampled.rid}")
    assert r.status_code == 200 and "frame-ancestors 'self'" in r.headers["Content-Security-Policy"]


def test_verdicts_stay_under_the_drawn_id_after_a_merge(catalogue_db, catalogue_db_url, sampled, verdicts_path, tmp_path):
    # Next build: the drawn recording was merged into a new one.
    new = catalogue_db.execute("insert into recording (matrix_key, family, prefix, number, suffix)"
                               " values ('victor|A|999|', 'generic', 'A', '999', '') returning id").fetchone()["id"]
    catalogue_db.execute("update mention set recording_id = %s where recording_id = %s", (new, sampled.rid))
    catalogue_db.execute("insert into recording_redirect (old_id, new_id) values (%s, %s)", (sampled.rid, new))
    catalogue_db.commit()
    client = create_review_app(catalogue_db_url, sampled.sample_path, verdicts_path).test_client()
    assert "merged since" in client.get("/r/1").get_data(as_text=True)
    assert client.post("/r/1/item", json={"key": sampled.person_key, "verdict": "right"}).status_code == 200
    assert list(json.loads(verdicts_path.read_text())["recordings"]) == [str(sampled.rid)]


def test_person_and_work_rows_offer_not_on_this_recording(app_client, sampled, verdicts_path):
    from catalogue.quality_sample.app import buttons
    from catalogue.quality_sample.rows import Row
    for kind in ("person", "work"):
        for linked in (1, None):
            r = Row(key="k", kind=kind, label="X1", where="", text="", linked_id=linked, linked_name=None,
                    linked_detail="", shown_as="", why="", candidates=())
            assert any(b["verdict"] == "foreign" and b["css"] == "bad" for b in buttons(r)), (kind, linked)
    page = app_client.get("/r/1").get_data(as_text=True)
    assert "Not on this recording" in page
