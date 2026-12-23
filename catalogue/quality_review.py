"""Local review page for the quality sample (#261): one recording per view, what the sources say
beside what EERC shows, one click per verdict, saved at once into the items CSV that
`python -m catalogue.quality_sample score` reads.

Started by `python -m catalogue.quality_sample review ITEMS_CSV [--port 5002]`; listens on
127.0.0.1 only and needs no database. Items with status `gone` (rerun) are not shown.
"""

import csv
import json
import os
import threading
from collections import defaultdict
from pathlib import Path

from flask import Flask, abort, jsonify, redirect, render_template_string, request, url_for

from catalogue.quality_sample import (
    INFO_KINDS, ITEM_COLUMNS, ITEM_KINDS, REASONS, VERDICTS, checked_lines, criterion, read_csv, reasons_of,
    score, write_csv,
)

SECTIONS = (("entry", "Entries"), ("work", "Work"), ("person", "Persons"), ("disc", "Discs"))


class Store:
    """The items file in memory; every change is written back at once (temp file + replace)."""

    def __init__(self, path: Path):
        self.path = path
        self.lines = read_csv(path)
        self.lock = threading.Lock()
        # Recordings with something to check, in file order (= review order).
        self.order = list(dict.fromkeys(l["recording_id"] for l in checked_lines(self.lines)))

    def item(self, i) -> tuple[int, dict]:
        """(index, line) of a line that takes a verdict; 400 on a bad index, 404 on any other line."""
        try:
            i = int(i)
        except (TypeError, ValueError):
            abort(400)
        if not 0 <= i < len(self.lines):
            abort(404)
        line = self.lines[i]
        if line["status"] == "gone" or line["kind"] in INFO_KINDS:
            abort(404)
        return i, line

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=ITEM_COLUMNS, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(self.lines)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)

    def update(self, changes: dict[int, dict]) -> None:
        """Apply changes {line index: {column: value}} and save; on a failed save nothing changes."""
        before = {i: dict(self.lines[i]) for i in changes}
        for i, change in changes.items():
            self.lines[i].update(change)
        try:
            self.save()
        except OSError:
            for i, line in before.items():
                self.lines[i] = line
            abort(503)

    def recording(self, rid: str) -> list[tuple[int, dict]]:
        return [(i, l) for i, l in enumerate(self.lines) if l["recording_id"] == rid and l["status"] != "gone"]

    def done(self, rid: str) -> bool:
        return all(l["verdict"] for _, l in self.recording(rid) if l["kind"] not in INFO_KINDS)

    def progress(self) -> dict[str, dict]:
        """Per batch: recordings, how many are fully decided, the first open one."""
        result = {}
        for rid in self.order:
            batch = self.recording(rid)[0][1]["batch"]
            p = result.setdefault(batch, {"recordings": 0, "done": 0, "first_open": None})
            p["recordings"] += 1
            if self.done(rid):
                p["done"] += 1
            elif p["first_open"] is None:
                p["first_open"] = rid
        return result

    def next_open(self, after: str) -> str | None:
        """The next recording with an open item after `after` in review order, wrapping around."""
        start = self.order.index(after) + 1 if after in self.order else 0
        for rid in self.order[start:] + self.order[:start]:
            if not self.done(rid):
                return rid
        return None


def _view(line: dict, i: int) -> dict:
    link = line["link"] if line["link"].startswith(("http://", "https://")) else ""
    return {**line, "i": i, "link": link, "data": json.loads(line["data"] or "{}"), "reasons": reasons_of(line)}


def _json() -> dict:
    data = request.get_json(force=True, silent=True)
    if not isinstance(data, dict):
        abort(400)
    return data


def create_app(path: Path) -> Flask:
    store = Store(path)
    app = Flask(__name__)
    app.config["STORE"] = store

    @app.get("/")
    def overview():
        rates = [r for r in score(store.lines)["rates"] if r.stratum == "all"]
        return render_template_string(OVERVIEW, progress=store.progress(), rates=rates, criterion=criterion,
                                      file=str(store.path), next_open=store.next_open(""), empty=not store.order)

    @app.get("/r/<rid>")
    def recording(rid):
        lines = store.recording(rid)
        if not lines:
            abort(404)
        views = [_view(l, i) for i, l in lines]
        info = next((v for v in views if v["kind"] == "recording"), None)
        by_kind = defaultdict(list)
        for v in views:
            by_kind[v["kind"]].append(v)
        batch = views[0]["batch"]
        in_batch = [r for r in store.order if store.recording(r)[0][1]["batch"] == batch]
        pos = store.order.index(rid)
        return render_template_string(
            RECORDING, rid=rid, info=info, by_kind=by_kind, sections=SECTIONS, questions=ITEM_KINDS,
            reasons=REASONS, batch=batch, position=in_batch.index(rid) + 1, batch_size=len(in_batch),
            progress=store.progress()[batch],
            prev=store.order[pos - 1] if pos > 0 else None,
            next=store.order[pos + 1] if pos + 1 < len(store.order) else None)

    @app.get("/next")
    def next_open():
        rid = store.next_open(request.args.get("after", ""))
        return redirect(url_for("recording", rid=rid) if rid else url_for("overview"))

    @app.post("/api/verdict")
    def set_verdict():
        data = _json()
        verdict = data.get("verdict", "")
        if verdict and verdict not in VERDICTS:
            abort(400)
        with store.lock:
            i, line = store.item(data.get("i"))
            store.update({i: {"verdict": verdict,
                                                    "reason": line["reason"] if verdict == "wrong" else ""}})
            return jsonify(verdict=verdict, reason=line["reason"], done=store.done(line["recording_id"]),
                           progress=store.progress()[line["batch"]])

    @app.post("/api/reason")
    def toggle_reason():
        data = _json()
        with store.lock:
            i, line = store.item(data.get("i"))
            reason = data.get("reason", "")
            if reason not in REASONS.get(line["kind"], {}):
                abort(400)
            given = reasons_of(line)
            given = given - {reason} if reason in given else given | {reason}
            store.update({i: {"verdict": "wrong", "reason": ",".join(sorted(given))}})
            return jsonify(reason=line["reason"])

    @app.post("/api/note")
    def set_note():
        data = _json()
        with store.lock:
            i, line = store.item(data.get("i"))
            store.update({i: {"note": str(data.get("note", ""))[:500]}})
            return jsonify(note=line["note"])

    @app.post("/api/rest-ok")
    def rest_ok():
        rid = str(_json().get("recording_id", ""))
        with store.lock:
            lines = [(i, l) for i, l in store.recording(rid) if l["kind"] not in INFO_KINDS]
            if not lines:
                abort(404)
            store.update({i: {"verdict": "ok"} for i, line in lines if not line["verdict"]})
            nxt = store.next_open(rid)
            return jsonify(next=url_for("recording", rid=nxt) if nxt else url_for("overview"))

    return app


STYLE = """<style>
:root{--ok:#2e7d32;--wrong:#c62828;--unsure:#ef8f00;--line:#e3e3e3;--muted:#666}
body{font:15px/1.45 system-ui,sans-serif;max-width:68rem;margin:0 auto;padding:0 1rem 4rem;color:#222}
a{color:#1a4fa0}.muted{color:var(--muted)}
header{position:sticky;top:0;background:#fff;padding:.6rem 0;border-bottom:1px solid #ccc;z-index:2;
  display:flex;gap:1rem;align-items:center;flex-wrap:wrap}
header .grow{flex:1}
h1{font-size:1.4rem;margin:1rem 0 .2rem}
h2{font-size:1.05rem;margin:1.4rem 0 .1rem}
p.q{margin:0 0 .5rem;color:var(--muted)}
.row{display:grid;grid-template-columns:1fr 1fr auto;gap:.3rem 1rem;padding:.55rem .6rem;border:1px solid var(--line);
  border-radius:6px;margin:.35rem 0;outline:none}
.row.one{grid-template-columns:1fr auto}
.row:focus{box-shadow:0 0 0 3px #9ec1f7}
.row.v-ok{border-color:#9ccc9c;background:#f6fbf6}.row.v-wrong{border-color:#e7a0a0;background:#fdf5f5}
.row.v-unsure{border-color:#f3c27a;background:#fffaf2}
.col h3{font-size:.75rem;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);margin:0 0 .15rem;font-weight:600}
.big{font-weight:600}
.sub{font-size:13px;color:var(--muted)}
ul.plain{list-style:none;padding:0;margin:0}ul.plain li{margin:.05rem 0}
.btns{display:flex;gap:.25rem;align-items:flex-start}
button{font:inherit;border:1px solid #aaa;background:#fafafa;border-radius:4px;padding:.2rem .55rem;cursor:pointer}
button.on[data-v=ok]{background:var(--ok);color:#fff;border-color:var(--ok)}
button.on[data-v=wrong]{background:var(--wrong);color:#fff;border-color:var(--wrong)}
button.on[data-v=unsure]{background:var(--unsure);color:#fff;border-color:var(--unsure)}
.extra{grid-column:1/-1;display:none;gap:.4rem;align-items:center;flex-wrap:wrap}
.row.v-wrong .extra,.row.v-unsure .extra{display:flex}
.row.v-unsure .reasons{display:none}
.chip{font-size:13px;border-radius:12px;padding:.1rem .6rem}
.chip.on{background:#222;color:#fff;border-color:#222}
input.note{flex:1;min-width:14rem;font:inherit;font-size:13px;border:1px solid #ccc;border-radius:4px;padding:.15rem .4rem}
table.entries{border-collapse:collapse;width:100%;table-layout:fixed}
table.entries td{padding:0 .6rem 0 0;vertical-align:top;overflow-wrap:anywhere}
table.entries td:nth-child(1){width:32%}table.entries td:nth-child(2){width:24%}
.new-badge{font-size:11px;background:#ffe082;border-radius:3px;padding:0 .3rem;margin-left:.3rem}
.unlinked{font-size:13px;color:var(--muted);margin:.3rem .6rem}
footer{position:sticky;bottom:0;background:#fff;border-top:1px solid #ccc;padding:.6rem 0;display:flex;gap:1rem;align-items:center}
button.primary,a.primary{background:#1a4fa0;color:#fff;border:1px solid #1a4fa0;border-radius:4px;padding:.35rem .9rem;text-decoration:none;display:inline-block}
kbd{font-size:12px;border:1px solid #bbb;border-bottom-width:2px;border-radius:3px;padding:0 .25rem;background:#f6f6f6}
.err{color:var(--wrong);font-weight:bold}
table.rates td,table.rates th{padding:.2rem .7rem;text-align:right}table.rates td:first-child,table.rates th:first-child{text-align:left}
</style>"""

OVERVIEW = """<!DOCTYPE html><html lang="en"><meta charset="utf-8"><title>Quality sample</title>""" + STYLE + """
<h1>Quality sample (#261)</h1>
<p class="muted">Each recording: are the source entries, the work, the persons and the discs EERC shows right?
Verdicts are saved into {{ file }} at once.</p>
{% if empty %}<p><b>The file holds no recordings to check.</b></p>
{% elif next_open %}<p><a class="primary" href="/r/{{ next_open }}">Continue checking →</a></p>
{% else %}<p><b>All recordings are checked.</b></p>{% endif %}
<h2>Progress</h2>
<ul>{% for b, p in progress.items() %}
<li>Batch {{ b }}: {{ p.done }} of {{ p.recordings }} recordings checked
{% if p.first_open %} · <a href="/r/{{ p.first_open }}">continue batch {{ b }}</a>{% endif %}</li>{% endfor %}</ul>
<h2>Error rates so far</h2>
<table class="rates"><tr><th>measure</th><th>recordings</th><th>wrong</th><th>rate</th><th>still open</th><th>launch (≤ 5 %)</th></tr>
{% for r in rates %}<tr><td>{{ r.measure }}</td><td>{{ r.n }}</td><td>{{ r.wrong }}</td>
<td>{{ '%.1f' % (100 * r.rate) }} %</td><td>{{ r.unchecked + r.unsure }}</td><td>{{ criterion(r) }}</td></tr>{% endfor %}</table>
<p class="muted">matrix, work, person and merge (several people or discs mixed) decide the launch; role and name are shown beside them.</p>
</html>"""

RECORDING = """<!DOCTYPE html><html lang="en"><meta charset="utf-8"><title>Recording {{ rid }}</title>""" + STYLE + """
<header>
  <a href="/">Overview</a>
  <span><b>Batch {{ batch }}</b> · recording {{ position }} of {{ batch_size }} · {{ progress.done }} checked</span>
  <span class="grow"></span>
  {% if prev %}<a href="/r/{{ prev }}">← previous</a>{% endif %}
  {% if next %}<a href="/r/{{ next }}">next →</a>{% endif %}
  <span id="err" class="err"></span>
</header>
<h1>Recording {{ rid }} <a class="sub" href="{{ info.link if info else '#' }}" target="_blank" rel="noopener">open on EERC ↗</a></h1>
{% if info and info.data.matrix_key %}<div class="sub">EERC key: {{ info.data.matrix_key }}{% if info.note %} · {{ info.note }}{% endif %}</div>{% endif %}

{% macro badge(v) %}{% if v.status in ('new', 'changed') %}<span class="new-badge">{{ v.status }}</span>{% endif %}{% endmacro %}
{% macro buttons(v) %}<div class="btns">
<button data-v="ok" class="{{ 'on' if v.verdict == 'ok' }}" title="right (1)">✓ right</button>
<button data-v="wrong" class="{{ 'on' if v.verdict == 'wrong' }}" title="wrong (2)">✗ wrong</button>
<button data-v="unsure" class="{{ 'on' if v.verdict == 'unsure' }}" title="unsure (3)">? unsure</button></div>{% endmacro %}
{% macro extra(v) %}<div class="extra">
{% if reasons.get(v.kind) %}<span class="reasons">{% for code, text in reasons[v.kind].items() %}<button class="chip{{ ' on' if code in v.reasons }}" data-reason="{{ code }}">{{ text }}</button> {% endfor %}</span>{% endif %}
{% if v.kind == 'person' %}<span class="sub reasons">no reason chosen = other person</span>{% endif %}
<input class="note" placeholder="note (optional)" value="{{ v.note }}"></div>{% endmacro %}
{% macro row_attrs(v, one=False) %}class="row{{ ' one' if one }}{{ ' v-' ~ v.verdict if v.verdict }}" tabindex="0" data-i="{{ v.i }}"{% endmacro %}
{% macro credits(list) %}<ul class="plain">{% for c in list %}<li>{{ c.name }}{% if c.role %} · <i>{{ c.role }}</i>{% endif %}
<span class="sub">({{ c.source }}{% if c.n > 1 %}, {{ c.n }}×{% endif %})</span></li>{% endfor %}</ul>{% endmacro %}

{% for kind, heading in sections %}{% if by_kind[kind] %}
<h2>{{ heading }}</h2><p class="q">{{ questions[kind] }}</p>
{% for v in by_kind[kind] %}{% set d = v.data %}
{% if kind == 'entry' %}
<div {{ row_attrs(v, True) }}><div class="col"><h3>{{ d.source }} {{ d.id }}{{ badge(v) }}</h3>
<table class="entries"><tr><td class="big">{{ d.label }} {{ d.number }}</td><td>matrix <b>{{ d.matrix or '–' }}</b>{% if d.take != '' %}, take {{ d.take }}{% endif %}{% if d.side %}, side {{ d.side }}{% endif %}</td>
<td><a href="{{ v.link }}" target="_blank" rel="noopener">{{ d.title or '(no title)' }}</a>{% if d.date %} <span class="sub">({{ d.date }})</span>{% endif %}</td></tr></table></div>
{{ buttons(v) }}{{ extra(v) }}</div>
{% elif kind == 'work' %}
<div {{ row_attrs(v) }}><div class="col"><h3>Sources say{{ badge(v) }}</h3>
<ul class="plain">{% for t in d.source_titles %}<li>“{{ t }}”</li>{% endfor %}</ul></div>
<div class="col"><h3>EERC shows</h3><div class="big"><a href="{{ v.link }}" target="_blank" rel="noopener">{{ d.title }}</a></div>
{% if d.composer %}<div>{{ d.composer }}</div>{% endif %}
<div class="sub">{% if d.gnd %}GND work {{ d.gnd }}{% elif d.authority %}authority work{% else %}EERC work (no authority record){% endif %}
{% if d.how %} · linked because: {{ d.how|join('; ') }}{% endif %}</div>
{% if d.also %}<div class="sub">the same title also linked: {{ d.also|join('; ') }}</div>{% endif %}
{% for n in d.notes %}<div class="sub">{{ n }}</div>{% endfor %}</div>
{{ buttons(v) }}{{ extra(v) }}</div>
{% elif kind == 'person' %}
<div {{ row_attrs(v) }}><div class="col"><h3>Sources say{{ badge(v) }}</h3>{{ credits(d.credits) }}</div>
<div class="col"><h3>EERC shows</h3><div class="big"><a href="{{ v.link }}" target="_blank" rel="noopener">{{ d.name }}</a>{% if d.life %} <span class="sub">({{ d.life }})</span>{% endif %}</div>
<div>{{ d.roles|join(', ') }}</div>
<div class="sub">{% for k, val in d.ids.items() %}{{ k|upper if k == 'gnd' else k|capitalize }} {{ val }}{% if not loop.last %} · {% endif %}{% else %}no authority ID{% endfor %}</div></div>
{{ buttons(v) }}{{ extra(v) }}</div>
{% elif kind == 'disc' %}
<div {{ row_attrs(v, True) }}><div class="col"><h3><a href="{{ v.link }}" target="_blank" rel="noopener">{{ v.label.split(':')[0] }}</a>{{ badge(v) }}</h3>
<table class="entries">{% for r in d.records %}<tr><td class="sub">{{ r.source }} {{ r.id }}</td><td class="big">{{ r.label }} {{ r.number }}</td>
<td>{% if r.side %}side {{ r.side }} · {% endif %}{{ r.title }}</td></tr>{% endfor %}</table></div>
{{ buttons(v) }}{{ extra(v) }}</div>
{% endif %}{% endfor %}
{% if kind == 'person' and info and info.data.unlinked %}<div class="unlinked">Not linked to a person (for information): {% for c in info.data.unlinked %}{{ c.name }}{% if c.role %} · {{ c.role }}{% endif %} ({{ c.source }}{% if c.n > 1 %}, {{ c.n }}×{% endif %}){% if not loop.last %}; {% endif %}{% endfor %}</div>{% endif %}
{% endif %}{% endfor %}

<footer><button class="primary" id="rest">All open lines right, next recording →</button>
<span class="sub"><kbd>1</kbd> right · <kbd>2</kbd> wrong · <kbd>3</kbd> unsure · <kbd>↑</kbd><kbd>↓</kbd> line · <kbd>Enter</kbd> all open right &amp; next · <kbd>←</kbd><kbd>→</kbd> recording</span></footer>
<script>
const rid = {{ rid|tojson }}, prevUrl = {{ ('/r/' ~ prev)|tojson if prev else 'null' }}, nextUrl = {{ ('/r/' ~ next)|tojson if next else 'null' }};
const err = document.getElementById('err');
const rows = () => [...document.querySelectorAll('.row')];
// Requests go one after another, so fast key presses are saved in the order they were made.
let queue = Promise.resolve();
function post(url, body) {
  const run = async () => {
    const r = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'},
                                body: JSON.stringify(body), keepalive: true});
    if (!r.ok) { err.textContent = 'Not saved (' + r.status + '). Is the file open in another program?'; throw new Error(r.status); }
    err.textContent = ''; return r.json();
  };
  const result = queue.then(run, run);
  queue = result.catch(() => {});
  return result;
}
function paint(row, verdict, reason) {
  row.classList.remove('v-ok', 'v-wrong', 'v-unsure');
  if (verdict) row.classList.add('v-' + verdict);
  row.querySelectorAll('button[data-v]').forEach(b => b.classList.toggle('on', b.dataset.v === verdict));
  const given = (reason || '').split(',');
  row.querySelectorAll('button[data-reason]').forEach(b => b.classList.toggle('on', given.includes(b.dataset.reason)));
}
function nextOpen(row) {
  const all = rows(), start = all.indexOf(row);
  return all.slice(start + 1).find(r => !r.className.match(/v-(ok|wrong|unsure)/));
}
async function setVerdict(row, v) {
  const on = row.querySelector('button[data-v="' + v + '"]').classList.contains('on');
  paint(row, on ? '' : v, '');
  const res = await post('/api/verdict', {i: row.dataset.i, verdict: on ? '' : v});
  paint(row, res.verdict, res.reason);
  // Focus never stays on a button: Enter on it would click it again.
  if (res.verdict === 'wrong') (row.querySelector('button[data-reason]') || row.querySelector('input.note')).focus();
  else if (res.verdict === 'unsure') row.querySelector('input.note').focus();
  else (res.verdict === 'ok' && nextOpen(row) || row).focus();
}
async function restOk() { const res = await post('/api/rest-ok', {recording_id: rid}); location.href = res.next; }
document.addEventListener('click', async e => {
  const b = e.target.closest('button'); if (!b) return;
  if (b.id === 'rest') return restOk();
  const row = b.closest('.row'); if (!row) return;
  if (b.dataset.v) return setVerdict(row, b.dataset.v);
  if (b.dataset.reason) { const res = await post('/api/reason', {i: row.dataset.i, reason: b.dataset.reason}); paint(row, 'wrong', res.reason); row.focus(); }
});
document.addEventListener('change', async e => {
  if (e.target.classList.contains('note')) await post('/api/note', {i: e.target.closest('.row').dataset.i, note: e.target.value});
});
document.addEventListener('keydown', e => {
  if (e.target.tagName === 'INPUT') { if (e.key === 'Escape' || e.key === 'Enter') { e.target.blur(); e.target.closest('.row').focus(); e.preventDefault(); } return; }
  if (e.altKey || e.ctrlKey || e.metaKey) return;
  if (e.key === 'Enter' && (e.target.tagName === 'BUTTON' || e.target.tagName === 'A')) return;   // their own action
  const row = document.activeElement.closest && document.activeElement.closest('.row') || rows().find(r => !r.className.match(/v-/)) || rows()[0];
  const keys = {'1': 'ok', '2': 'wrong', '3': 'unsure'};
  if (keys[e.key] && row) { e.preventDefault(); setVerdict(row, keys[e.key]); }
  else if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && document.activeElement.classList.contains('row')) {
    e.preventDefault(); const all = rows(), at = all.indexOf(row);
    const to = all[Math.max(0, Math.min(all.length - 1, at + (e.key === 'ArrowDown' ? 1 : -1)))]; if (to) to.focus();
  }
  else if (e.key === 'Enter') { e.preventDefault(); restOk(); }
  else if (e.key === 'ArrowRight' && nextUrl) location.href = nextUrl;
  else if (e.key === 'ArrowLeft' && prevUrl) location.href = prevUrl;
});
const first = rows().find(r => !r.className.match(/v-/)); if (first) first.focus({preventScroll: true});
</script></html>"""
