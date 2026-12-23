"""Local review app of the quality sample (#261): one page per sampled recording with the raw
source records, the real EERC page (the website app mounted under /eerc, shown in an iframe) and
click verdicts per entry, title and name. Reads the database only; verdicts go to a JSON file."""

import threading
from pathlib import Path

from flask import Flask, abort, jsonify, render_template, request
from flask_babel import Babel
from werkzeug.middleware.dispatcher import DispatcherMiddleware

from catalogue.db import connect
from catalogue.quality_sample.draw import read_sample
from catalogue.quality_sample.rows import review
from catalogue.quality_sample.verdicts import TICK_FIELDS, VERDICTS, VerdictFile, open_rows, rest_right

READ_ONLY = "-c statement_timeout=60000 -c default_transaction_read_only=on"
EERC_PREFIX = "/eerc"


def frame_self(wsgi_app):
    """The website forbids framing (frame-ancestors 'none'); inside this local app it may be
    framed by the review page of the same origin."""
    def app(environ, start_response):
        def start(status, headers, exc_info=None):
            headers = [(k, v.replace("frame-ancestors 'none'", "frame-ancestors 'self'"))
                       if k.lower() == "content-security-policy" else (k, v) for k, v in headers]
            return start_response(status, headers, exc_info)
        return wsgi_app(environ, start)
    return app


def buttons(row) -> list[dict]:
    """The verdict buttons of a row: verdict, text, css class, target (should-be candidate)."""
    unsure = {"verdict": "unsure", "text": "Unsure", "css": "un"}
    foreign = {"verdict": "foreign", "text": "Not on this recording", "css": "bad"}
    should = [{"verdict": "should", "text": f"Should be {c.name} ({c.id})", "css": "bad", "target": c.id}
              for c in row.candidates]
    if row.kind == "entry":
        return [{"verdict": "right", "text": "Belongs", "css": "ok"},
                {"verdict": "wrong", "text": "Doesn't belong", "css": "bad"}, unsure]
    if row.kind == "work":
        if row.linked_id is not None:
            return [{"verdict": "right", "text": "Right work", "css": "ok"},
                    {"verdict": "wrong", "text": "Wrong work", "css": "bad"}, foreign, unsure]
        return [*should, {"verdict": "missing", "text": "Work missing in EERC", "css": "bad"},
                {"verdict": "right", "text": "No work is right", "css": "ok"}, foreign, unsure]
    if row.linked_id is not None:
        return [{"verdict": "right", "text": "Right person", "css": "ok"},
                {"verdict": "wrong", "text": "Wrong person", "css": "bad"},
                {"verdict": "mixed", "text": "Right, but the page mixes several people", "css": "bad"}, foreign, unsure]
    return [*should, {"verdict": "missing", "text": "Person missing in EERC", "css": "bad"},
            {"verdict": "right", "text": "Unlinked is right", "css": "ok"}, foreign, unsure]


def create_review_app(db_url: str, sample_path: Path, verdicts_path: Path) -> Flask:
    from catalogue.web import create_app

    app = Flask(__name__)
    Babel(app, default_locale="en")
    sample = read_sample(Path(sample_path))
    by_rank = {int(r["rank"]): r for r in sample}
    batch_size = {}
    for r in sample:
        batch_size[r["batch"]] = batch_size.get(r["batch"], 0) + 1
    vfile = VerdictFile(Path(verdicts_path))
    lock = threading.Lock()
    reviews = {}   # rank -> RecordingReview; the build does not change while the app runs

    def get_review(rank: int):
        if rank not in by_rank:
            abort(404)
        if rank not in reviews:
            with connect(db_url, options=READ_ONLY) as conn:
                reviews[rank] = review(conn, int(by_rank[rank]["recording_id"]))
        return reviews[rank]

    app.config["get_review"] = get_review   # for warming the cache from the CLI

    def drawn(rank: int) -> int:
        """Verdicts are kept under the drawn recording ID, so a later merge keeps them."""
        return int(by_rank[rank]["recording_id"])

    def open_count(rank: int, r) -> int:
        return len(open_rows(r.rows, vfile.get(drawn(rank)))) if r else 0

    @app.get("/")
    def index():
        batches = {}
        for row in sample:
            rank = int(row["rank"])
            r = reviews.get(rank)
            saved = vfile.get(drawn(rank))
            batches.setdefault(row["batch"], []).append({
                **row, "checked": sum("verdict" in v for v in saved["items"].values()),
                "total": len(r.rows) if r else None, "open": open_count(rank, r) if r else None})
        return render_template("index.html", batches=batches)

    @app.get("/r/<int:rank>")
    def page(rank: int):
        r = get_review(rank)
        row = by_rank[rank]
        position = sum(1 for s in sample if s["batch"] == row["batch"] and int(s["rank"]) <= rank)
        saved = vfile.get(drawn(rank))
        return render_template(
            "review.html", r=r, rank=rank, row=row, position=position, batch_total=batch_size[row["batch"]],
            prev=rank - 1 if rank - 1 in by_rank else None, next=rank + 1 if rank + 1 in by_rank else None,
            saved=saved, open=open_count(rank, r), buttons=buttons, eerc=EERC_PREFIX,
            blocks=[("entry", "1 · Entries", "Does this source entry belong to this matrix? (Takes are an attribute,"
                     " not a different recording.)"),
                    ("work", "2 · Works", "Is the title linked to the right work? If it is not linked, should it be?"),
                    ("person", "3 · People", "For every name in the source: is it linked to the right person?"
                     " If it is not linked, should it be?")])

    def checked_review(rank: int):
        r = get_review(rank)
        if r is None:
            abort(404)
        return r

    @app.post("/r/<int:rank>/item")
    def item(rank: int):
        r = checked_review(rank)
        data = request.get_json(silent=True) or {}
        rows = {x.key: x for x in r.rows}
        target_row = rows.get(data.get("key"))
        if target_row is None:
            return jsonify(error="unknown key"), 400
        fields = {}
        if "verdict" in data:
            if data["verdict"] not in VERDICTS[target_row.kind]:
                return jsonify(error="unknown verdict"), 400
            fields["verdict"] = data["verdict"]
            if data["verdict"] == "should":
                if data.get("target") not in {c.id for c in target_row.candidates}:
                    return jsonify(error="unknown target"), 400
                fields["target"] = data["target"]
        if "reason" in data:
            fields["reason"] = str(data["reason"])[:500]
        for tick in TICK_FIELDS:
            if tick in data:
                fields[tick] = bool(data[tick])
        if not fields:
            return jsonify(error="nothing to save"), 400
        with lock:
            vfile.set_item(drawn(rank), target_row.key, **fields)
        return jsonify(open=open_count(rank, r))

    @app.post("/r/<int:rank>/note")
    def note(rank: int):
        r = checked_review(rank)
        data = request.get_json(silent=True) or {}
        with lock:
            vfile.set_note(drawn(rank), str(data.get("note", ""))[:5000])
        return jsonify(open=open_count(rank, r))

    @app.post("/r/<int:rank>/rest")
    def rest(rank: int):
        r = checked_review(rank)
        with lock:
            for key, fields in rest_right(r.rows, vfile.get(drawn(rank))).items():
                vfile.set_item(drawn(rank), key, **fields)
        return jsonify(open=open_count(rank, r))

    eerc = create_app({"DATABASE_URL": db_url, "PAGE_CACHE_READ": False, "RATELIMIT_ENABLED": False})
    app.wsgi_app = DispatcherMiddleware(app.wsgi_app, {EERC_PREFIX: frame_self(eerc.wsgi_app)})
    return app
