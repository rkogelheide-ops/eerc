"""The entries that share a side of a joined disc, from a run of lab-discs (#381; build step B5b)."""

from pathlib import Path

from catalogue.disc_side_links import sides_of_discs
from rebuild.lab.discs import COLUMNS as DISC_COLUMNS
from rebuild.lab.discs import COMMAND as LAB_DISCS
from rebuild.lab.discs import DISCS
from rebuild.lab.files import Export, quoted, require
from rebuild.lab.persons import LAB_SIDE
from rebuild.lab.report import open_run


def load_sides(export: Export, discs: Path) -> dict[str, int]:
    """Create the table lab_side (mention_id, side_id, how) from the discs of a finished lab-discs run on the
    same export; returns the number of sides, of entries on them, and of entries per way they were found."""
    require(export, {table: DISC_COLUMNS[table] for table in ("mention", "record", "recording")})
    open_run(discs, export, LAB_DISCS)
    found = list(sides_of_discs(export.rows(
        f"with disc as (from read_parquet({quoted(Path(discs) / DISCS)})),"
        " multi as (select disc_id from disc group by 1 having count(*) > 1)"
        " select d.disc_id, m.mention_id, m.record_id, m.merged_recording_id recording_id, rc.matrix_key, m.title, m.side,"
        " r.source"
        " from mention m join record r using (record_id) join disc d on d.record_id = m.record_id join multi on multi.disc_id = d.disc_id"
        " left join recording rc on rc.recording_id = m.merged_recording_id order by d.disc_id, m.mention_id")))
    export.db.execute("drop table if exists lab_side")
    export.db.execute(LAB_SIDE)
    export.db.execute("insert into lab_side select unnest($1::bigint[]), unnest($2::bigint[]), unnest($3::varchar[])",
                      [[one.mention_id for one in found], [one.side_id for one in found], [one.how for one in found]])
    by_matrix = sum(one.how == "matrix" for one in found)
    return {"sides": len({one.side_id for one in found}), "mentions": len(found), "matrix": by_matrix,
            "title": len(found) - by_matrix}
