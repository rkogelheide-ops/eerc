"""Parse all selected CCE volumes into one snapshot file plus failed entries and quality figures.

The snapshot is a fixed input (AGENTS.md): one gzip JSON line per registration, read by the
measurement and, if the owner decides so, by a later loader.
"""

import gzip
import json
import logging
import random
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterator

from catalogue.cce.fields import parse_entry
from catalogue.cce.index import attach, parse_index
from catalogue.cce.model import Entry
from catalogue.cce.quality import VolumeQuality, for_volume, two_scan_agreement
from catalogue.cce.segment import RawEntry, split_volume
from catalogue.cce.volumes import Volume, select
from catalogue.progress import Progress

log = logging.getLogger("catalogue.cce.snapshot")

SNAPSHOT_FILE = "cce-music-1906-1946.jsonl.gz"
FAILED_FILE = "cce-failed-1906-1946.jsonl.gz"
QUALITY_FILE = "cce-quality-1906-1946.json"
SAMPLE_FILE = "cce-agent-sample.jsonl"
TWO_SCAN_MIN_OVERLAP = 1000     # two files of one year with this many common numbers are two scans


@dataclass
class ParseResult:
    entries: list[Entry]
    failed: list[RawEntry]
    quality: list[VolumeQuality]
    pseudonyms: list[tuple[str, str]]
    two_scan: float | None


def _parse_volume(raw: list[RawEntry], year: int) -> tuple[list[Entry], list[RawEntry]]:
    entries, failed, previous = [], [], None
    for r in raw:
        try:
            e = parse_entry(r, year, previous)
        except Exception:                      # one odd entry must not end a 25-minute run
            log.exception("entry %s %s", r.volume, r.numbers or r.reg_key)
            e = None
        if e is None:
            failed.append(r)
        else:
            entries.append(e)
            previous = e.title
    return entries, failed


def _best_binding(text: str, v: Volume) -> tuple[tuple[list[Entry], list[RawEntry]], list[str]]:
    """The parsed volume; for 'auto' (1923: both bindings occur) the binding that reads more entries."""
    layouts = ("end", "after") if v.layout == "auto" else (v.layout,)
    best = None
    for layout in layouts:
        raw, index_lines, _ = split_volume(text, v.identifier, layout)
        parsed = _parse_volume(raw, v.year)
        if best is None or len(parsed[0]) > len(best[0][0]):
            best = (parsed, index_lines)
    return best


def parse_all(cce_dir: Path) -> ParseResult:
    volumes = select(cce_dir / "volumes.tsv")
    progress = Progress("cce parse (volumes)", len(volumes))
    per_volume: dict[str, tuple[list[Entry], list[RawEntry]]] = {}
    index_by_year: dict[int, list] = defaultdict(list)
    index_volume_of_year: dict[int, list[str]] = defaultdict(list)
    for v in volumes:
        text = (cce_dir / "djvu_txt" / v.file).read_text(encoding="utf-8", errors="replace")
        per_volume[v.identifier], index_lines = _best_binding(text, v)
        if index_lines:
            index_by_year[v.year] += parse_index(index_lines, v.year)
            index_volume_of_year[v.year].append(v.identifier)
        progress.advance()

    # two scans of one year: keep the first, measure agreement on the common numbers
    kept: list[Entry] = []
    seen: set[tuple[int, int]] = set()
    agreements = []
    by_year = defaultdict(list)
    for v in volumes:
        by_year[v.year].append(v)
    duplicates_of: dict[str, str] = {}
    for year, vols in by_year.items():
        for i, a in enumerate(vols):
            for b in vols[i + 1:]:
                na = {n for e in per_volume[a.identifier][0] for n in e.numbers}
                nb = {n for e in per_volume[b.identifier][0] for n in e.numbers}
                if len(na & nb) >= TWO_SCAN_MIN_OVERLAP:
                    agreements.append(two_scan_agreement(per_volume[a.identifier][0], per_volume[b.identifier][0]))
                    duplicates_of[b.identifier] = a.identifier

    pseudonyms: list[tuple[str, str]] = []
    quality: list[VolumeQuality] = []
    for year, vols in by_year.items():
        year_entries = [e for v in vols if v.identifier not in duplicates_of for e in per_volume[v.identifier][0]]
        stats = attach(year_entries, index_by_year.get(year, [])) if index_by_year.get(year) else None
        if stats:
            pseudonyms += stats.pseudonyms
        for v in vols:
            entries, failed = per_volume[v.identifier]
            vol_stats = stats if stats and v.identifier in index_volume_of_year[year] else None
            q = for_volume(v, entries, failed, vol_stats)
            if v.identifier in duplicates_of:
                q.notes.append(f"second scan of {duplicates_of[v.identifier]}, not in the snapshot")
            quality.append(q)
            if v.identifier in duplicates_of:
                continue
            for e in entries:
                key = (e.year, e.numbers[0]) if e.numbers else None
                if key and key in seen:
                    continue
                if key:
                    seen.add(key)
                kept.append(e)
    failed_all = [r for v in volumes if v.identifier not in duplicates_of for r in per_volume[v.identifier][1]]
    two_scan = sum(agreements) / len(agreements) if agreements else None
    return ParseResult(kept, failed_all, quality, sorted(set(pseudonyms)), two_scan)


def write(result: ParseResult, cce_dir: Path) -> None:
    with gzip.open(cce_dir / SNAPSHOT_FILE, "wt", encoding="utf-8") as f:
        for e in result.entries:
            f.write(json.dumps(e.to_json(), ensure_ascii=False) + "\n")
    with gzip.open(cce_dir / FAILED_FILE, "wt", encoding="utf-8") as f:
        for r in result.failed:
            f.write(json.dumps(asdict(r), ensure_ascii=False) + "\n")
    (cce_dir / QUALITY_FILE).write_text(json.dumps({
        "volumes": [asdict(q) for q in result.quality],
        "pseudonyms": result.pseudonyms,
        "two_scan": result.two_scan,
    }, ensure_ascii=False, indent=1), encoding="utf-8")


def read(path: Path, lean: bool = False) -> Iterator[Entry]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            d = json.loads(line)
            if lean:                      # the measurement needs neither raw text nor claimant
                d["raw"], d["claimant"] = "", None
            yield Entry.from_json(d)


def sample(cce_dir: Path, n: int, seed: int) -> Path:
    """n random entries (parsed record + raw text) for the agent review; the lines are drawn
    by index, so the snapshot is never held in memory."""
    with gzip.open(cce_dir / SNAPSHOT_FILE, "rt", encoding="utf-8") as f:
        total = sum(1 for _ in f)
    wanted = set(random.Random(seed).sample(range(total), min(n, total)))
    out = cce_dir / SAMPLE_FILE
    with gzip.open(cce_dir / SNAPSHOT_FILE, "rt", encoding="utf-8") as f, open(out, "w", encoding="utf-8") as o:
        for i, line in enumerate(f):
            if i in wanted:
                o.write(line)
    return out
