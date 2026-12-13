"""Cut the committed test fixtures out of the harvested data.

Usage: python -m catalogue.harvest.extract_fixtures <data_dir> <out_dir>

Writes the same file names and formats as the data directory, so every
importer's read(data_dir) works on both. Selection: implementation plan,
Task 2. bnf_records.jsonl is written by hand (synthetic) and not touched here.
sbn_records.jsonl and sbn_done.json come from sbn/records.mrc (see the fixtures
README) and are not touched here either.
"""

import json
import re
import sys
from pathlib import Path

from catalogue.matrix import normalize_matrix

DNB_IDS = ["382109805", "382109791", "380620553", "1123240140"]
SLUB_IDS = ["222OD35DLQ2OWKMV3XY3V7IATFPCHAVU", "225WO6TWPGVT27NXTCIKIHGLJIOSABW4"]
DISCOGS_IDS = ["372679"]
N_OVERLAP = 3
N_DISCOGS_NO_SIDE = 2


def words(text):
    return {w for w in re.findall(r"\w{4,}", (text or "").casefold())}


def slub_matrix(item):
    view = item.get("view", [])
    label = next((v[:-len("(Label)")].strip() for v in view if v.endswith("(Label)")), None)
    values = [v[:-len("(Matrizennummer)")].strip() for v in view if v.endswith("(Matrizennummer)")]
    return label, values


def dnb_matrix(record):
    fields = record.get("df", [])
    label = next((dict(f[3]).get("b", "").split(" (LC")[0] for f in fields
                  if f[0] == "028" and f[1] == "3" and dict(f[3]).get("b")), None)
    values = [dict(f[3]).get("a") or "" for f in fields if f[0] == "028" and f[1] == "1"]
    title = " ".join(dict(f[3]).get("a") or "" for f in fields if f[0] == "245")
    return label, values, title


def main(data_dir: Path, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    index = json.loads((data_dir / "slub_index.json").read_text(encoding="utf-8"))

    # SLUB keys with titles, for the cross-source overlaps
    slub_keys = {}
    for item in index:
        label, values = slub_matrix(item)
        for v in values:
            k = normalize_matrix(label, v)
            if k.number and not k.uncertain:
                slub_keys.setdefault(k.key, (item["id"], " ".join(item.get("label") or [])))

    dnb_lines, overlaps, seen = {}, [], set()
    with open(data_dir / "dnb_records_full.jsonl", encoding="utf-8") as f:
        for line in f:
            record = json.loads(line)
            idn = record["cf"].get("001")
            if idn in DNB_IDS and idn not in dnb_lines:
                dnb_lines[idn] = line
                continue
            # only originals (leader type "j"); reproductions create no mention
            if len(overlaps) >= N_OVERLAP or idn in seen or (record.get("leader") or "      ")[6] != "j":
                continue
            seen.add(idn)
            label, values, title = dnb_matrix(record)
            for v in values:
                k = normalize_matrix(label, v)
                hit = slub_keys.get(k.key) if k.number and not k.uncertain else None
                if hit and hit[0] not in SLUB_IDS and words(title) & words(hit[1]):
                    overlaps.append((idn, hit[0]))
                    dnb_lines[idn] = line
                    break
    missing = [i for i in DNB_IDS if i not in dnb_lines]
    if missing or len(overlaps) < N_OVERLAP:
        sys.exit(f"DNB selection incomplete: missing {missing}, overlaps {len(overlaps)}")

    slub_ids = SLUB_IDS + [s for _, s in overlaps]
    two_values = next(i["id"] for i in index
                      if len(slub_matrix(i)[1]) >= 2 and i["id"] not in slub_ids)
    slub_ids.append(two_values)
    by_id = {i["id"]: i for i in index}
    (out_dir / "slub_index.json").write_text(
        json.dumps([by_id[i] for i in slub_ids], ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    with open(data_dir / "slub_persons.jsonl", encoding="utf-8") as f, \
            open(out_dir / "slub_persons.jsonl", "w", encoding="utf-8") as out:
        for line in f:
            if json.loads(line)["id"] in slub_ids:
                out.write(line)

    with open(out_dir / "dnb_records_full.jsonl", "w", encoding="utf-8") as out:
        for idn in DNB_IDS + [d for d, _ in overlaps]:
            out.write(dnb_lines[idn])

    discogs, no_side = {}, []
    with open(data_dir / "discogs_shellac_v2.jsonl", encoding="utf-8") as f:
        for line in f:
            release = json.loads(line)
            rid = release["id"]
            if rid in DISCOGS_IDS:
                discogs[rid] = line
            elif len(no_side) < N_DISCOGS_NO_SIDE:
                ids = [i for i in release.get("identifiers") or [] if i.get("type") == "Matrix / Runout"]
                if len(ids) >= 2 and all(not (i.get("desc") or "").strip() for i in ids):
                    no_side.append(line)
            if len(discogs) == len(DISCOGS_IDS) and len(no_side) == N_DISCOGS_NO_SIDE:
                break
    with open(out_dir / "discogs_shellac_v2.jsonl", "w", encoding="utf-8") as out:
        for line in [discogs[i] for i in DISCOGS_IDS] + no_side:
            out.write(line)

    print("SLUB:", slub_ids)
    print("DNB:", DNB_IDS + [d for d, _ in overlaps], "overlaps:", overlaps)
    print("Discogs:", DISCOGS_IDS + [json.loads(l)["id"] for l in no_side])


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
