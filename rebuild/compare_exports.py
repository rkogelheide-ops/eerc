"""Compare two exported groupings (e.g. a staging build with a local one): same members together?

    python -m rebuild compare-exports A_DIR B_DIR      (uses CATALOGUE_DATABASE_URL)

Each folder holds one gzip CSV (member, grp, method) per kind, as `rebuild-export` writes it or
the local export of build 12 (snapshot-all-b12). Group ids differ between databases, so every
group is named by its smallest member; a member's signature is the set of those names (works:
a side can have several works; empty: not linked). Two partitions are equal exactly when every
member's signature is. Per kind it prints the members on each side, the members only in one,
the members whose signature differs and those whose link methods differ, with a few examples.
Exit code 0 only when nothing differs.

The comparison runs in temporary tables of the rebuild database: millions of members do not
fit in the memory of a Python process next to the database (it stalled Docker with 3.8 GB),
while Postgres spills to disk. Nothing is left behind in the database.
"""

import gzip
import logging
import sys
from dataclasses import dataclass, field
from pathlib import Path

from rebuild.cli import command
from rebuild.db import connect_build, rebuild_url
from rebuild.snapshot import KINDS

log = logging.getLogger(__name__)

EXAMPLES = 5
CHUNK = 1 << 20


@dataclass
class KindDiff:
    members_a: int = 0
    members_b: int = 0
    only_a: int = 0
    only_b: int = 0
    grouping: int = 0
    methods: int = 0
    examples: dict[str, list[str]] = field(default_factory=dict)

    @property
    def equal(self) -> bool:
        return not (self.only_a or self.only_b or self.grouping or self.methods)


def _load(conn, table: str, path: Path) -> None:
    conn.execute(f"create temporary table {table}_raw (member text, grp text, method text) on commit drop")
    with conn.cursor() as cur, cur.copy(f"copy {table}_raw from stdin with (format csv, header)") as copy, \
            gzip.open(path, "rb") as f:
        while data := f.read(CHUNK):
            copy.write(data)
    # Every group named by its smallest member, then one row per member: signature and methods.
    conn.execute(f"""
        create temporary table {table} on commit drop as
        with named as (
            select member, grp, method,
                   case when coalesce(grp, '') <> '' then min(member) over (partition by grp) end as name
            from {table}_raw)
        select member,
               coalesce(string_agg(distinct name, '|' order by name), '') as sig,
               coalesce(string_agg(distinct method, '|' order by method) filter (where method <> ''), '') as methods
        from named group by member""")
    conn.execute(f"create index on {table} (member)")
    conn.execute(f"analyze {table}")


def compare_kind(conn, a: Path, b: Path) -> KindDiff:
    _load(conn, "cmp_a", a)
    _load(conn, "cmp_b", b)
    rows = conn.execute("""
        select a.member as member_a, b.member as member_b,
               a.sig is distinct from b.sig as grouping, a.methods is distinct from b.methods as methods
        from cmp_a a full join cmp_b b on b.member = a.member
        where a.member is null or b.member is null or a.sig <> b.sig or a.methods <> b.methods
        order by coalesce(a.member, b.member)""").fetchall()
    d = KindDiff(members_a=conn.execute("select count(*) n from cmp_a").fetchone()["n"],
                 members_b=conn.execute("select count(*) n from cmp_b").fetchone()["n"])
    lists: dict[str, list[str]] = {"only in A": [], "only in B": [], "grouping": [], "methods": []}
    for r in rows:
        if r["member_b"] is None:
            lists["only in A"].append(r["member_a"])
        elif r["member_a"] is None:
            lists["only in B"].append(r["member_b"])
        else:
            if r["grouping"]:
                lists["grouping"].append(r["member_a"])
            if r["methods"]:
                lists["methods"].append(r["member_a"])
    d.only_a, d.only_b = len(lists["only in A"]), len(lists["only in B"])
    d.grouping, d.methods = len(lists["grouping"]), len(lists["methods"])
    d.examples = {label: members[:EXAMPLES] for label, members in lists.items() if members}
    conn.rollback()   # drops the temporary tables
    return d


def compare_exports(a: Path, b: Path, url: str | None = None) -> dict[str, KindDiff]:
    out = {}
    with connect_build("public", rebuild_url(url)) as conn:
        for kind in KINDS:
            out[kind] = compare_kind(conn, a / f"{kind}.csv.gz", b / f"{kind}.csv.gz")
            log.info("%s compared", kind)
    return out


def report(diffs: dict[str, KindDiff], out=sys.stdout) -> None:
    for kind, d in diffs.items():
        print(f"{kind}: {d.members_a} / {d.members_b} members; only in A {d.only_a}, only in B {d.only_b},"
              f" grouping differs {d.grouping}, methods differ {d.methods}", file=out)
        for label, members in d.examples.items():
            print(f"  {label}, e.g. {', '.join(members)}", file=out)


def run(args) -> None:
    diffs = compare_exports(args.a, args.b)
    report(diffs)
    if not all(d.equal for d in diffs.values()):
        raise SystemExit(1)


def _arguments(parser) -> None:
    parser.add_argument("a", type=Path)
    parser.add_argument("b", type=Path)


run.arguments = _arguments
command("compare-exports")(run)
