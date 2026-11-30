"""Hand-made link decisions. Stored by the source's own identifiers, so they
survive every re-import (data model design, section 6, table link_decision)."""

from catalogue.importers.flow import apply_decisions, relink_recordings

STATUSES = ("confirmed", "rejected")


def record_decision(conn, mention_id: int, recording_id: int, status: str, decided_by: str,
                    reason: str | None = None) -> None:
    """Confirm or reject the link of one mention to one recording, then relink."""
    if status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}")
    row = conn.execute(
        "select r.source_id, r.external_id, m.matrix_raw, m.recording_id from mention m"
        " join source_record r on r.id = m.source_record_id where m.id = %s", (mention_id,)).fetchone()
    if row is None:
        raise ValueError(f"no mention {mention_id}")
    conn.execute(
        "insert into link_decision (source_id, external_id, matrix_raw, recording_id, status, reason, decided_by)"
        " values (%s, %s, %s, %s, %s, %s, %s)"
        " on conflict (source_id, external_id, matrix_raw, recording_id) do update"
        " set status = excluded.status, reason = excluded.reason, decided_by = excluded.decided_by,"
        " decided_at = now()",
        (row["source_id"], row["external_id"], row["matrix_raw"], recording_id, status, reason, decided_by))
    touched = apply_decisions(conn, row["source_id"], [row["external_id"]])
    touched.add(recording_id)
    if row["recording_id"] is not None:
        touched.add(row["recording_id"])
    relink_recordings(conn, touched)
    conn.commit()
