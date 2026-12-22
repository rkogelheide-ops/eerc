"""Stage B8: performers and works carried across the entries of one recording (#129).

See catalogue.recording_facts for the rule. The step runs after the merges (B4, B5) and the
recording years (B7); no earlier step reads its tables. Only rows that change are written, so a
rerun is cheap.
"""

import logging

from catalogue.recording_facts import DERIVED_PERSON_SQL, DERIVED_WORK_SQL

log = logging.getLogger(__name__)

_TABLES = (
    ("mention_derived_person", DERIVED_PERSON_SQL, ("mention_id", "person_id", "role_category"),
     ("origin_mention_id",)),
    ("mention_derived_work", DERIVED_WORK_SQL, ("mention_id", "work_id"),
     ("origin_mention_id", "title_kind", "method")),
)


def _sync(conn, table: str, wanted_sql: str, key: tuple[str, ...], values: tuple[str, ...]) -> int:
    """Make table equal to the rows of wanted_sql; returns rows deleted + inserted."""
    columns = (*key, *values)
    conn.execute(f"create temp table wanted on commit drop as {wanted_sql}")
    conn.execute("analyze wanted")
    # keys are never null: "=" lets the planner use hash joins (is not distinct from would loop row by row)
    same = " and ".join([f"w.{c} = t.{c}" for c in key] + [f"w.{c} is not distinct from t.{c}" for c in values])
    deleted = conn.execute(
        f"delete from {table} t where not exists (select 1 from wanted w where {same})").rowcount
    inserted = conn.execute(
        f"insert into {table} ({', '.join(columns)}) select {', '.join('w.' + c for c in columns)} from wanted w"
        f" where not exists (select 1 from {table} t where {same})").rowcount
    conn.execute("drop table wanted")
    return deleted + inserted


def run_recording_facts(conn) -> dict[str, int]:
    """Fill mention_derived_person and mention_derived_work; returns counts."""
    written = sum(_sync(conn, *spec) for spec in _TABLES)
    counts = conn.execute(
        "select (select count(*) from mention_derived_person) derived_performers,"
        " (select count(distinct mention_id) from mention_derived_person) performer_receivers,"
        " (select count(*) from mention_derived_work) derived_works,"
        " (select count(distinct mention_id) from mention_derived_work) work_receivers").fetchone()
    result = {**counts, "rows_written": written}
    log.info("B8 recording facts: %(derived_performers)d derived performers on %(performer_receivers)d entries,"
             " %(derived_works)d derived works on %(work_receivers)d entries (%(rows_written)d rows written)", result)
    return result
