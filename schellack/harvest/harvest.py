"""Harvest one source into JSON lines (only the needed fields). Resumable: work
already in the output is skipped.

Usage: python -m schellack.harvest.harvest <slub|dnb|dnbparts|bnf> <outdir>

Outputs (in <outdir>):
  slub      slub_persons.jsonl   GND credits per item; needs slub_index.json
  dnb       dnb_records.jsonl    single "78 UpM" query (stops at the SRU limit
                                 of 100,000 hits; superseded by dnbparts)
  dnbparts  dnb_records_full.jsonl, state in dnb_parts_state.json
  bnf       bnf_records.jsonl, state in bnf_next_start.txt

Moved from D:/schellack-daten/scripts/harvest.py; the former "wikidata" mode is
replaced by schellack.wikidata.
"""

import json
import os
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

UA = {"User-Agent": "schellack-feasibility-test/0.1 (research prototype)"}
DELAYS = {"slub": 1, "dnb": 1, "dnbparts": 1, "bnf": 5}
USAGE = "usage: python -m schellack.harvest.harvest <slub|dnb|dnbparts|bnf> <outdir>"

# The DNB SRU stops after 100,000 hits per query. "78 UpM" is split into one
# query per large label plus a remainder; each part must stay below the limit.
DNB_LABELS = ["Odeon", "His Master's Voice", "Grammophon", "Columbia", "Polydor", "Electrola", "Parlophon",
              "Telefunken", "Decca", "Gramophone", "Amiga", "Homocord", "Beka", "Zonophone", "Brunswick",
              "Kristall", "Eterna", "Gloria", "Pathé", "Victor", "Polyphon", "Favorite", "Kalliope"]


def get(url, params=None, accept=None, delay=1):
    full = url + ("?" + urllib.parse.urlencode(params, doseq=True) if params else "")
    headers = dict(UA, **({"Accept": accept} if accept else {}))
    for attempt in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(full, headers=headers), timeout=300) as r:
                data = r.read()
            time.sleep(delay)
            return data
        except Exception as e:
            print("retry", attempt, e, flush=True)
            time.sleep(10 * (attempt + 1))
    raise RuntimeError(full)


def done_lines(path):
    return sum(1 for _ in open(path, encoding="utf-8")) if os.path.exists(path) else 0


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def marc_records(root):
    """MARC records of one SRU page as {"leader", "cf", "df"} dicts."""
    recs = [r for r in root.iter() if r.tag.endswith("}record") and any(c.tag.endswith("datafield") for c in r)]
    out = []
    for r in recs:
        rec = {"leader": next((c.text for c in r if c.tag.endswith("leader")), None), "cf": {}, "df": []}
        for c in r:
            if c.tag.endswith("controlfield"):
                rec["cf"][c.get("tag")] = c.text
            elif c.tag.endswith("datafield"):
                rec["df"].append([c.get("tag"), c.get("ind1"), c.get("ind2"), [[s.get("code"), s.text] for s in c]])
        out.append(rec)
    return out


def harvest_slub(out, delay):
    ids = [d["id"] for d in json.load(open(f"{out}/slub_index.json", encoding="utf-8"))]
    path = f"{out}/slub_persons.jsonl"
    skip = done_lines(path)
    with open(path, "a", encoding="utf-8") as f:
        for i, item_id in enumerate(ids[skip:], skip):
            v = json.loads(get(f"https://api.deutsche-digitale-bibliothek.de/2/items/{item_id}/view", delay=delay))
            persons = []

            def walk(o):
                if isinstance(o, dict):
                    r = o.get("resource") or ""
                    if "d-nb.info/gnd/" in r and o.get("content"):
                        persons.append({"name": o["content"], "gnd": r.rsplit("/", 1)[-1]})
                    for x in o.values():
                        walk(x)
                elif isinstance(o, list):
                    for x in o:
                        walk(x)
            walk(v)
            f.write(json.dumps({"id": item_id, "persons": persons, "file": v.get("item", {}).get("identifier")},
                               ensure_ascii=False) + "\n")
            if i % 500 == 0:
                f.flush()
                log("slub", i, len(ids))


def harvest_sru(mode, out, delay):
    if mode == "dnb":
        url, query, schema, ver = "https://services.dnb.de/sru/dnb", "78 UpM", "MARC21-xml", "1.1"
    else:
        url, query, schema, ver = "https://catalogue.bnf.fr/api/SRU", 'bib.anywhere adj "78 t, aig."', "unimarcxchange", "1.2"
    path, state = f"{out}/{mode}_records.jsonl", f"{out}/{mode}_next_start.txt"
    start = int(open(state).read()) if os.path.exists(state) else 1
    total = None
    with open(path, "a", encoding="utf-8") as f:
        while total is None or start <= total:
            root = ET.fromstring(get(url, {"version": ver, "operation": "searchRetrieve", "query": query,
                                           "recordSchema": schema, "maximumRecords": 100, "startRecord": start},
                                     delay=delay))
            total = int(next((e.text for e in root.iter() if e.tag.endswith("numberOfRecords")), "0"))
            recs = marc_records(root)
            for rec in recs:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            start += 100
            f.flush()
            open(state, "w").write(str(start))
            if not recs and start > 1:
                log(mode, "empty page at", start)
            if (start // 100) % 20 == 0:
                log(mode, start, total)


def harvest_dnb_parts(out, delay):
    parts = [f'78 UpM and lab="{l}"' for l in DNB_LABELS]
    parts.append("78 UpM" + "".join(f' not lab="{l}"' for l in DNB_LABELS))
    path, state = f"{out}/dnb_records_full.jsonl", f"{out}/dnb_parts_state.json"
    st = json.load(open(state)) if os.path.exists(state) else {"part": 0, "start": 1}
    with open(path, "a", encoding="utf-8") as f:
        for pi in range(st["part"], len(parts)):
            q = parts[pi]
            start = st["start"] if pi == st["part"] else 1
            total = None
            while total is None or start <= total:
                root = ET.fromstring(get("https://services.dnb.de/sru/dnb", {
                    "version": "1.1", "operation": "searchRetrieve", "query": q, "recordSchema": "MARC21-xml",
                    "maximumRecords": 100, "startRecord": start}, delay=delay))
                total = int(next((e.text for e in root.iter() if e.tag.endswith("numberOfRecords")), "0"))
                if total >= 100000:
                    raise SystemExit(f"ERROR: part {pi} has {total} hits, above the SRU limit: {q}")
                recs = marc_records(root)
                if not recs and start <= total:
                    raise SystemExit(f"ERROR: empty page at {start} of {total} in part {pi}")
                for rec in recs:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                start += 100
                f.flush()
                json.dump({"part": pi, "start": start}, open(state, "w"))
                if (start // 100) % 50 == 0:
                    log("dnb part", pi, start, total)
            json.dump({"part": pi + 1, "start": 1}, open(state, "w"))
            log("dnb part done", pi, total)


def main(argv):
    if len(argv) != 3 or argv[1] not in DELAYS:
        print(USAGE)
        return 2
    mode, out = argv[1], argv[2]
    delay = DELAYS[mode]
    if mode == "slub":
        harvest_slub(out, delay)
    elif mode in ("dnb", "bnf"):
        harvest_sru(mode, out, delay)
    else:
        harvest_dnb_parts(out, delay)
    log("done", mode)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
