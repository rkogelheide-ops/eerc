from catalogue.person_names import refresh_person_names


def add(conn, name, gnd=None, wikidata=None):
    return conn.execute("insert into person (name, gnd, wikidata) values (%s, %s, %s) returning id",
                        (name, gnd, wikidata)).fetchone()["id"]


def name_of(conn, pid):
    return conn.execute("select name from person where id = %s", (pid,)).fetchone()["name"]


class Fake:
    def __init__(self):
        self.calls = []

    def __call__(self, kind, ident):
        self.calls.append((kind, ident))
        if kind == "gnd":
            return {"preferredName": "Breuer, Franz Josef"}
        return {"entities": {ident: {"labels": {"de": {"value": "Enrico Caruso"}}}}}


def test_names_come_from_the_authority_files(catalogue_db, tmp_path):
    a = add(catalogue_db, "Breuer", gnd="120553686")
    b = add(catalogue_db, "Caruso", wikidata="Q1")
    c = add(catalogue_db, "Nobody")
    d = add(catalogue_db, "Both", gnd="1", wikidata="Q2")
    fake = Fake()
    assert refresh_person_names(catalogue_db, tmp_path, fetch=fake, pause=0) == 3
    assert name_of(catalogue_db, a) == "Breuer, Franz Josef"
    assert name_of(catalogue_db, b) == "Enrico Caruso"
    assert name_of(catalogue_db, c) == "Nobody"
    assert name_of(catalogue_db, d) == "Breuer, Franz Josef"   # GND wins over Wikidata
    assert ("wikidata", "Q2") not in fake.calls
    assert refresh_person_names(catalogue_db, tmp_path, fetch=fake, pause=0) == 0


def test_cached_answers_are_not_fetched_again(catalogue_db, tmp_path):
    add(catalogue_db, "Breuer", gnd="120553686")
    fake = Fake()
    refresh_person_names(catalogue_db, tmp_path, fetch=fake, pause=0)
    assert len(fake.calls) == 1
    catalogue_db.execute("update person set name = 'Breuer'")
    assert refresh_person_names(catalogue_db, tmp_path, fetch=fake, pause=0) == 1
    assert len(fake.calls) == 1


def test_unknown_id_keeps_the_name_and_is_cached(catalogue_db, tmp_path):
    pid = add(catalogue_db, "Gone", gnd="999")
    calls = []

    def missing(kind, ident):
        calls.append(ident)
        return None

    assert refresh_person_names(catalogue_db, tmp_path, fetch=missing, pause=0) == 0
    assert refresh_person_names(catalogue_db, tmp_path, fetch=missing, pause=0) == 0
    assert name_of(catalogue_db, pid) == "Gone"
    assert calls == ["999"]


def test_broken_cache_file_is_a_miss_and_is_rewritten(catalogue_db, tmp_path):
    add(catalogue_db, "Breuer", gnd="120553686")
    (tmp_path / "gnd-120553686.json").write_text('{"na', encoding="utf-8")
    fake = Fake()
    assert refresh_person_names(catalogue_db, tmp_path, fetch=fake, pause=0) == 1
    assert len(fake.calls) == 1
    assert not list(tmp_path.glob("*.tmp"))
    assert "Breuer, Franz Josef" in (tmp_path / "gnd-120553686.json").read_text(encoding="utf-8")


def test_other_client_error_is_unknown_not_fatal(monkeypatch):
    import urllib.error
    from catalogue import person_names

    def boom(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", {}, None)

    monkeypatch.setattr("urllib.request.urlopen", boom)
    assert person_names._fetch_json("gnd", "1") is None
