"""Check the hand-labelled DNB credit sample against the links in the database.

For every sample credit the credit rows are found by DNB IDN, source line (`source_text`) and
parsed name. A credit with an expected `gnd` (or `discogs`, a person without GND) must be linked
to the person with that ID; a credit with neither must stay unlinked. A link to another person,
or a link where none is expected, is WRONG (exit code 1). An expected link that is missing is
only reported ("missed"), as is a sample credit without any row ("not found").

Usage: python -m catalogue.check_credit_sample <sample.jsonl>   (uses CATALOGUE_DATABASE_URL)
"""

import json
import sys
from pathlib import Path

from catalogue.db import connect

ROWS = """
select mp.position, mp.person_id, mp.link_method, p.gnd, p.discogs, p.name as person_name
from mention_person mp
join mention m on m.id = mp.mention_id
join source_record sr on sr.id = m.source_record_id
join source s on s.id = sr.source_id and s.code = 'dnb'
left join person p on p.id = mp.person_id
where sr.external_id = %s and mp.source_text = %s and mp.name_as_credited = %s
"""


def _expected(credit: dict) -> tuple[str, str] | None:
    if credit.get("gnd"):
        return ("gnd", str(credit["gnd"]))
    if credit.get("discogs"):
        return ("discogs", str(credit["discogs"]))
    return None


def check_sample(conn, lines) -> dict:
    """Returns {"wrong": [...], "missed": [...], "not_found": [...], "checked": n} of message strings."""
    result = {"wrong": [], "missed": [], "not_found": [], "checked": 0}
    for line in lines:
        if not line.strip():
            continue
        entry = json.loads(line)
        for credit in entry["credits"]:
            expected = _expected(credit)
            rows = conn.execute(ROWS, (entry["idn"], entry["text"], credit["name"])).fetchall()
            label = f"{entry['idn']} {entry['field']} {credit['name']!r} in {entry['text']!r}"
            if not rows:
                result["not_found"].append(label)
                continue
            for row in rows:
                result["checked"] += 1
                linked = (row["person_id"] is not None)
                if expected is None:
                    if linked:
                        result["wrong"].append(f"{label}: linked to person {row['person_id']} "
                                               f"({row['person_name']}, {row['link_method']}), expected unlinked")
                    continue
                kind, ident = expected
                if not linked:
                    result["missed"].append(f"{label}: expected {kind} {ident}, unlinked")
                elif row[kind] != ident:
                    result["wrong"].append(f"{label}: linked to person {row['person_id']} "
                                           f"({row['person_name']}, {kind} {row[kind]}, {row['link_method']}), "
                                           f"expected {kind} {ident}")
    return result


def main(path: str) -> int:
    with connect() as conn:
        result = check_sample(conn, Path(path).read_text(encoding="utf-8").splitlines())
    for key in ("wrong", "missed", "not_found"):
        print(f"{key.upper()} ({len(result[key])}):")
        for message in result[key]:
            print("  ", message)
    print(f"checked {result['checked']} credit rows")
    return 1 if result["wrong"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
