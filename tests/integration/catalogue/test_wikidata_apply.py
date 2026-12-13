"""wikidata: authority IDs and life dates from the store (no network)."""

from datetime import date

from catalogue.authorities.clients import parse_items
from catalogue.authorities.store import AuthorityStore
from catalogue.persons import apply_authority_rows
from catalogue.wikidata import apply_from_store, parse_bindings

DAY = date(2026, 12, 3)
COLUMNS = "name, gnd, wikidata, viaf, musicbrainz, discogs, bnf, isni, birth_text, death_text"


def b(item, **values):
    row = {"item": {"type": "uri", "value": f"http://www.wikidata.org/entity/{item}"}}
    row.update({k: {"type": "literal", "value": v} for k, v in values.items()})
    return row


ANSWER = {"results": {"bindings": [
    b("Q1", gnd="1", isni="0000 0001 2096 0218", birth="1857-05-17T00:00:00Z", discogs="44"),
    b("Q1", gnd="1", viaf="7"),
    b("Q2", gnd="2", viaf="555", discogs="44"),
    b("Q3", discogs="30", bnf="cb1"),
]}}


def setup(conn):
    conn.execute("insert into person (name, gnd) values ('A', '1'), ('B', '2')")
    conn.execute("insert into person (name, discogs) values ('C', '30')")
    conn.execute("insert into person (name, isni) values ('D', %s)", (["0000000120960218"],))


def snapshot(conn):
    return conn.execute(f"select {COLUMNS} from person order by name").fetchall()


def reset(conn):
    conn.execute("truncate person, person_redirect, person_conflict restart identity cascade")
    conn.commit()


def store_from(answer, folder, keys):
    """The store as the fetch step leaves it: per asked ID the items carrying it."""
    store = AuthorityStore(folder)
    items = parse_items(answer)
    for id_type, ids in keys.items():
        for ident in ids:
            store.put(f"wikidata-by-{id_type}", ident, [i for i in items if ident in i[id_type]], DAY)
    store.save()
    return store


def test_wikidata_result_equals_todays_rows_for_one_batch(catalogue_db, tmp_path):
    setup(catalogue_db)
    rows, _ = parse_bindings(ANSWER)                  # today: the whole answer as one batch
    apply_authority_rows(catalogue_db, rows)
    today = snapshot(catalogue_db)
    reset(catalogue_db)
    setup(catalogue_db)
    result = apply_from_store(catalogue_db, store_from(ANSWER, tmp_path, {"gnd": ["1", "2"], "discogs": ["30"],
                                                                         "isni": ["0000000120960218"]}))
    assert snapshot(catalogue_db) == today
    assert ("discogs", "44") in result["ambiguous"]


def test_ids_missing_from_store_are_reported(catalogue_db, tmp_path):
    setup(catalogue_db)
    result = apply_from_store(catalogue_db, store_from(ANSWER, tmp_path, {"gnd": ["1"]}))
    assert result["missing"] == {"gnd": 1, "bnf": 0, "isni": 1, "discogs": 1, "sbn": 0}


def test_wikidata_reads_spaced_isni(catalogue_db, tmp_path):
    catalogue_db.execute("insert into person (name, isni) values ('D', %s)", (["0000 0001 2096 0218"],))
    store = store_from(ANSWER, tmp_path, {"isni": ["0000000120960218"]})
    result = apply_from_store(catalogue_db, store)
    # The spaced form finds the normalised store entry. (person.isni is normalised on import,
    # persons.py; apply_authority_rows matches only normalised values, as before.)
    assert result["missing"]["isni"] == 0 and result["rows"] == 1
