"""Persons from authority IDs (data model design, section 9).

Persons are created only from IDs the sources give (GND, BnF, Discogs, SBN; ISNI
travels along). Wikidata rows fill in the other IDs. Persons are merged
automatically only through an equal GND or Wikidata ID; if a row would join
persons with different GND or Wikidata IDs, nothing is merged and the
conflict is logged.

Usage: python -m catalogue.persons   (uses CATALOGUE_DATABASE_URL)
  creates persons from new IDs, links unresolved credits and re-evaluates every
  name link (catalogue.name_linking; after a Wikidata merge any of them can change).
  The import command does the first two after every import.
"""

from psycopg.types.json import Jsonb

from catalogue.roles import role_category, role_term

NOID_ALPHABET = "0123456789bcdfghjkmnpqrstvwxz"
PRIMARY = ("gnd", "bnf", "discogs", "sbn")   # order of preference for a credit's own person
SCALAR_IDS = ("gnd", "wikidata", "bnf", "viaf", "musicbrainz", "discogs", "sbn")
UNIQUE_IDS = ("gnd", "wikidata")


def bnf_check_char(digits: str) -> str:
    """NOID check character of a BnF authority ID (Wikidata P268 includes it)."""
    text = "cb" + digits
    total = sum(pos * (NOID_ALPHABET.index(c) if c in NOID_ALPHABET else 0) for pos, c in enumerate(text, 1))
    return NOID_ALPHABET[total % 29]


def normalise_isni(text: str) -> str:
    text = (text or "").replace(" ", "")
    return text[4:] if text.upper().startswith("ISNI") else text


def _parse_hints(hints: list[str]) -> dict:
    ids = {"isni": []}
    for h in hints or []:
        kind, _, value = h.partition(":")
        if kind == "isni":
            ids["isni"].append(normalise_isni(value))
        elif kind == "bnf":
            ids.setdefault("bnf", value + bnf_check_char(value) if len(value) == 8 else value)
        elif kind in PRIMARY:
            ids.setdefault(kind, value)
    return ids


def create_persons_from_hints(conn) -> int:
    """One person per distinct primary ID not yet known; returns the number created."""
    known = {k: {r[k] for r in conn.execute(f"select {k} from person where {k} is not null")} for k in PRIMARY}
    rows = conn.execute("select name_as_credited, authority_hints from mention_person"
                        " where cardinality(authority_hints) > 0 order by mention_id, position").fetchall()
    new: dict[tuple[str, str], dict] = {}
    for r in rows:
        ids = _parse_hints(r["authority_hints"])
        primary = next((k for k in PRIMARY if ids.get(k)), None)
        if primary is None or ids[primary] in known[primary]:
            continue
        entry = new.setdefault((primary, ids[primary]), {"name": r["name_as_credited"], "isni": []})
        entry["isni"] += [i for i in ids["isni"] if i not in entry["isni"]]
    with conn.cursor() as cur:
        for (kind, value), entry in new.items():
            cur.execute(f"insert into person (name, {kind}, isni) values (%s, %s, %s)",
                        (entry["name"], value, entry["isni"]))
    conn.commit()
    return len(new)


def resolve_credits(conn) -> int:
    """Link unresolved credits to persons by their hints; returns the number linked.

    A credit takes the person of its most preferred hint kind (GND, BnF, Discogs, SBN, ISNI),
    and of those the lowest person id. One statement for all kinds: unnesting the credits'
    hints turns the match into an equality join (hash join; "= any(array)" compared every
    person with every credit), and one pass writes each credit once (five passes, one per
    kind, took 30 min on the full data, most of it scanning and sorting mention_person again).
    """
    cur = conn.execute(
        "update mention_person mp set person_id = x.person_id, link_method = 'authority' from ("
        "  select distinct on (h.mention_id, h.position) h.mention_id, h.position, k.id person_id"
        "  from (select mention_id, position, unnest(authority_hints) hint from mention_person"
        "        where person_id is null and cardinality(authority_hints) > 0) h"
        "  join (select id, 'gnd:' || gnd hint, 1 preference from person where gnd is not null"
        "        union all select id, 'bnf:' || left(bnf, 8), 2 from person where bnf is not null"
        "        union all select id, 'discogs:' || discogs, 3 from person where discogs is not null"
        "        union all select id, 'sbn:' || sbn, 4 from person where sbn is not null"
        "        union all select p.id, 'isni:' || i, 5 from person p, unnest(p.isni) i) k on k.hint = h.hint"
        "  order by h.mention_id, h.position, k.preference, k.id) x"
        " where mp.mention_id = x.mention_id and mp.position = x.position and mp.person_id is null")
    conn.commit()
    return cur.rowcount


def backfill_roles(conn) -> int:
    """Fill role_category/role_term of credits that have none; returns rows updated.

    Only rows from before migration 007 lack them (every insert sets them), so after the
    first run there is nothing to do: then the one query below, a sequential scan of
    mention_person (1.8 s on the full local import), is the whole cost. A partial index
    would make that check instant but would be maintained on each of the ~3M rows the
    first backfill updates on a database fresh from 007; it runs only in rederive_credits.
    """
    roles = [r["role"] for r in conn.execute(
        "select distinct role from mention_person where role_category is null")]
    if not roles:
        conn.commit()
        return 0
    total = 0
    # One pass over the table: a table scan per distinct role takes hours on the full import.
    conn.execute("create temp table if not exists role_map (role text primary key, category text, term text)"
                 " on commit drop")
    conn.execute("truncate role_map")
    with conn.cursor() as cur:
        cur.executemany("insert into role_map (role, category, term) values (%s, %s, %s)",
                        [(r, role_category(r), role_term(r)) for r in roles if r is not None])
    total += conn.execute(
        "update mention_person mp set role_category = m.category, role_term = m.term from role_map m"
        " where mp.role_category is null and mp.role = m.role").rowcount
    if None in roles:
        total += conn.execute(
            "update mention_person set role_category = %s, role_term = %s"
            " where role_category is null and role is null",
            (role_category(None), role_term(None))).rowcount
    conn.commit()
    return total


def merge_persons(conn, keep_id: int, drop_id: int) -> None:
    """Move credits and IDs from drop to keep, leave a redirect, delete drop."""
    keep = conn.execute("select * from person where id = %s", (keep_id,)).fetchone()
    drop = conn.execute("select * from person where id = %s", (drop_id,)).fetchone()
    conn.execute("update mention_person set person_id = %s where person_id = %s", (keep_id, drop_id))
    # Works the dropped person composed or took part in follow the person (#97); without this
    # the delete below fails on the foreign keys to person.
    conn.execute("update work set composer_person_id = %s where composer_person_id = %s", (keep_id, drop_id))
    conn.execute("update work_person set person_id = %s where person_id = %s", (keep_id, drop_id))
    fills = {k: drop[k] for k in SCALAR_IDS + ("birth_text", "death_text") if not keep[k] and drop[k]}
    isni = list(dict.fromkeys(list(keep["isni"]) + list(drop["isni"])))
    conn.execute("update person set " + ", ".join(f"{k} = null" for k in UNIQUE_IDS) + " where id = %s", (drop_id,))
    sets = ", ".join([f"{k} = %({k})s" for k in fills] + ["isni = %(isni)s"])
    conn.execute(f"update person set {sets} where id = %(id)s", {**fills, "isni": isni, "id": keep_id})
    conn.execute("update person_redirect set new_id = %s where new_id = %s", (keep_id, drop_id))
    conn.execute("insert into person_redirect (old_id, new_id) values (%s, %s)", (drop_id, keep_id))
    conn.execute("delete from person where id = %s", (drop_id,))


def _matching(conn, row: dict) -> list[dict]:
    conditions, params = [], {}
    for k in SCALAR_IDS:
        values = [row[k]] if row.get(k) else []
        values += (row.get("also") or {}).get(k, [])
        if values:
            conditions.append(f"{k} = any(%({k})s)")
            params[k] = values
    isni = [normalise_isni(i) for i in row.get("isni") or [] if i]
    if isni:
        conditions.append("isni && %(isni)s")
        params["isni"] = isni
    if not conditions:
        return []
    return conn.execute("select * from person where " + " or ".join(conditions) + " order by id", params).fetchall()


def apply_authority_rows(conn, rows: list[dict]) -> dict:
    """Fill IDs and life dates from Wikidata rows; merge through equal GND/Wikidata only."""
    result = {"updated": 0, "merged": 0, "conflicts": 0}
    for row in rows:
        persons = _matching(conn, row)
        if not persons:
            continue
        for k in UNIQUE_IDS:
            values = {p[k] for p in persons if p[k]} | ({row[k]} if row.get(k) else set())
            if len(values) > 1:
                ids, reason = [p["id"] for p in persons], f"different {k.upper()} IDs: {sorted(values)}"
                # A re-run of the lookup meets the same conflict again; log it once.
                cur = conn.execute(
                    "insert into person_conflict (person_ids, ids, reason) select %s::bigint[], %s, %s"
                    " where not exists (select 1 from person_conflict where person_ids = %s::bigint[] and reason = %s)",
                    (ids, Jsonb(row), reason, ids, reason))
                result["conflicts"] += cur.rowcount
                break
        else:
            keep = persons[0]
            if len(persons) > 1 and any(row.get(k) for k in UNIQUE_IDS):
                for p in persons[1:]:
                    merge_persons(conn, keep["id"], p["id"])
                    result["merged"] += 1
                keep = conn.execute("select * from person where id = %s", (keep["id"],)).fetchone()
                targets = [keep]
            else:
                targets = persons
            for p in targets:
                if _fill(conn, p, row):
                    result["updated"] += 1
    conn.commit()
    return result


def _fill(conn, person: dict, row: dict) -> bool:
    fills = {k: row[k] for k in SCALAR_IDS if row.get(k) and not person[k]}
    if row.get("birth") and not person["birth_text"]:
        fills["birth_text"] = row["birth"]
    if row.get("death") and not person["death_text"]:
        fills["death_text"] = row["death"]
    isni = list(dict.fromkeys(list(person["isni"]) + [normalise_isni(i) for i in row.get("isni") or [] if i]))
    if isni != list(person["isni"]):
        fills["isni"] = isni
    if not fills:
        return False
    sets = ", ".join(f"{k} = %({k})s" for k in fills)
    conn.execute(f"update person set {sets} where id = %(id)s", {**fills, "id": person["id"]})
    return True


def main() -> None:
    from catalogue.db import connect, pipeline_lock
    from catalogue.figures import refresh_figures
    from catalogue.name_linking import link_by_name
    with connect() as conn, pipeline_lock(conn):
        print("persons created:", create_persons_from_hints(conn), "credits linked:", resolve_credits(conn))
        print("linked by name:", link_by_name(conn))
        refresh_figures(conn)   # the search counts credits per person from the snapshot


if __name__ == "__main__":
    main()
