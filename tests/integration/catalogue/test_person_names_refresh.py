import io
import json
import urllib.error

import pytest

from catalogue.person_names import refresh_person_names


def add(conn, name, gnd=None, wikidata=None):
    return conn.execute("insert into person (name, gnd, wikidata) values (%s, %s, %s) returning id",
                        (name, gnd, wikidata)).fetchone()["id"]


def name_of(conn, pid):
    return conn.execute("select name from person where id = %s", (pid,)).fetchone()["name"]


def add_dnb_record(conn, idn, *fields):
    """A DNB record with person fields given as (tag, [[code, value], ...])."""
    payload = {"cf": {"001": idn}, "df": [[tag, "1", " ", subs] for tag, subs in fields]}
    conn.execute("insert into source_record (source_id, external_id, payload, payload_hash)"
                 " values ((select id from source where code = 'dnb'), %s, %s, %s)",
                 (idn, json.dumps(payload), idn))


def person_field(gnd, name, *extra):
    return [["0", f"(DE-588){gnd}"], ["0", f"https://d-nb.info/gnd/{gnd}"], ["0", f"(DE-101){gnd}"],
            ["a", name], *extra, ["4", "cmp"]]


class Authorities:
    """Stands in for lobid (search and per-ID fetch) and the Wikidata query service."""

    def __init__(self, lobid=None, labels=None, fail=()):
        self.lobid, self.labels, self.fail = lobid or {}, labels or {}, set(fail)
        self.searched, self.fetched, self.queried = [], [], []

    def search(self, ids):
        self.searched += ids
        return {"member": [{"gndIdentifier": i, "preferredName": self.lobid[i]} for i in ids if i in self.lobid]}

    def fetch(self, kind, ident):
        self.fetched.append((kind, ident))
        if ident in self.fail:
            raise urllib.error.HTTPError("u", 500, "Internal Server Error", {}, None)
        return None

    def sparql(self, query):
        qids = [part[3:] for part in query.split() if part.startswith("wd:Q")]
        self.queried += qids
        return {"results": {"bindings": [
            {"item": {"value": f"http://www.wikidata.org/entity/{q}"}, "de": {"value": self.labels[q]}}
            for q in qids if q in self.labels]}}

    def refresh(self, conn, cache_dir, stats=None):
        return refresh_person_names(conn, cache_dir, fetch=self.fetch, search=self.search, sparql=self.sparql,
                                    pause=0, stats=stats)


def test_names_come_from_dnb_records_then_lobid_then_wikidata(catalogue_db, tmp_path):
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
    auth = Authorities(lobid={"120553686": "Breuer, Franz Josef"},
                       labels={"Q1": "Enrico Caruso", "Q2": "Franz Breuer", "Q3": "Lost Label", "Q254": "Mozart"})
    stats = {}
    assert auth.refresh(catalogue_db, tmp_path, stats) == 5
    assert name_of(catalogue_db, mozart) == "Mozart, Wolfgang Amadeus"
    assert name_of(catalogue_db, zeska) == "Zeska, Philipp von"
    assert name_of(catalogue_db, breuer) == "Breuer, Franz Josef"
    assert name_of(catalogue_db, caruso) == "Enrico Caruso"
    assert name_of(catalogue_db, lost) == "Lost Label"
    assert name_of(catalogue_db, nobody) == "Nobody"
    assert name_of(catalogue_db, other) == "Other"
    assert sorted(auth.searched) == ["120553686", "777"]            # lobid only for IDs missing in the DNB records
    assert auth.fetched == [("gnd", "777")]
    assert sorted(auth.queried) == ["Q1", "Q3", "Q999"]             # no query for persons with a GND name
    assert stats == {"dnb": 2, "lobid": 1, "wikidata": 2, "none": 1, "changed": 5, "unchanged": 0}


def source_of(conn, pid):
    return conn.execute("select name_source from person where id = %s", (pid,)).fetchone()["name_source"]


def test_name_source_is_set_also_where_the_name_was_already_right(catalogue_db, tmp_path):
    add_dnb_record(catalogue_db, "1", ("100", person_field("1", "Lincke, Paul")))
    lincke = add(catalogue_db, "Lincke, Paul", gnd="1")             # name already the GND name
    breuer = add(catalogue_db, "Breuer", gnd="120553686")
    caruso = add(catalogue_db, "Caruso", wikidata="Q1")
    nobody = add(catalogue_db, "Nobody", wikidata="Q999")
    auth = Authorities(lobid={"120553686": "Breuer, Franz Josef"}, labels={"Q1": "Enrico Caruso"})
    stats = {}
    assert auth.refresh(catalogue_db, tmp_path, stats) == 2           # names changed: Breuer and Caruso
    assert (stats["changed"], stats["unchanged"]) == (2, 1)
    assert [source_of(catalogue_db, p) for p in (lincke, breuer, caruso, nobody)] == ["gnd", "gnd", "wikidata", None]


def test_withdrawn_dnb_records_give_no_names(catalogue_db, tmp_path):
    add_dnb_record(catalogue_db, "1", ("100", person_field("1", "Linke, Paul")))
    catalogue_db.execute("update source_record set withdrawn_at = now() where external_id = '1'")
    pid = add(catalogue_db, "Paul Lincke", gnd="1")
    auth = Authorities(lobid={"1": "Lincke, Paul"})
    assert auth.refresh(catalogue_db, tmp_path) == 1
    assert name_of(catalogue_db, pid) == "Lincke, Paul"
    assert auth.searched == ["1"]


def test_dnb_spelling_used_most_often_wins(catalogue_db, tmp_path):
    for idn in ("1", "2"):
        add_dnb_record(catalogue_db, idn, ("100", person_field("1", "Lincke, Paul")))
    add_dnb_record(catalogue_db, "3", ("700", person_field("1", "Linke, Paul")))
    pid = add(catalogue_db, "Paul Lincke", gnd="1")
    assert Authorities().refresh(catalogue_db, tmp_path) == 1
    assert name_of(catalogue_db, pid) == "Lincke, Paul"


def test_second_run_asks_nobody_and_changes_nothing(catalogue_db, tmp_path):
    add(catalogue_db, "Breuer", gnd="120553686")
    add(catalogue_db, "Caruso", wikidata="Q1")
    auth = Authorities(lobid={"120553686": "Breuer, Franz Josef"}, labels={"Q1": "Enrico Caruso"})
    assert auth.refresh(catalogue_db, tmp_path) == 2
    stats = {}
    assert auth.refresh(catalogue_db, tmp_path, stats) == 0
    assert (auth.searched, auth.queried) == (["120553686"], ["Q1"])
    assert stats["unchanged"] == 2
    catalogue_db.execute("update person set name = 'Breuer' where gnd is not null")
    assert auth.refresh(catalogue_db, tmp_path) == 1
    assert auth.searched == ["120553686"]


def test_unknown_id_keeps_the_name_and_is_cached(catalogue_db, tmp_path):
    pid = add(catalogue_db, "Gone", gnd="999")
    auth = Authorities()
    assert auth.refresh(catalogue_db, tmp_path) == 0
    assert auth.refresh(catalogue_db, tmp_path) == 0
    assert name_of(catalogue_db, pid) == "Gone"
    assert auth.fetched == [("gnd", "999")]


def test_broken_cache_file_is_a_miss_and_is_rewritten(catalogue_db, tmp_path):
    add(catalogue_db, "Breuer", gnd="120553686")
    (tmp_path / "gnd-120553686.json").write_text('{"na', encoding="utf-8")
    auth = Authorities(lobid={"120553686": "Breuer, Franz Josef"})
    assert auth.refresh(catalogue_db, tmp_path) == 1
    assert auth.searched == ["120553686"]
    assert not list(tmp_path.glob("*.tmp"))
    assert "Breuer, Franz Josef" in (tmp_path / "gnd-names.json").read_text(encoding="utf-8")


def test_other_client_error_skips_the_id_without_caching(catalogue_db, tmp_path, monkeypatch):
    """Only 404/410 mean "unknown"; 401/403/408 may pass, so the ID is asked again next run."""
    from catalogue import person_names
    pid = add(catalogue_db, "Breuer", gnd="120553686")
    for code in (401, 403, 408):
        def boom(request, timeout, code=code):
            raise urllib.error.HTTPError(request.full_url, code, "error", {}, None)

        monkeypatch.setattr("urllib.request.urlopen", boom)
        assert refresh_person_names(catalogue_db, tmp_path, pause=0) == 0
        assert name_of(catalogue_db, pid) == "Breuer"
        cached = tmp_path / "gnd-names.json"
        assert not cached.exists() or "120553686" not in cached.read_text(encoding="utf-8")
        with pytest.raises(urllib.error.HTTPError):
            person_names._fetch_json("gnd", "120553686")


def test_not_found_is_cached_as_unknown(catalogue_db, tmp_path, monkeypatch):
    add(catalogue_db, "Gone", gnd="999")

    def gone(request, timeout):
        if "search" in request.full_url:
            return io.BytesIO(b'{"member": []}')
        raise urllib.error.HTTPError(request.full_url, 404, "Not Found", {}, None)

    monkeypatch.setattr("urllib.request.urlopen", gone)
    assert refresh_person_names(catalogue_db, tmp_path, pause=0) == 0
    assert json.loads((tmp_path / "gnd-names.json").read_text(encoding="utf-8")) == {"999": None}


def test_persistent_server_error_skips_the_id_without_caching(catalogue_db, tmp_path):
    bad = add(catalogue_db, "Bad", gnd="500")
    good = add(catalogue_db, "Good", gnd="1")
    auth = Authorities(lobid={"1": "Fine, Name"}, fail={"500"})
    assert auth.refresh(catalogue_db, tmp_path) == 1
    assert name_of(catalogue_db, bad) == "Bad"
    assert name_of(catalogue_db, good) == "Fine, Name"
    assert '"500"' not in (tmp_path / "gnd-names.json").read_text(encoding="utf-8")


def test_no_transaction_is_open_while_asking_the_authorities(catalogue_db, tmp_path):
    from psycopg.pq import TransactionStatus
    add(catalogue_db, "Breuer", gnd="120553686")
    auth = Authorities(lobid={"120553686": "Breuer, Franz Josef"})
    seen = []
    search = auth.search
    auth.search = lambda ids: seen.append(catalogue_db.info.transaction_status) or search(ids)
    auth.refresh(catalogue_db, tmp_path)
    assert seen == [TransactionStatus.IDLE]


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
    auth = Authorities(lobid={"11670313X": "Goehr, Walter"})
    monkeypatch.setattr(person_names, "_search_lobid", auth.search)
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
