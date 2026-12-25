"""SLUB importer: items of the SLUB "Archiv der Stimmen", harvested via the DDB API.

Input: slub_index.json (DDB item view) joined with slub_persons.jsonl (GND credits).
"""

import json
import re
from collections.abc import Iterator
from itertools import zip_longest
from pathlib import Path

from catalogue.importers.common import parse_year_range, read_jsonl
from catalogue.importers.model import CopyData, IssueData, MentionData, PersonCredit, SourceRecord
from catalogue.sides import normalise_side

SOURCE_CODE = "slub"
ITEM_URL = "https://www.deutsche-digitale-bibliothek.de/item/"
RECORDED = re.compile(r"\[Aufnahme:\s*(.*?)\]")
FILE_SIDE = re.compile(r"(_\d{2})\.mp3$")
CREDIT = re.compile(r"^(.*?)\s*\((.*)\)$")


def read(data_dir: Path) -> Iterator[SourceRecord]:
    persons = {p["id"]: p for p in read_jsonl(Path(data_dir) / "slub_persons.jsonl")}
    index = json.loads((Path(data_dir) / "slub_index.json").read_text(encoding="utf-8"))
    for item in index:
        p = persons.get(item["id"], {})
        yield SourceRecord(item["id"], {
            "id": item["id"], "label": item.get("label") or [], "view": item.get("view") or [],
            "persons": p.get("persons") or [], "file": p.get("file"),
        })


def _suffixed(view: list[str], suffix: str) -> list[str]:
    tail = f" ({suffix})"
    return [v[:-len(tail)].strip() for v in view if v.endswith(tail)]


def _date(view: list[str]) -> str | None:
    for v in view:
        if v.startswith("Interpretation:"):
            m = RECORDED.search(v)
            if m:
                return m.group(1).strip()
    prefix = "Vorlageform (Art der Zeitangabe): "
    return next((v[len(prefix):].strip() for v in view if v.startswith(prefix)), None)


def _person(entry: dict) -> PersonCredit:
    m = CREDIT.match(entry["name"])
    name, role = (m.group(1), m.group(2)) if m else (entry["name"], None)
    hints = [f"gnd:{entry['gnd']}"] if entry.get("gnd") else []
    return PersonCredit(name, role, hints)


def record_title(payload: dict) -> str | None:
    """The object's title; every mention carries it too."""
    return payload["label"][0] if payload["label"] else None


def issues(payload: dict) -> list[IssueData]:
    """The "(Label)" and "(Katalognummer)" values, paired by position. A number without
    a label stays without a key (a number without a label never matches)."""
    view = payload["view"]
    labels, numbers = _suffixed(view, "Label"), _suffixed(view, "Katalognummer")
    return [IssueData(label, number) for label, number in zip_longest(labels, numbers)]


def _side(payload: dict) -> tuple[str | None, str | None]:
    """(side, side_raw) from the mp3 suffix: _01 is the first side record, _02 the second."""
    m = FILE_SIDE.search(payload.get("file") or "")
    if not m:
        return None, None
    return normalise_side(m.group(1)[1:]), m.group(1)


def derive(payload: dict) -> list[MentionData]:
    view = payload["view"]
    url = ITEM_URL + payload["id"]
    labels = _suffixed(view, "Label")
    catalog = _suffixed(view, "Katalognummer")
    date_text = _date(view)
    year_from, year_to = parse_year_range(date_text)
    shelfmark = next((v for v in view if v.startswith("Fon-SNP-")), None)
    persons = [_person(p) for p in payload["persons"]]
    persons += [PersonCredit(name, "Ensemble", []) for name in _suffixed(view, "Ensemble")]
    side, side_raw = _side(payload)
    copy = CopyData("SLUB Dresden", "D-Dl", shelfmark, digitised=True, listen_url=url)
    return [
        MentionData(
            matrix_raw=raw, label=labels[0] if labels else None,
            catalog_no=catalog[0] if catalog else None,
            title=record_title(payload),
            date_text=date_text, year_from=year_from, year_to=year_to, catalog_url=url,
            persons=list(persons), copies=[copy],
            side=side, side_raw=side_raw, side_uncertain=side is not None,
        )
        for raw in (_suffixed(view, "Matrizennummer") or [""])
    ]
