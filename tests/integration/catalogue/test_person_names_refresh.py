"""person-names: display names from the DNB records and the authority store (no network)."""

import json
from datetime import date

import pytest

from catalogue.authorities.store import AuthorityStore
from catalogue.person_names import refresh_person_names

DAY = date(2026, 12, 3)


def add(conn, name, gnd=None, wikidata=None):
    return conn.execute("insert into person (name, gnd, wikidata) values (%s, %s, %s) returning id",
                        (name, gnd, wikidata)).fetchone()["id"]


def name_of(conn, pid):
    return conn.execute("select name from person where id = %s", (pid,)).fetchone()["name"]


def source_of(conn, pid):
    return conn.execute("select name_source from person where id = %s", (pid,)).fetchone()["name_source"]


def add_dnb_record(conn, idn, *fields):
    """A DNB record with person fields given as (tag, [[code, value], ...])."""
    payload = {"cf": {"001": idn}, "df": [[tag, "1", " ", subs] for tag, subs in fields]}
    conn.execute("insert into source_record (source_id, external_id, payload, payload_hash)"
                 " values ((select id from source where code = 'dnb'), %s, %s, %s)",
                 (idn, json.dumps(payload), idn))


def person_field(gnd, name, *extra):
    return [["0", f"(DE-588){gnd}"], ["0", f"https://d-nb.info/gnd/{gnd}"], ["0", f"(DE-101){gnd}"],
            ["a", name], *extra, ["4", "cmp"]]


def store_with(folder, names=None, labels=None):
    store = AuthorityStore(folder)
    for gnd, name in (names or {}).items():
        store.put("gnd-names", gnd, name, DAY)
    for qid, label in (labels or {}).items():
        store.put("wikidata-labels", qid, label, DAY)
    store.save()
    return store


def test_names_come_from_dnb_records_then_gnd_then_wikidata(catalogue_db, tmp_path):
    add_dnb_record(catalogue_db, "1", ("100", person_field("118584596", "Mozart, Wolfgang Amadeus")),
                   ("700", person_field("116983841", "Zeska, Philipp \u0098von\u009c")))
    add_dnb_record(catalogue_db, "2", ("700", [["0", "(DE-101)999"], ["a", "Not a GND field"]]))
    mozart = add(catalogue_db, "Mozart", gnd="118584596", wikidata="Q254")
    zeska = add(catalogue_db, "Zeska", gnd="116983841")
    breuer = add(catalogue_db, "Breuer", gnd="120553686", wikidata="Q2")
    caruso = add(catalogue_db, "Caruso", wikidata="Q1")
    lost = add(catalogue_db, "Lost", gnd="777", wikidata="Q3")     # GND without a name: Wikidata label
    nobody = add(catalogue_db, "Nobody")
    other = add(catalogue_db, "Other", wikidata="Q999")             # Wikidata without a label: kept
    store = store_with(tmp_path, names={"120553686": "Breuer, Franz Josef", "777": None},
                       labels={"Q1": "Enrico Caruso", "Q2": "Franz Breuer", "Q3": "Lost Label", "Q999": None})
    stats = {}
    assert refresh_person_names(catalogue_db, store, stats) == 5
    assert name_of(catalogue_db, mozart) == "Mozart, Wolfgang Amadeus"
    assert name_of(catalogue_db, zeska) == "Zeska, Philipp von"
    assert name_of(catalogue_db, breuer) == "Breuer, Franz Josef"
    assert name_of(catalogue_db, caruso) == "Enrico Caruso"
    assert name_of(catalogue_db, lost) == "Lost Label"
    assert name_of(catalogue_db, nobody) == "Nobody"
    assert name_of(catalogue_db, other) == "Other"
    assert stats == {"dnb": 2, "lobid": 1, "wikidata": 2, "none": 1, "changed": 5, "unchanged": 0,
                     "not_in_store": 0}


def test_name_source_is_set_also_where_the_name_was_already_right(catalogue_db, tmp_path):
    add_dnb_record(catalogue_db, "1", ("100", person_field("1", "Lincke, Paul")))
    lincke = add(catalogue_db, "Lincke, Paul", gnd="1")             # name already the GND name
    breuer = add(catalogue_db, "Breuer", gnd="120553686")
    caruso = add(catalogue_db, "Caruso", wikidata="Q1")
    nobody = add(catalogue_db, "Nobody", wikidata="Q999")
    store = store_with(tmp_path, names={"120553686": "Breuer, Franz Josef"},
                       labels={"Q1": "Enrico Caruso", "Q999": None})
    stats = {}
    assert refresh_person_names(catalogue_db, store, stats) == 2      # names changed: Breuer and Caruso
    assert (stats["changed"], stats["unchanged"]) == (2, 1)
    assert [source_of(catalogue_db, p) for p in (lincke, breuer, caruso, nobody)] == ["gnd", "gnd", "wikidata", None]


def test_withdrawn_dnb_records_give_no_names(catalogue_db, tmp_path):
    add_dnb_record(catalogue_db, "1", ("100", person_field("1", "Linke, Paul")))
    catalogue_db.execute("update source_record set withdrawn_at = now() where external_id = '1'")
    pid = add(catalogue_db, "Paul Lincke", gnd="1")
    assert refresh_person_names(catalogue_db, store_with(tmp_path, names={"1": "Lincke, Paul"})) == 1
    assert name_of(catalogue_db, pid) == "Lincke, Paul"


def test_dnb_spelling_used_most_often_wins(catalogue_db, tmp_path):
    for idn in ("1", "2"):
        add_dnb_record(catalogue_db, idn, ("100", person_field("1", "Lincke, Paul")))
    add_dnb_record(catalogue_db, "3", ("700", person_field("1", "Linke, Paul")))
    pid = add(catalogue_db, "Paul Lincke", gnd="1")
    assert refresh_person_names(catalogue_db, store_with(tmp_path, names={"x": None})) == 1
    assert name_of(catalogue_db, pid) == "Lincke, Paul"


def test_second_run_changes_nothing(catalogue_db, tmp_path):
    add(catalogue_db, "Breuer", gnd="120553686")
    add(catalogue_db, "Caruso", wikidata="Q1")
    store = store_with(tmp_path, names={"120553686": "Breuer, Franz Josef"}, labels={"Q1": "Enrico Caruso"})
    assert refresh_person_names(catalogue_db, store) == 2
    stats = {}
    assert refresh_person_names(catalogue_db, store, stats) == 0
    assert stats["unchanged"] == 2


def test_unknown_id_keeps_the_name(catalogue_db, tmp_path):
    pid = add(catalogue_db, "Gone", gnd="999")
    assert refresh_person_names(catalogue_db, store_with(tmp_path, names={"999": None})) == 0
    assert name_of(catalogue_db, pid) == "Gone"


def test_ids_missing_from_store_are_counted(catalogue_db, tmp_path):
    pid = add(catalogue_db, "Breuer", gnd="120553686", wikidata="Q2")
    add(catalogue_db, "Caruso", wikidata="Q1")
    store = store_with(tmp_path, labels={"Q2": "Franz Breuer"})
    stats = {}
    assert refresh_person_names(catalogue_db, store, stats) == 1
    assert name_of(catalogue_db, pid) == "Franz Breuer"              # GND not in store yet: label meanwhile
    assert stats["not_in_store"] == 2                                # GND 120553686 and Q1


def test_main_always_relinks_names(catalogue_db, tmp_path, monkeypatch, capsys):
    from catalogue import person_names
    pid = add(catalogue_db, "Old Name", gnd="11670313X")
    record = catalogue_db.execute("insert into source_record (source_id, external_id, payload, payload_hash)"
                                  " select id, 'x', '{}', '' from source where code = 'dnb' returning id"
                                  ).fetchone()["id"]
    mention = catalogue_db.execute("insert into mention (source_record_id, normalizer_version) values (%s, 'test')"
                                   " returning id", (record,)).fetchone()["id"]
    catalogue_db.execute("insert into mention_person (mention_id, position, name_as_credited, role_category)"
                         " values (%s, 0, 'Walter Goehr', 'conductor')", (mention,))
    catalogue_db.commit()
    store_with(tmp_path, names={"11670313X": "Goehr, Walter"})
    relinked = []
    original = person_names.link_by_name
    monkeypatch.setattr(person_names, "link_by_name", lambda conn: relinked.append(1) or original(conn))

    person_names.main(tmp_path)
    catalogue_db.rollback()
    assert catalogue_db.execute("select person_id, link_method from mention_person").fetchone() == \
        {"person_id": pid, "link_method": "unique_name"}
    assert relinked == [1]
    # No name changed, but the wikidata job may have changed the IDs the decisions use
    # (V2: a surname-only author needs a GND or Wikidata ID): evaluate the links again.
    person_names.main(tmp_path)
    assert relinked == [1, 1]
    catalogue_db.rollback()
    assert catalogue_db.execute("select person_id from mention_person").fetchone()["person_id"] == pid
    assert "linked by name" in capsys.readouterr().out


def test_consumers_refuse_an_empty_store(catalogue_db, tmp_path):
    from catalogue import person_names, wikidata
    add(catalogue_db, "Breuer", gnd="1")
    catalogue_db.commit()
    for main in (person_names.main, wikidata.main):
        with pytest.raises(SystemExit, match="authority store .* is empty"):
            main(tmp_path / "missing")


def test_consumers_open_no_connection(catalogue_db, tmp_path, monkeypatch):
    from catalogue import person_names, wikidata

    def no_network(*args, **kwargs):
        raise AssertionError("no network access expected")

    monkeypatch.setattr("urllib.request.urlopen", no_network)
    add(catalogue_db, "Breuer", gnd="1", wikidata="Q1")
    add(catalogue_db, "Caruso", wikidata="Q2")
    catalogue_db.commit()
    store = store_with(tmp_path, names={"1": "Breuer, Franz"})
    store.put("wikidata-by-gnd", "1", [{"wikidata": "Q1", "gnd": ["1"], "bnf": [], "viaf": ["5"], "musicbrainz": [],
                                        "discogs": [], "isni": [], "birth": ["1900"], "death": []}], DAY)
    store.save()
    wikidata.main(tmp_path)
    person_names.main(tmp_path)


def test_consumers_refuse_a_store_without_their_files(catalogue_db, tmp_path):
    # Review finding: after a fetch of only some steps the store is not empty, but a
    # consumer whose own files are missing would find nothing for anybody.
    from catalogue import person_names, wikidata
    add(catalogue_db, "Breuer", gnd="1")
    catalogue_db.commit()
    only_items = AuthorityStore(tmp_path / "items")
    only_items.put("wikidata-by-discogs", "9", [], DAY)
    only_items.save()
    with pytest.raises(SystemExit, match="has no gnd-names or wikidata-labels"):
        person_names.main(tmp_path / "items")
    store_with(tmp_path / "names", names={"1": "Breuer, Franz"})
    with pytest.raises(SystemExit, match="has no wikidata-by-"):
        wikidata.main(tmp_path / "names")
