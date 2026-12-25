"""Harvest the 78 rpm and cylinder records of the Italian union catalogue SBN.

Usage (in the harvest container, see compose.yaml service "harvest-sbn"):
  python -m catalogue.harvest.sbn <outdir> [--labels FILE] [--years 1890-1970]
                                  [--pause 1.0] [--limit N] [--report-labels]
  python -m catalogue.harvest.sbn <newdir> --fetch-album-discs <olddir> [--pause 1.0] [--limit N]

Access: Z39.50, opac.sbn.it:2100, database nopac, UNIMARC, through yaz-client.
The server cannot filter by carrier (215 is not indexed), and paging deep into a
result set times out (~20 s, from about offset 5,000). So a small label of
sbn_labels.txt is paged directly, a big one year by year (publisher @attr 1=1018 and
year @attr 1=31) plus its undated rest (@not over the years 1800-2030). A year still too
big (Columbia 1900: 4,368) is split further by truncated BID prefix (@attr 1=1032
@attr 5=1 "DDS0"...), until every part is small; the parts must add up to the whole. Every
record is filtered locally (catalogue.harvest.sbn_marc.in_scope). Side records (level 2,
bibliographic level "a") are not kept; a side whose disc did not turn up gets its disc
fetched by ID. The discs of album sets (level 2, bibliographic level "m") are kept like
any disc (#352).

Outputs in <outdir>:
  sbn_records.jsonl     in-scope disc records, raw form {"leader", "cf", "df"}, one per SBN ID
  sbn_state.json        queries done, the query in progress and its next page (resume)
  sbn_done.json         written last: record count, date, labels, years, per-label report
  sbn_labels_found.tsv  with --report-labels: labels of kept records not yet searched

No silent gaps: every page also reports the result set's current hit count. If it differs
from the count the paging started with, SBN changed the result set, and the query is paged
again from the start with the new count (de-duplication makes that cheap). A page that stays
empty or short after one retry stops the run (HarvestGap).
A run first removes sbn_done.json, so a records file that is still growing never looks complete.
--fetch-album-discs fetches only the IDs of <olddir>/sbn_state.json "sides" by ID and writes a new folder
(old records + the album discs among them, sbn_done.json with "supplement_of"); the old folder stays as is.
Licence of the data: CC BY 3.0 IT, attribution "OPAC SBN (ICCU)".
Design: docs/superpowers/specs/2026-12-13-sbn-import-design.md (issue #151).
"""

import argparse
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Protocol

from catalogue.harvest.sbn_marc import bid, in_scope, is_disc_level2, labels_of, level, parent_id, parse_iso2709
from catalogue.progress import Progress

log = logging.getLogger("catalogue.harvest.sbn")

TARGET = "opac.sbn.it:2100"
PAGE = 50
REQUEST_TIMEOUT = 60
RETRIES = 5
RESTARTS = 3        # a result set that changes more often than this while paging stops the run
REST_YEARS = range(1800, 2031)
# A label with at most this many hits is paged directly (offset 1,001 took 6 s, 2,501 took
# 15 s, ~5,000 times out); bigger labels are split by year. Measured 2026-12-13, #151.
DIRECT_LIMIT = 2000
LABELS_FILE = Path(__file__).with_name("sbn_labels.txt")
BID_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
BID_LENGTH = 10       # DDS1855683


class HarvestGap(RuntimeError):
    """A page came back empty or short, or the result set kept changing while paging."""


class RunnerError(RuntimeError):
    """The Z39.50 request failed (connection, timeout, unreadable answer)."""


class Runner(Protocol):
    def hits(self, query: str) -> int: ...

    def fetch(self, query: str, start: int, count: int) -> tuple[int, list[dict]]:
        """The query's current hit count and the records start..start+count-1."""


class YazRunner:
    """One yaz-client process per request (no session state to lose between pages)."""

    def __init__(self, target: str = TARGET, timeout: int = REQUEST_TIMEOUT):
        self.target, self.timeout = target, timeout

    def _run(self, commands: list[str], marc_file: str | None = None) -> str:
        args = ["yaz-client"] + (["-m", marc_file] if marc_file else []) + [self.target]
        script = "\n".join(["base nopac", "format unimarc", *commands, "quit"]) + "\n"
        try:
            done = subprocess.run(args, input=script, capture_output=True, text=True, timeout=self.timeout)
        except (subprocess.TimeoutExpired, OSError) as e:
            raise RunnerError(str(e)) from e
        return done.stdout + done.stderr

    def hits(self, query: str) -> int:
        out = self._run([f"find {query}"])
        m = re.search(r"Number of hits: (\d+)", out)
        if not m:
            raise RunnerError(f"no hit count for {query!r}: {out[-300:]}")
        return int(m.group(1))

    def fetch(self, query: str, start: int, count: int) -> tuple[int, list[dict]]:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "page.mrc")
            out = self._run([f"find {query}", f"show {start}+{count}"], path)
            m = re.search(r"Number of hits: (\d+)", out)
            if not m:
                raise RunnerError(f"search failed for {query!r}: {out[-300:]}")
            records = parse_iso2709(Path(path).read_bytes()) if os.path.exists(path) else []
            return int(m.group(1)), records


def label_query(label: str) -> str:
    """Publisher search as a phrase (4=1): as words, "M-G-M" matched 491,813 records, as a phrase 410."""
    escaped = label.replace("\\", "\\\\").replace('"', '\\"')
    return f'@attr 1=1018 @attr 4=1 "{escaped}"'


def year_query(label: str, year: int) -> str:
    return f"@and {label_query(label)} @attr 1=31 {year}"


def rest_query(label: str) -> str:
    years = f"@attr 1=31 {REST_YEARS[0]}"
    for y in REST_YEARS[1:]:
        years = f"@or {years} @attr 1=31 {y}"
    return f"@not {label_query(label)} {years}"


def prefix_query(query: str, prefix: str) -> str:
    """The records of query whose BID starts with prefix (right truncation)."""
    return f"@and {query} @attr 1=1032 @attr 5=1 {prefix}"


def id_query(record_bid: str) -> str:
    return f"@attr 1=1032 {record_bid}"


class _Harvest:
    def __init__(self, runner: Runner, out: Path, pause: float, limit: int | None, sleep):
        self.runner, self.out, self.pause, self.limit, self.sleep = runner, out, pause, limit, sleep
        self.records_path, self.state_path = out / "sbn_records.jsonl", out / "sbn_state.json"
        self.state = (json.loads(self.state_path.read_text(encoding="utf-8")) if self.state_path.exists()
                      else {"done": [], "current": None, "hits": {}, "kept": {}, "sides": {}})
        self.seen = set()
        if self.records_path.exists():
            with open(self.records_path, encoding="utf-8") as f:
                self.seen = {bid(json.loads(line)) for line in f if line.strip()}
        self.written = 0
        self.file = open(self.records_path, "a", encoding="utf-8")

    def save(self) -> None:
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state), encoding="utf-8")
        os.replace(tmp, self.state_path)

    def call(self, fn, *args):
        for attempt in range(1, RETRIES + 1):
            try:
                return fn(*args)
            except RunnerError as e:
                if attempt == RETRIES:
                    raise
                log.warning("retry %d after %s", attempt, e)
                self.sleep(10 * attempt)

    def hits(self, query: str) -> int:
        if query not in self.state["hits"]:
            self.state["hits"][query] = self.call(self.runner.hits, query)
            self.save()
        return self.state["hits"][query]

    def parts(self, query: str, what: str, limit: int, prefix: str = "") -> list[tuple[str, str]]:
        """query, or its BID prefix parts if it has more than limit hits; [] if it has none."""
        q = prefix_query(query, prefix) if prefix else query
        total = self.hits(q)
        if total <= limit:
            return [(q, f"{what}, BID {prefix}*" if prefix else what)] if total else []
        if len(prefix) == BID_LENGTH:
            raise HarvestGap(f"{what}: {total} hits under the single BID {prefix}")
        children = [prefix + c for c in BID_CHARS]
        found = sum(self.hits(prefix_query(query, c)) for c in children)
        if found != total:
            raise HarvestGap(f"{what}: the BID prefixes {prefix or ''}0-Z find {found} of {total} hits")
        return [part for c in children for part in self.parts(query, what, limit, c)]

    def keep(self, record: dict, label: str | None) -> None:
        if not in_scope(record):
            return
        if level(record) == "2":
            parent = parent_id(record)
            if parent:
                self.state["sides"][bid(record)] = parent
            if not is_disc_level2(record):
                return
        key = bid(record)
        if key in self.seen:
            return
        self.seen.add(key)
        self.file.write(json.dumps(record, ensure_ascii=False) + "\n")
        self.written += 1
        if label is not None:
            self.state["kept"][label] = self.state["kept"].get(label, 0) + 1

    def limit_reached(self) -> bool:
        return self.limit is not None and self.written >= self.limit

    def run_query(self, query: str, label: str, what: str) -> None:
        total = self.hits(query)
        current = self.state["current"]
        start = current["next"] if current and current["query"] == query else 1
        retried, restarts = False, 0
        while start <= total:
            count = min(PAGE, total - start + 1)
            now, records = self.call(self.runner.fetch, query, start, count)
            if now != total:
                restarts += 1
                if restarts > RESTARTS:
                    self.state["current"] = {"query": query, "next": start}
                    self.save()
                    raise HarvestGap(f"result set keeps changing: label {label!r}, {what}, {total} -> {now} hits")
                log.warning("label %r, %s: %d hits instead of %d, paging again from 1", label, what, now, total)
                total, start, retried = now, 1, False
                self.state["hits"][query] = now
                self.state["current"] = {"query": query, "next": 1}
                self.save()
                continue
            if len(records) < count:
                if not retried:
                    retried = True
                    self.sleep(self.pause)
                    continue
                self.state["current"] = {"query": query, "next": start}
                self.save()
                kind = "short" if records else "empty"
                raise HarvestGap(f"{kind} page: label {label!r}, {what}, offset {start} of {total}"
                                 f" ({len(records)} of {count} records)")
            retried = False
            for record in records:
                self.keep(record, label)
            self.file.flush()
            start += count
            self.state["current"] = {"query": query, "next": start}
            self.save()
            self.sleep(self.pause)
            if self.limit_reached():
                return
        self.state["done"].append(query)
        self.state["current"] = None
        self.save()

    def sides_pass(self) -> None:
        for side, disc in sorted(self.state["sides"].items()):
            if disc in self.seen or id_query(disc) in self.state["done"]:
                continue
            for record in self.call(self.runner.fetch, id_query(disc), 1, 1)[1]:
                self.keep(record, None)
            self.file.flush()
            self.state["done"].append(id_query(disc))
            self.save()
            self.sleep(self.pause)


def harvest(runner: Runner, out: Path, labels: list[str], years: range, pause: float = 1.0,
            limit: int | None = None, sleep=time.sleep, direct_limit: int = DIRECT_LIMIT,
            bucket_limit: int = DIRECT_LIMIT) -> dict:
    """Harvest every label (small ones directly, big ones year by year plus their undated rest).

    Returns the per-label report.

    Writes sbn_done.json only when every query finished (not with limit).
    """
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "sbn_done.json").unlink(missing_ok=True)
    h = _Harvest(runner, out, pause, limit, sleep)
    progress = Progress("sbn labels", len(labels))
    try:
        for label in labels:
            total = h.hits(label_query(label))
            if total <= direct_limit:
                buckets = [(label_query(label), "all years")] if total else []
            else:
                buckets = [(year_query(label, y), f"year {y}") for y in years] + [(rest_query(label), "undated rest")]
            for bucket, what in buckets:
                for query, part in h.parts(bucket, what, bucket_limit):
                    if query not in h.state["done"]:
                        h.run_query(query, label, part)
                        if h.limit_reached():
                            return _report(h, labels, years, direct_limit)
            progress.advance()
        h.sides_pass()
        report = _report(h, labels, years, direct_limit)
        records = sum(1 for _ in open(h.records_path, encoding="utf-8"))
        done = {"records": records, "date": date.today().isoformat(), "labels": labels,
                "years": [years[0], years[-1]], "report": report}
        tmp = out / "sbn_done.tmp"
        tmp.write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, out / "sbn_done.json")
        return report
    finally:
        h.file.close()


def fetch_listed(runner: Runner, old: Path, out: Path, pause: float = 1.0, limit: int | None = None,
                 sleep=time.sleep) -> int:
    """Fetch by ID the level-2 records an earlier harvest listed in its state ("sides") and write
    a new, self-contained harvest folder: a copy of the old records plus the discs among them.

    Returns the number of records added. The old folder is not changed. Resumable: the IDs
    done are in out/sbn_state.json, and a started out/sbn_records.jsonl is not copied again.
    limit stops after that many requests (to measure the time), without a done marker (#352).
    """
    old, out = Path(old), Path(out)
    if old.resolve() == out.resolve():
        raise ValueError(f"the new folder must differ from the old one: {out}")
    old_done_path = old / "sbn_done.json"
    if not old_done_path.exists():
        raise ValueError(f"{old} has no sbn_done.json: the old harvest is unfinished, finish it first")
    old_done = json.loads(old_done_path.read_text(encoding="utf-8"))
    records_path, state_path = out / "sbn_records.jsonl", out / "sbn_state.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else None
    if (state is not None and "supplement_of_dir" not in state) or (state is None and records_path.exists()):
        raise ValueError(f"{out} holds a harvest that is not a supplement started by this mode")
    if state is not None and state["supplement_of_dir"] != str(old.resolve()):
        raise ValueError(f"{out} is a supplement of {state['supplement_of_dir']}, not of {old}")
    out.mkdir(parents=True, exist_ok=True)
    (out / "sbn_done.json").unlink(missing_ok=True)
    old_state = json.loads((old / "sbn_state.json").read_text(encoding="utf-8"))
    if state is None:
        # A copy of the old state, so a later label run on this folder resumes instead of paging again.
        # Written before the records: a folder with records always has the marker.
        tmp = state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps({**old_state, "current": None, "supplement_of_dir": str(old.resolve()), "album_ids_done": []}),
                       encoding="utf-8")
        os.replace(tmp, state_path)
    if not records_path.exists():
        tmp = out / "sbn_records.tmp"
        shutil.copyfile(old / "sbn_records.jsonl", tmp)
        os.replace(tmp, records_path)
    listed = sorted(old_state["sides"])
    h = _Harvest(runner, out, pause, None, sleep)
    try:
        todo = [b for b in listed if b not in h.seen and b not in h.state["album_ids_done"]]
        progress = Progress("sbn album discs", len(todo))
        requests = 0
        for listed_bid in todo:
            if limit is not None and requests >= limit:
                return h.written
            hits, found = h.call(h.runner.fetch, id_query(listed_bid), 1, 1)
            if hits >= 1 and not found:
                h.sleep(h.pause)
                hits, found = h.call(h.runner.fetch, id_query(listed_bid), 1, 1)
                if hits >= 1 and not found:
                    raise HarvestGap(f"{listed_bid}: {hits} hit(s) but no record returned")
            for record in found:
                h.keep(record, None)
            h.file.flush()
            h.state["album_ids_done"].append(listed_bid)
            h.save()
            requests += 1
            progress.advance()
            h.sleep(h.pause)
        records = sum(1 for _ in open(records_path, encoding="utf-8"))
        done = {"records": records, "date": date.today().isoformat(), "supplement_of": old_done.get("date"),
                "labels": old_done.get("labels"), "years": old_done.get("years"), "report": old_done.get("report")}
        tmp = out / "sbn_done.tmp"
        tmp.write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, out / "sbn_done.json")
        return h.written
    finally:
        h.file.close()


def _report(h: _Harvest, labels: list[str], years: range, direct_limit: int) -> dict:
    """Per label: total hits, the sum over the years and the undated rest (None if paged
    directly), and the records kept under it."""
    hits = h.state["hits"]
    report = {}
    for label in labels:
        total = hits.get(label_query(label), 0)
        split = total > direct_limit
        report[label] = {"total": total,
                         "years_sum": sum(hits.get(year_query(label, y), 0) for y in years) if split else None,
                         "rest": hits.get(rest_query(label), 0) if split else None,
                         "kept": h.state["kept"].get(label, 0)}
    return report


def report_labels(out: Path, labels: list[str]) -> list[tuple[str, int]]:
    """Labels stated by kept records that no search covers, with counts; also written as TSV.

    A name that contains a searched label ("Disco Grammofono") is covered: the phrase
    search for "Grammofono" finds it.
    """
    searched = [label.casefold() for label in labels]
    counts = Counter()
    with open(Path(out) / "sbn_records.jsonl", encoding="utf-8") as f:
        for line in f:
            for name in labels_of(json.loads(line)):
                if not any(s in name.casefold() for s in searched):
                    counts[name] += 1
    found = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    (Path(out) / "sbn_labels_found.tsv").write_text("".join(f"{n}\t{c}\n" for n, c in found), encoding="utf-8")
    return found


def read_labels(path: Path) -> list[str]:
    labels = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and line.casefold() not in {l.casefold() for l in labels}:
            labels.append(line)
    return labels


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m catalogue.harvest.sbn")
    parser.add_argument("outdir", type=Path)
    parser.add_argument("--labels", type=Path)
    parser.add_argument("--years")
    parser.add_argument("--pause", type=float, default=1.0)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--report-labels", action="store_true")
    parser.add_argument("--fetch-album-discs", type=Path, metavar="OLD_DIR",
                        help="fetch the level-2 records listed in OLD_DIR's sbn_state.json by ID and write "
                             "OLD_DIR's records plus the album discs among them to outdir (#352); --limit "
                             "then counts requests")
    args = parser.parse_args(argv)
    if args.fetch_album_discs and (args.labels or args.years or args.report_labels):
        parser.error("--fetch-album-discs cannot be combined with --labels, --years or --report-labels")
    args.labels = args.labels or LABELS_FILE
    args.years = args.years or "1890-1970"
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    if args.fetch_album_discs:
        started = time.monotonic()
        added = fetch_listed(YazRunner(), args.fetch_album_discs, args.outdir, args.pause, args.limit)
        log.info("done in %.0f s: %d records added", time.monotonic() - started, added)
        return 0
    first, last = (int(y) for y in args.years.split("-"))
    labels = read_labels(args.labels)
    started = time.monotonic()
    report = harvest(YazRunner(), args.outdir, labels, range(first, last + 1), args.pause, args.limit)
    log.info("done in %.0f s: %s", time.monotonic() - started, json.dumps(report, ensure_ascii=False))
    if args.report_labels:
        for name, count in report_labels(args.outdir, labels)[:50]:
            log.info("label not searched: %s\t%d", name, count)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
