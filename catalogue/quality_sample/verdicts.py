"""Verdicts of the hand review (one JSON file outside Git), carry-over between builds, and the rates.

File layout: {"recordings": {"<recording id>": {"note": str, "items": {<row key>: {...}}}}}.
A row key names the source, the record, the credited text and the linked ID (see rows.py), so a
row whose link changed in a later build has a new key: it shows as "to check", and a wrong
verdict whose key is gone counts as fixed.
"""

import json
import math
import os
from pathlib import Path

VERDICTS = {
    "entry": ("right", "wrong", "unsure"),
    "work": ("right", "wrong", "should", "missing", "foreign", "unsure"),
    "person": ("right", "wrong", "mixed", "should", "missing", "foreign", "unsure"),
}
# Fields set with a verdict (a new verdict replaces them) and info ticks (kept across verdicts).
VERDICT_FIELDS = ("verdict", "target", "reason")
TICK_FIELDS = ("role_ok", "name_ok", "duplicate")
CRITERION = 0.05
# "foreign": a credit or work that belongs to another side or disc (a parser error, owner 2026-12-23).
# It counts in its own measure and in no other one.
MEASURES = ("entry", "work", "person", "mixed_page", "foreign", "role_info", "name_info")


class VerdictFile:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.data = {"recordings": {}}
        if self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))

    def get(self, recording_id: int) -> dict:
        saved = self.data["recordings"].get(str(recording_id), {})
        return {"note": saved.get("note", ""), "items": dict(saved.get("items", {}))}

    def _recording(self, recording_id: int) -> dict:
        return self.data["recordings"].setdefault(str(recording_id), {"note": "", "items": {}})

    def set_item(self, recording_id: int, key: str, **fields) -> None:
        unknown = set(fields) - set(VERDICT_FIELDS) - set(TICK_FIELDS)
        if unknown:
            raise ValueError(f"unknown fields: {sorted(unknown)}")
        items = self._recording(recording_id)["items"]
        item = dict(items.get(key, {}))
        if "verdict" in fields:
            item = {k: v for k, v in item.items() if k in TICK_FIELDS}
        item.update({k: v for k, v in fields.items() if v is not None and v != ""})
        items[key] = {k: item[k] for k in (*VERDICT_FIELDS, *TICK_FIELDS) if k in item}
        self._save()

    def set_note(self, recording_id: int, note: str) -> None:
        self._recording(recording_id)["note"] = note
        self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)


def open_rows(rows, saved: dict) -> list[str]:
    """Keys of the rows without a verdict ("to check")."""
    return [r.key for r in rows if "verdict" not in saved["items"].get(r.key, {})]


def rest_right(rows, saved: dict) -> dict[str, dict]:
    return {key: {"verdict": "right"} for key in open_rows(rows, saved)}


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95 % Wilson score interval of k/n; (0, 0) for n = 0."""
    if n == 0:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, centre - half), min(1.0, centre + half)


def _rate(k: int, n: int) -> tuple:
    return (k, n, *wilson(k, n))


def _count(rate: list, unchecked: list, values: list[dict], bad) -> None:
    """One recording in one rate: wrong if any row is bad; else left out while a row has no verdict."""
    if not values:
        return
    if any(bad(v) for v in values):
        rate[0] += 1
        rate[1] += 1
    elif any("verdict" not in v for v in values):
        unchecked[0] += 1
    else:
        rate[1] += 1


def score(reviews, vfile: VerdictFile) -> dict:
    """Rates per measure over [(recording_id, rows)]. A recording counts once per measure, as wrong
    (or missed) if any of its rows is. Unsure rows leave the denominator and are counted. A recording
    with rows not checked yet and none wrong stays out of the rate and is counted as unchecked, so a
    partly checked sample never looks better than it is."""
    tally = {m: {"wrong": [0, 0], "missed": [0, 0], "unsure": 0, "unchecked": [0]} for m in MEASURES}
    fixed, duplicates, to_check = [], [], 0
    for recording_id, rows in reviews:
        saved = vfile.get(recording_id)["items"]
        to_check += len(open_rows(rows, {"items": saved}))
        current = {r.key for r in rows}
        fixed += [k for k, v in saved.items() if k not in current and v.get("verdict") in ("wrong", "mixed")]
        duplicates += [(recording_id, r.key) for r in rows if saved.get(r.key, {}).get("duplicate")]
        for measure in MEASURES:
            t = tally[measure]
            if measure == "foreign":
                mine = [(r, saved.get(r.key, {})) for r in rows if r.kind in ("work", "person")]
                t["unsure"] += sum(v.get("verdict") == "unsure" for _, v in mine)
                _count(t["wrong"], t["unchecked"], [v for _, v in mine if v.get("verdict") != "unsure"],
                       lambda v: v.get("verdict") == "foreign")
                continue
            kind = {"mixed_page": "person", "role_info": "person", "name_info": "person"}.get(measure, measure)
            mine = [(r, saved.get(r.key, {})) for r in rows if r.kind == kind]
            t["unsure"] += sum(v.get("verdict") == "unsure" for _, v in mine)
            mine = [(r, v) for r, v in mine if v.get("verdict") != "unsure"]
            if measure in ("mixed_page", "role_info", "name_info"):
                mine = [(r, v) for r, v in mine if v.get("verdict") != "foreign"]
            if measure in ("entry", "work", "person"):
                _count(t["wrong"], t["unchecked"], [v for _, v in mine], lambda v: v.get("verdict") == "wrong")
            if measure in ("work", "person"):
                # Denominator as for wrong: every recording with a title (a name) can miss a link.
                _count(t["missed"], [0], [v for _, v in mine],
                       lambda v: v.get("verdict") in ("should", "missing"))
            if measure in ("mixed_page", "role_info", "name_info"):
                bad = {"mixed_page": lambda v: v.get("verdict") == "mixed",
                       "role_info": lambda v: v.get("role_ok") is False,
                       "name_info": lambda v: v.get("name_ok") is False}[measure]
                _count(t["wrong"], t["unchecked"], [v for r, v in mine if r.linked_id is not None], bad)
    result = {m: {"wrong": _rate(*t["wrong"]),
                  "missed": _rate(*t["missed"]) if m in ("work", "person") else None,
                  "unsure": t["unsure"], "unchecked": t["unchecked"][0]} for m, t in tally.items()}
    return {**result, "fixed": fixed, "duplicates": duplicates, "to_check": to_check}


def _line(name: str, rate: tuple, info: bool, unchecked: int) -> str:
    k, n, lo, hi = rate
    p = k / n if n else 0.0
    verdict = "(info)" if info else "incomplete" if unchecked else ("pass" if p <= CRITERION else "FAIL")
    return f"{name} {k}/{n} = {100 * p:.1f} % ({100 * lo:.1f}–{100 * hi:.1f} %) ≤ 5 % {verdict}"


def format_rates(result: dict) -> str:
    out = []
    for m in MEASURES:
        info = m.endswith("_info")
        unchecked = result[m]["unchecked"]
        parts = [_line("wrong", result[m]["wrong"], info, unchecked)]
        if result[m]["missed"] is not None:
            parts.append(_line("missed", result[m]["missed"], info, unchecked))
        out.append(f"{m:<11} " + " · ".join(parts) + f" · unsure {result[m]['unsure']} · unchecked {unchecked}")
    out.append(f"to check: {result['to_check']}")
    out.append(f"fixed since an earlier check: {len(result['fixed'])}")
    out += [f"  {key}" for key in result["fixed"]]
    out.append(f"duplicate candidates ticked: {len(result['duplicates'])}")
    out += [f"  recording {rid}: {key}" for rid, key in result["duplicates"]]
    return "\n".join(out)
