# lab-discs (#366): the build's own disc merge on exported files gives the build's discs.

import json

import pytest

from catalogue.disc_candidates import record_disc_decision
from rebuild.db import connect_build
from rebuild.lab.disc_report import write_report
from rebuild.lab.discs import run_discs
from rebuild.lab.export import export_lab
from rebuild.lab.files import open_export
from rebuild.stage_b_discs import run_discs as build_discs
from tests.integration.catalogue.test_disc_merge_copies import dnb, record
from tests.rebuild_helpers import build_through

RA = ["gramophone|0RA|1309|", "gramophone|0RA|1310|"]


def _number(n):
    return {"family": "gramophone", "body": f"LAB|{n}|"}


def _plant(conn) -> dict[str, tuple[int, int]]:
    """Discs that each show one verdict: name -> the first records of the two units."""
    d1 = dnb(conn, "lab-d1", ["lab-d2"], sides=RA[:1], **_number(1))
    dnb(conn, "lab-d2", sides=RA[1:], **_number(1))
    joined = (d1, record(conn, "discogs", "lab-g1", sides=RA, **_number(1)))
    for ext, matrix in (("lab-s1", RA[0]), ("lab-s2", RA[1])):
        record(conn, "slub", ext, sides=[matrix], payload={"view": ["Fon-SNP-LAB 7", "O 47 (Bestellnummer)"]})
    shared = [record(conn, source, ext, sides=[RA[0], f"gramophone|0RA|{n}|"], **_number(2))
              for source, ext, n in (("bnf", "lab-b1", 1411), ("discogs", "lab-g2", 1412))]
    rejected = [record(conn, source, ext, sides=RA, **_number(3))
                for source, ext in (("bnf", "lab-b2"), ("discogs", "lab-g3"))]
    record_disc_decision(conn, *rejected, "rejected", "test")
    confirmed = [record(conn, source, ext, sides=RA[:1], **_number(n))
                 for source, ext, n in (("bnf", "lab-b3", 4), ("discogs", "lab-g4", 5))]
    record_disc_decision(conn, *confirmed, "confirmed", "test")
    line, nola = ("Line : tango", None), ("Nola", None)
    titles = (record(conn, "bnf", "lab-b4", listed=[("A", *line), ("B", *nola)], **_number(6)),
              record(conn, "discogs", "lab-g5", listed=[("A", "Nola", RA[0]), ("B", "Line", RA[1])], **_number(6)))
    return {"join": joined, "join_titles": titles, "one_side": tuple(shared), "confirmed": tuple(confirmed), "rejected": tuple(rejected)}


@pytest.fixture
def built(rebuild_url, fixture_store):
    schema = build_through(rebuild_url, "b4", store=fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        planted = _plant(conn)
        build_discs(conn)
        conn.commit()
    return schema, planted


def _groups(rows) -> set[frozenset[int]]:
    discs: dict[int, set[int]] = {}
    for record_id, disc_id in rows:
        discs.setdefault(disc_id, set()).add(record_id)
    return {frozenset(g) for g in discs.values()}


def test_lab_equals_build(rebuild_url, built, tmp_path):
    schema, planted = built
    with connect_build(schema, rebuild_url) as conn:
        sources = {r["id"]: r["source_id"] for r in conn.execute("select id, source_id from source_record")}
        build = _groups(tuple(r.values()) for r in conn.execute("select id, disc_id from source_record"))
    with open_export(export_lab(rebuild_url, tmp_path, schema=schema)) as export:
        out = tmp_path / "run"
        merged = run_discs(export, out)
        report = write_report(export, out, None, 1, merged).read_text(encoding="utf-8")
        second = tmp_path / "again"
        again = write_report(export, second, out, 1, run_discs(export, second)).read_text(encoding="utf-8")
        lab = _groups(tuple(r.values()) for r in export.rows(f"from read_parquet('{out / 'discs.parquet'}')"))
        verdicts = {(r["a"], r["b"]): r["verdict"] for r in export.rows(f"from read_parquet('{out / 'pairs.parquet'}')")}
    assert lab == build
    assert f"{len(build)} of {len(build)} discs hold the same records as in build 1." in report
    assert "joined: 0" in again and "separated: 0" in again and "| one_side | one_side |" in again
    assert any(len({sources[r] for r in g}) > 1 for g in lab)
    assert {len(g) for g in lab if planted["join"][0] in g} == {3}
    assert any(set(planted["join_titles"]) <= g for g in build)
    for name in ("join", "join_titles", "one_side", "confirmed"):
        assert verdicts[planted[name]] == name
    assert planted["rejected"] not in verdicts
    run = json.loads((out / "run.json").read_text(encoding="utf-8"))
    assert run["command"] == "lab-discs" and run["records"] == len(sources) and run["groups"]["decision"]["groups"] == 1
