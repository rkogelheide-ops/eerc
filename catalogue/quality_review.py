"""Local review page for the quality sample (#261): one click per verdict, saved at once into the
items CSV that `python -m catalogue.quality_sample score` reads.

Started by `python -m catalogue.quality_sample review ITEMS_CSV [--port 5002]`; listens on
127.0.0.1 only and needs no database. Items with status `gone` (rerun) are not shown.
"""

import os
import threading
from collections import defaultdict
from pathlib import Path

from flask import Flask, abort, jsonify, render_template_string, request

from catalogue.quality_sample import ITEM_COLUMNS, ITEM_KINDS, STRATA, read_csv, score, write_csv

# verdict -> button label; persons also get `merged`
BUTTONS = {"ok": "✓ right", "wrong": "✗ wrong", "unsure": "? unsure"}
PERSON_BUTTONS = {**BUTTONS, "merged": "⇄ merged"}


class Store:
    """The items file in memory; every change is written back at once (temp file + replace)."""

    def __init__(self, path: Path):
        self.path = path
        self.lines = read_csv(path)
        self.lock = threading.Lock()

    def live(self, i: int) -> dict:
        if not 0 <= i < len(self.lines) or self.lines[i]["status"] == "gone":
            abort(404)
        return self.lines[i]

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        write_csv(tmp, ITEM_COLUMNS, self.lines)
        os.replace(tmp, self.path)

    def recordings(self) -> dict[str, list[tuple[int, dict]]]:
        """Live items per recording, in file order."""
        result = defaultdict(list)
        for i, line in enumerate(self.lines):
            if line["status"] != "gone" and line["kind"] != "recording":
                result[line["recording_id"]].append((i, line))
        return result

    def progress(self) -> dict[str, dict]:
        """Per batch: recordings and how many have every item decided."""
        result = defaultdict(lambda: {"recordings": 0, "done": 0})
        for items in self.recordings().values():
            batch = items[0][1]["batch"]
            result[batch]["recordings"] += 1
            result[batch]["done"] += all(line["verdict"] for _, line in items)
        return dict(sorted(result.items(), key=lambda kv: int(kv[0])))


def create_app(path: Path) -> Flask:
    store = Store(path)
    app = Flask(__name__)
    app.config["STORE"] = store

    @app.get("/")
    def overview():
        result = score([line for line in store.lines])
        rates = [r for r in result["rates"] if r.stratum == "all"]
        return render_template_string(OVERVIEW, progress=store.progress(), rates=rates, file=str(store.path))

    @app.get("/batch/<batch>")
    def batch_page(batch):
        recordings = [(rid, items) for rid, items in store.recordings().items() if items[0][1]["batch"] == batch]
        if not recordings:
            abort(404)
        return render_template_string(
            BATCH, batch=batch, recordings=recordings, strata=STRATA, kinds=ITEM_KINDS,
            buttons=BUTTONS, person_buttons=PERSON_BUTTONS, progress=store.progress()[batch])

    @app.post("/api/verdict")
    def set_verdict():
        data = request.get_json(force=True)
        verdict = data.get("verdict", "")
        with store.lock:
            line = store.live(int(data["i"]))
            allowed = PERSON_BUTTONS if line["kind"] == "person" else BUTTONS
            if verdict and verdict not in allowed:
                abort(400)
            line["verdict"] = verdict
            store.save()
            return jsonify(verdict=verdict, progress=store.progress()[line["batch"]])

    @app.post("/api/note")
    def set_note():
        data = request.get_json(force=True)
        with store.lock:
            line = store.live(int(data["i"]))
            line["note"] = str(data.get("note", ""))[:500]
            store.save()
            return jsonify(note=line["note"])

    @app.post("/api/rest-ok")
    def rest_ok():
        rid = str(request.get_json(force=True)["recording_id"])
        with store.lock:
            items = store.recordings().get(rid)
            if not items:
                abort(404)
            changed = [i for i, line in items if not line["verdict"]]
            for i in changed:
                store.lines[i]["verdict"] = "ok"
            store.save()
            return jsonify(changed=changed, progress=store.progress()[items[0][1]["batch"]])

    return app


STYLE = """<style>
body{font:15px/1.45 system-ui,sans-serif;max-width:64rem;margin:1.5rem auto;padding:0 1rem;color:#222}
a{color:#1a4fa0}small,.muted{color:#666}small.detail{white-space:pre-line}
header{position:sticky;top:0;background:#fff;padding:.4rem 0;border-bottom:1px solid #ccc;z-index:1}
section{border:1px solid #ccc;border-radius:6px;padding:.6rem .9rem;margin:1rem 0}
section.done{border-color:#7a7;background:#f6fbf6}
table{border-collapse:collapse;width:100%}td{padding:.35rem .4rem;vertical-align:top;border-top:1px solid #eee}
td.k{color:#666;width:4.5rem}td.b{white-space:nowrap;text-align:right}
button{font:inherit;border:1px solid #aaa;background:#fafafa;border-radius:4px;padding:.15rem .5rem;cursor:pointer;margin-left:.2rem}
button.on[data-v=ok]{background:#2e7d32;color:#fff;border-color:#2e7d32}
button.on[data-v=wrong]{background:#c62828;color:#fff;border-color:#c62828}
button.on[data-v=unsure]{background:#ef8f00;color:#fff;border-color:#ef8f00}
button.on[data-v=merged]{background:#6a1b9a;color:#fff;border-color:#6a1b9a}
button.rest{background:#e8f0fe;border-color:#1a4fa0}
tr.new td{background:#fff3c4}input.note{width:100%;font:inherit;font-size:13px;border:1px solid #ddd;margin-top:.2rem}
.err{color:#c62828;font-weight:bold}
</style>"""

OVERVIEW = """<!DOCTYPE html><html lang="en"><meta charset="utf-8"><title>Quality sample</title>""" + STYLE + """
<h1>Quality sample (#261)</h1>
<p class="muted">Verdicts are saved into {{ file }}.</p>
<ul>{% for b, p in progress.items() %}
<li><a href="/batch/{{ b }}">Batch {{ b }}</a>: {{ p.done }} of {{ p.recordings }} recordings checked</li>{% endfor %}</ul>
<h2>Rates so far</h2>
<table><tr><th align=left>measure</th><th>recordings</th><th>wrong</th><th>rate</th><th>still open</th></tr>
{% for r in rates %}<tr><td>{{ r.measure }}</td><td align=center>{{ r.n }}</td><td align=center>{{ r.wrong }}</td>
<td align=center>{{ '%.1f' % (100 * r.rate) }} %</td><td align=center>{{ r.unchecked + r.unsure }}</td></tr>{% endfor %}</table>
</html>"""

BATCH = """<!DOCTYPE html><html lang="en"><meta charset="utf-8"><title>Quality sample, batch {{ batch }}</title>""" + STYLE + """
<header><a href="/">Overview</a> · <b>Batch {{ batch }}</b>:
<span id="progress">{{ progress.done }} of {{ progress.recordings }}</span> recordings checked <span id="err" class="err"></span></header>
<details><summary>What to check</summary><ul>{% for k, v in kinds.items() %}<li><b>{{ k }}</b>: {{ v }}</li>{% endfor %}</ul>
<p>Click a verdict per line, or “rest right” to set every line still open to right. A click on the chosen verdict clears it.</p></details>
{% for rid, items in recordings %}
<section id="r{{ rid }}" data-rid="{{ rid }}"><h2 style="margin:.2rem 0">Recording {{ rid }}</h2>
<small>{% for s in strata %}{{ s }} {{ items[0][1][s] }}{% if not loop.last %} · {% endif %}{% endfor %}</small>
<table>{% for i, l in items %}<tr data-i="{{ i }}"{% if l.status == 'new' %} class="new"{% endif %}>
<td class="k">{{ l.kind }}</td>
<td>{% if l.link %}<a href="{{ l.link }}" target="_blank" rel="noopener">{{ l.item }}</a>{% else %}{{ l.item }}{% endif %}
{% if l.detail %}<br><small class="detail">{{ l.detail }}</small>{% endif %}
<input class="note" placeholder="note (optional)" value="{{ l.note }}"></td>
<td class="b">{% for v, label in (person_buttons if l.kind == 'person' else buttons).items() %}<button data-v="{{ v }}"{% if l.verdict == v %} class="on"{% endif %}>{{ label }}</button>{% endfor %}</td>
</tr>{% endfor %}</table>
<p style="text-align:right;margin:.4rem 0 0"><button class="rest">rest right ↓</button></p></section>
{% endfor %}
<script>
const err = document.getElementById('err');
async function post(url, body) {
  const r = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  if (!r.ok) { err.textContent = 'Not saved (' + r.status + '). Is the file open in another program?'; throw new Error(r.status); }
  err.textContent = '';
  return r.json();
}
function showProgress(p) { document.getElementById('progress').textContent = p.done + ' of ' + p.recordings; }
function markDone(section) {
  const open = [...section.querySelectorAll('tr[data-i]')].some(tr => !tr.querySelector('button.on'));
  section.classList.toggle('done', !open);
}
function setOn(tr, v) { tr.querySelectorAll('button[data-v]').forEach(b => b.classList.toggle('on', b.dataset.v === v)); }
document.querySelectorAll('section').forEach(markDone);
document.addEventListener('click', async e => {
  const b = e.target.closest('button');
  if (!b) return;
  const section = b.closest('section');
  if (b.classList.contains('rest')) {
    const res = await post('/api/rest-ok', {recording_id: section.dataset.rid});
    res.changed.forEach(i => setOn(section.querySelector('tr[data-i="' + i + '"]'), 'ok'));
    showProgress(res.progress); markDone(section);
    const next = section.nextElementSibling;
    if (next && next.tagName === 'SECTION') next.scrollIntoView({behavior: 'smooth'});
    return;
  }
  const tr = b.closest('tr');
  const v = b.classList.contains('on') ? '' : b.dataset.v;
  const res = await post('/api/verdict', {i: tr.dataset.i, verdict: v});
  setOn(tr, res.verdict); showProgress(res.progress); markDone(section);
});
document.addEventListener('change', async e => {
  if (!e.target.classList.contains('note')) return;
  await post('/api/note', {i: e.target.closest('tr').dataset.i, note: e.target.value});
});
</script></html>"""
