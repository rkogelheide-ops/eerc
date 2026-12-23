"""Browser test of the quality sample review page (#261): typed text is saved without leaving the field."""

import json
import os
import threading

import pytest
from playwright.sync_api import expect
from werkzeug.serving import make_server

from catalogue.quality_sample.app import create_review_app
from tests.integration.catalogue.test_quality_sample_app import sampled, verdicts_path  # noqa: F401


@pytest.fixture
def review_url(sampled, verdicts_path):  # noqa: F811
    app = create_review_app(os.environ["CATALOGUE_DATABASE_URL"], sampled.sample_path, verdicts_path)
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    thread.join()
    server.server_close()


def test_note_and_reason_are_saved_while_typing(page, review_url, sampled, verdicts_path):  # noqa: F811
    page.goto(f"{review_url}/r/1")
    page.locator("#note").type("511 not read")
    item = page.locator(f'.item[data-key="{sampled.person_key}"]')
    item.locator("button", has_text="Wrong person").click()
    expect(item.locator(".reason input")).to_be_visible()   # opens once the click is saved
    item.locator(".reason input").type("other singer")
    page.wait_for_timeout(1500)          # no blur, no change event: still saved
    page.goto("about:blank")
    saved = json.loads(verdicts_path.read_text())["recordings"][str(sampled.rid)]
    assert saved["note"] == "511 not read"
    assert saved["items"][sampled.person_key] == {"verdict": "wrong", "reason": "other singer"}


def test_a_new_verdict_keeps_the_typed_reason(page, review_url, sampled, verdicts_path):  # noqa: F811
    page.goto(f"{review_url}/r/1")
    item = page.locator(f'.item[data-key="{sampled.person_key}"]')
    item.locator("button", has_text="Wrong person").click()
    expect(item.locator(".reason input")).to_be_visible()
    item.locator(".reason input").type("page mixes two")
    page.wait_for_timeout(1500)
    item.locator("button", has_text="Right, but the page mixes several people").click()
    page.wait_for_timeout(500)
    saved = json.loads(verdicts_path.read_text())["recordings"][str(sampled.rid)]
    assert saved["items"][sampled.person_key] == {"verdict": "mixed", "reason": "page mixes two"}
