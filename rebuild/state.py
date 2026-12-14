"""Build state: one row per step of a sample build (core.build_state).

Schema core holds what outlives every build (build state, baseline snapshots); no build drops it.
A step counts as done only with status 'done', so a stopped build resumes at the failed step.
"""

CORE_DDL = (
    "create schema if not exists core;"
    " create table if not exists core.build_state ("
    "  id bigserial primary key, sample text not null, step text not null,"
    "  started_at timestamptz not null default clock_timestamp(), finished_at timestamptz,"
    "  rows bigint, db_bytes bigint, status text not null default 'running')"
)


def ensure_core(conn) -> None:
    conn.execute(CORE_DDL)
    conn.commit()


def start_step(conn, step: str, sample: str) -> int:
    ensure_core(conn)
    step_id = conn.execute("insert into core.build_state (sample, step) values (%s, %s) returning id",
                           (sample, step)).fetchone()["id"]
    conn.commit()
    return step_id


def finish_step(conn, step_id: int, rows: int, status: str) -> None:
    conn.execute("update core.build_state set finished_at = clock_timestamp(), rows = %s, status = %s,"
                 " db_bytes = pg_database_size(current_database()) where id = %s", (rows, status, step_id))
    conn.commit()


def done_steps(conn, sample: str) -> set[str]:
    ensure_core(conn)
    return {r["step"] for r in conn.execute(
        "select step from core.build_state where sample = %s and status = 'done'", (sample,))}
