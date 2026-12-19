"""Comparing two exported groupings: group ids differ, partitions and methods count."""

import gzip

from rebuild.compare_exports import compare_exports
from rebuild.snapshot import KINDS


def _write(folder, rows_by_kind):
    folder.mkdir(parents=True, exist_ok=True)
    for kind in KINDS:
        rows = rows_by_kind.get(kind, [])
        with gzip.open(folder / f"{kind}.csv.gz", "wt", encoding="utf-8", newline="") as f:
            f.write("member,grp,method\n" + "".join(f"{m},{g},{meth}\n" for m, g, meth in rows))
    return folder


def test_same_partition_under_other_group_ids_is_equal(rebuild_url, tmp_path):
    a = _write(tmp_path / "a", {"disc": [("x", 1, ""), ("y", 1, ""), ("z", 2, "")],
                                "works": [("s1", 7, "gnd"), ("s1", 8, "local"), ("s2", 7, "gnd"), ("s3", "", "")]})
    b = _write(tmp_path / "b", {"disc": [("x", 50, ""), ("y", 50, ""), ("z", 9, "")],
                                "works": [("s1", 3, "local"), ("s1", 4, "gnd"), ("s2", 4, "gnd"), ("s3", "", "")]})
    assert all(d.equal for d in compare_exports(a, b, rebuild_url).values())


def test_split_groups_missing_members_and_other_methods_are_reported(rebuild_url, tmp_path):
    a = _write(tmp_path / "a", {"disc": [("x", 1, ""), ("y", 1, ""), ("z", 2, "")],
                                "person": [("c1", 5, "gnd"), ("c2", 5, "gnd")]})
    b = _write(tmp_path / "b", {"disc": [("x", 1, ""), ("y", 3, ""), ("w", 2, "")],
                                "person": [("c1", 5, "gnd"), ("c2", 5, "unique_name")]})
    d = compare_exports(a, b, rebuild_url)
    assert (d["disc"].grouping, d["disc"].only_a, d["disc"].only_b) == (1, 1, 1)
    assert d["disc"].examples == {"grouping": ["y"], "only in A": ["z"], "only in B": ["w"]}
    assert (d["person"].methods, d["person"].grouping) == (1, 0) and d["person"].examples == {"methods": ["c2"]}
