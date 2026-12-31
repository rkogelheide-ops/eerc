# lab-persons (#366): the build's own rules on exported files give the build's links.

import json

import pytest

from catalogue.dominant_name_links import link_by_dominance
from catalogue.name_linking import _AUTHORED, link_by_name
from catalogue.title_person_links import link_by_title
from catalogue.work_composer_links import link_by_work
from rebuild.db import connect_build
from rebuild.lab.discs import run_discs
from rebuild.lab.export import export_lab
from rebuild.lab.files import open_export
from rebuild.lab.persons import credits, run_persons
from rebuild.lab.sides import load_sides
from rebuild.stage_b_side_works import run_side_works
from tests.rebuild_helpers import (build_through, build_with_copies, plant_dominated_name, plant_titled_credit,
                                   plant_twin_works)


def _person(conn, name, **ids):
    return conn.execute("insert into person (name, gnd, discogs) values (%s, %s, %s) returning id",
                        (name, ids.get("gnd"), ids.get("discogs"))).fetchone()["id"]


def _credit(conn, mention, name, category, person=None):
    conn.execute("insert into mention_person (mention_id, position, name_as_credited, role_category, person_id,"
                 " link_method) values (%s, (select coalesce(max(position), 0) + 1 from mention_person where"
                 " mention_id = %s), %s, %s, %s, %s)",
                 (mention, mention, name, category, person, "authority" if person else None))


def _plant(conn) -> None:
    """Open credits that only one rule each can decide."""
    entry, other = [r["id"] for r in conn.execute(
        "select m.id from mention m join source_record r on r.id = m.source_record_id join source s on"
        " s.id = r.source_id where s.code = 'dnb' and m.recording_id is not null and m.link_status = 'confirmed'"
        " order by m.id limit 2")]
    _credit(conn, entry, "Einzig Testperson", "vocal")                      # unique_name
    _credit(conn, other, "Einzig Testperson", "vocal", _person(conn, "Testperson, Einzig", discogs="lab1"))
    anna = _person(conn, "Kontextmann, Anna", gnd="lab2")                   # recording_context
    _person(conn, "Kontextmann, Anton", gnd="lab3")
    _credit(conn, entry, "Anna Kontextmann", "vocal", anna)
    _credit(conn, entry, "A. Kontextmann", "vocal")
    composer = _person(conn, "Werkfrau, Wanda", discogs="lab4")             # work_composer
    work = conn.execute("insert into work (title, composer_person_id, origin, status) values ('W', %s, 'gnd',"
                        " 'authority') returning id", (composer,)).fetchone()["id"]
    conn.execute("insert into mention_work (mention_id, work_id, status, method, build_version)"
                 " values (%s, %s, 'candidate', 'composer_exact', 'test')", (entry, work))
    _credit(conn, entry, "Werkfrau", "author")
    plant_titled_credit(conn)                                              # title_person ...
    _credit(conn, entry, "Theo Titelmann", "composer", _person(conn, "Titelmann, Theo", gnd="lab7"))   # ... not unique
    plant_dominated_name(conn)                                             # dominant_name ...
    _person(conn, "Dominante, T.", gnd="lab5")
    conn.execute("insert into person (name, discogs) values ('Dominante, Testa', 'lab6')")   # ... not unique


@pytest.fixture
def built(rebuild_url, fixture_store):
    schema = build_through(rebuild_url, "b3c", store=fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        _plant(conn)
        for link in (link_by_name, link_by_title, link_by_work, link_by_dominance):
            link(conn)
        conn.commit()
    return schema


def test_lab_equals_build(rebuild_url, built, tmp_path):
    with connect_build(built, rebuild_url) as conn:
        rows = {(r["mention_id"], r["position"]): (r["person_id"], r["link_method"], r["cat"]) for r in conn.execute(
            f"select mp.mention_id, mp.position, mp.person_id, mp.link_method,"
            f" case when mp.person_id is not null then mp.role_category end cat, {_AUTHORED} before from mention_person mp"
            " where cardinality(mp.authority_hints) = 0 and mp.link_method is distinct from 'authority'")}
    with open_export(export_lab(rebuild_url, tmp_path, schema=built)) as export:
        out = run_persons(export, tmp_path / "run")
        lab = {(r["mention_id"], r["position"]): (r["person_id"], r["method"], r["category"])
               for r in export.rows(f"from read_parquet('{out / 'decisions.parquet'}')")}
        again = run_persons(export, tmp_path / "again")          # with the index from the cache
        assert not list(export.rows(f"from read_parquet('{out / 'decisions.parquet'}') except"
                                    f" from read_parquet('{again / 'decisions.parquet'}')"))
        assert len(list((export.folder / "cache").glob("index-*.pkl"))) == 1
    assert lab == rows
    assert {method for _, method, _ in rows.values()} >= {"unique_name", "recording_context", "work_composer",
                                                          "dominant_name", "title_person", None}
    run = json.loads((out / "run.json").read_text(encoding="utf-8"))
    assert run["build"] == 1 and run["credits"] == len(rows) and run["peak_mb"] > 0


def test_moved_work_links_are_undone(rebuild_url, fixture_store, tmp_path):
    schema = build_through(rebuild_url, "b4", store=fixture_store)

    def works(folder):
        with open_export(export_lab(rebuild_url, tmp_path / folder, schema=schema)) as export:
            return {(c.mention_id, c.position): sorted(side.works) for c, side in credits(export)}
    with connect_build(schema, rebuild_url) as conn:
        _, emptied = plant_twin_works(conn)
        composer = _person(conn, "Werkfrau, Wanda", discogs="lab4")
        conn.execute("update work set composer_person_id = %s where id = %s", (composer, emptied))
        conn.execute("update mention_work set method = 'composer_exact' where work_id = %s", (emptied,))
        entry = conn.execute("select mention_id from mention_work where work_id = %s", (emptied,)).fetchone()["mention_id"]
        _credit(conn, entry, "Werkfrau", "author")
        conn.commit()
        before = works("before")
        assert any(m == entry and [link.composer_id for link in links] == [composer]
                   for (m, _), links in before.items())
        assert run_side_works(conn)["emptied"] >= 1
        conn.commit()
    assert works("after") == before


def test_the_copies_give_the_links_of_the_build(rebuild_url, fixture_store, tmp_path):
    schema = build_with_copies(rebuild_url, fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        build = {tuple(r.values()) for r in conn.execute(
            "select mention_id, position, person_id, role_category from mention_person where link_method = 'disc_side'")}
    with open_export(export_lab(rebuild_url, tmp_path, schema=schema)) as export:
        def linked(run):
            return {tuple(r.values()) for r in export.rows(
                "select mention_id, position, person_id, category from"
                f" read_parquet('{run / 'decisions.parquet'}') where method = 'disc_side'")}
        assert linked(run_persons(export, tmp_path / "without")) == set()
        run_discs(export, tmp_path / "discs")
        sides = load_sides(export, tmp_path / "discs")
        assert linked(run_persons(export, tmp_path / "with")) == build
    assert len(build) >= 1 and sides["title"] >= 1
