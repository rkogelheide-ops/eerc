# Read-only report of the GND links by name (#136): links, several candidates, the owner's sample.

import csv
import gzip
import json

from catalogue.gnd_by_name import write_report
from catalogue.gnd_snapshots import PERSONS
from tests.catalogue_web_data import add_person, add_statement


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def snapshot(folder, *records):
    folder.mkdir(parents=True, exist_ok=True)
    with gzip.open(folder / PERSONS.file, "wt", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps({"variants": [], "death": None, "types": ["Person"], "occupations": ["Musiker"]} | r))
            f.write("\n")
    (folder / PERSONS.marker).write_text(json.dumps({"records": len(records)}))
    return folder / PERSONS.file


def test_report_files(catalogue_db, tmp_path):
    conn = catalogue_db
    moritz = add_person(conn, "Edvard Moritz", discogs="7337203")
    holder = add_person(conn, "Burr, Henry", gnd="1217250875", discogs="3068291")
    burr = add_person(conn, "Henry Burr", discogs="409830")
    orchestra = add_person(conn, "Odeon-Orchester Edvard Moritz", discogs="11")
    kreuder = add_person(conn, "Peter Kreuder", discogs="12")
    for n, (pid, year, category) in enumerate(((moritz, 1941, "performer"), (burr, 1902, "vocal"),
                                               (holder, 1910, "vocal"), (orchestra, 1941, "ensemble"),
                                               (kreuder, 1931, "composer"))):
        add_statement(conn, external_id=f"r{n}", recording_key=f"lindstrom|BE|{n}|", year_from=year,
                      credits=(("x", "x", pid, category),))
    path = snapshot(tmp_path / "persons",
                    {"gnd": "1024128849", "name": "Moritz, Edvard", "birth": "1891-02-23", "death": "1974-09-30",
                     "occupations": ["Komponist", "Geiger"]},
                    {"gnd": "1217250875", "name": "Burr, Henry", "birth": "1885", "death": "1941"},
                    {"gnd": "118566725", "name": "Kreuder, Peter", "birth": "1905-08-18", "death": "1981-06-28"},
                    {"gnd": "136523870", "name": "Kreuder, Peter", "birth": "1870-03-28", "death": "1930-11-05"})
    before = conn.execute("select * from person order by id").fetchall()

    counts = write_report(conn, path, tmp_path / "out")

    assert conn.execute("select * from person order by id").fetchall() == before
    links = {int(r["person_id"]): r for r in read(tmp_path / "out" / "links.csv")}
    assert set(links) == {moritz, burr}
    assert (links[moritz]["gnd"], links[moritz]["birth"], links[moritz]["occupations"]) == \
        ("1024128849", "1891-02-23", "Komponist; Geiger")
    assert links[moritz]["merge_with_id"] == ""
    assert (int(links[burr]["merge_with_id"]), links[burr]["merge_with_discogs"]) == (holder, "3068291")
    several = read(tmp_path / "out" / "several.csv")
    assert [(int(r["person_id"]), r["outcome"]) for r in several] == [(kreuder, "several")]
    assert "136523870" in several[0]["candidates"]
    assert {int(r["person_id"]) for r in read(tmp_path / "out" / "sample.csv")} == {moritz, burr}
    assert counts["links"] == 2 and counts["gnd_by_name_linked"] == 2 and counts["gnd_by_name_several"] == 1


def test_report_keeps_the_row_the_build_keeps(catalogue_db, tmp_path):
    conn = catalogue_db
    many = add_person(conn, "Frank Luther (2)", discogs="793506")      # more credits in all
    public = add_person(conn, "Frank Luther", discogs="2208532")       # more public credits
    for n, pid in enumerate((many, many, many, public)):
        add_statement(conn, external_id=f"l{n}", recording_key=f"lindstrom|BE|l{n}|", year_from=1930,
                      credits=(("x", "x", pid, "vocal"),))
    conn.execute("insert into person_figures (person_id, public_credits) values (%s, 1), (%s, 9)", (many, public))
    conn.commit()
    path = snapshot(tmp_path / "persons", {"gnd": "1026719860", "name": "Luther, Frank", "birth": "1905-08-04"})
    write_report(conn, path, tmp_path / "out")
    links = {int(r["person_id"]): r for r in read(tmp_path / "out" / "links.csv")}
    assert links[many]["merge_with_id"] == "" and int(links[public]["merge_with_id"]) == many
