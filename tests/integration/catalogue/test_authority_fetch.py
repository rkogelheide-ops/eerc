"""fetch_authorities: asks lobid and Wikidata (faked here) only for what the store lacks."""

import json
import re
import urllib.error
from datetime import date

import pytest
from psycopg.pq import TransactionStatus

from catalogue.authorities.fetch import fetch_authorities
from catalogue.authorities.store import AuthorityStore
from tests.integration.catalogue.test_person_names_refresh import add_dnb_record, person_field

TODAY = date(2026, 12, 3)
PROPS = {"P227": "gnd", "P268": "bnf", "P213": "isni", "P1953": "discogs", "P396": "sbn"}


def add(conn, name="P", **ids):
    cols = ["name", *ids]
    conn.execute(f"insert into person ({', '.join(cols)}) values ({', '.join(['%s'] * len(cols))})",
                 [name, *ids.values()])


class Services:
    """Stands in for the Wikidata query service and lobid.

    items: qid -> {"gnd": [...], "discogs": [...], "isni": [...], ...}; labels: qid -> label;
    names: gnd -> preferred name (known to the search); records: gnd -> name (only one by one).
    """

    def __init__(self, items=None, labels=None, names=None, records=None, fail_lobid=(), fail_on_query=None,
                 conn=None, lobid=None, genders=None):
        # lobid: gnd -> full lobid record (search and record); genders: qid -> P21 QIDs of a human
        self.lobid, self.genders = lobid or {}, genders or {}
        self.items, self.labels = items or {}, labels or {}
        self.names, self.records, self.fail_lobid = names or {}, records or {}, set(fail_lobid)
        self.fail_on_query, self.conn = fail_on_query, conn
        self.asked: dict[str, list[str]] = {}
        self.queries = 0

    def _idle(self):
        if self.conn is not None:
            assert self.conn.info.transaction_status == TransactionStatus.IDLE

    def sparql(self, query):
        self._idle()
        self.queries += 1
        if self.fail_on_query == self.queries:
            raise ConnectionError("connection reset")
        if "VALUES ?key" in query:
            id_type = PROPS[re.search(r"\?item wdt:(P\d+) \?key", query).group(1)]
            keys = [json.loads(f'"{k}"') for k in re.findall(r'"((?:[^"\\]|\\.)*)"', query.split("}")[0])]
            keys = [k.replace(" ", "") if id_type == "isni" else k for k in keys]
            self.asked.setdefault(id_type, []).extend(dict.fromkeys(keys))
            bindings = []
            for qid, props in self.items.items():
                if {v.replace(" ", "") for v in props.get(id_type, ())} & set(keys):
                    for name, values in props.items():
                        for v in values:
                            bindings.append({"item": {"value": f"http://www.wikidata.org/entity/{qid}"},
                                             name: {"value": v}})
            return {"results": {"bindings": bindings}}
        qids = re.findall(r"wd:(Q\d+)", query.split("}")[0])   # the VALUES, not wd:Q5 (human)
        if "wdt:P21" in query:
            self.asked.setdefault("genders", []).extend(qids)
            return {"results": {"bindings": [
                {"item": {"value": f"http://www.wikidata.org/entity/{q}"},
                 "gender": {"value": f"http://www.wikidata.org/entity/{g}"}}
                for q in qids for g in self.genders.get(q, ())]}}
        self.asked.setdefault("labels", []).extend(qids)
        return {"results": {"bindings": [{"item": {"value": f"http://www.wikidata.org/entity/{q}"},
                                          "de": {"value": self.labels[q]}} for q in qids if q in self.labels]}}

    def search(self, ids):
        self._idle()
        self.asked.setdefault("search", []).extend(ids)
        return {"member": [{"gndIdentifier": i, "preferredName": self.names[i]} for i in ids if i in self.names]
                + [{"gndIdentifier": i, **self.lobid[i]} for i in ids if i in self.lobid and i not in self.names]}

    def record(self, gnd):
        self.asked.setdefault("record", []).append(gnd)
        if gnd in self.fail_lobid:
            raise urllib.error.HTTPError("u", 500, "Internal Server Error", {}, None)
        if isinstance(self.records.get(gnd), dict):
            return self.records[gnd]
        return {"preferredName": self.records[gnd]} if gnd in self.records else None

    def fetch(self, conn, store, **kw):
        kw.setdefault("today", TODAY)
        return fetch_authorities(conn, store, sparql=self.sparql, search=self.search, record=self.record,
                                 pause=0, **kw)


def test_asks_only_missing_and_old_ids(catalogue_db, tmp_path):
    for gnd in ("1", "2", "3"):
        add(catalogue_db, gnd=gnd)
    store = AuthorityStore(tmp_path)
    store.put("wikidata-by-gnd", "1", [], date(2026, 12, 1))     # fresh: not asked
    store.put("wikidata-by-gnd", "2", [], date(2026, 1, 1))      # older than 180 days: asked again
    services = Services()
    services.fetch(catalogue_db, store, steps=["gnd"])
    assert services.asked["gnd"] == ["3", "2"]
    assert store.get("wikidata-by-gnd", "2") == ([], True)
    assert store.entries("wikidata-by-gnd")["2"]["at"] == "2026-12-03"


def test_stores_empty_list_for_ids_without_item(catalogue_db, tmp_path):
    add(catalogue_db, discogs="10")
    add(catalogue_db, discogs="11")
    store = AuthorityStore(tmp_path)
    stats = Services(items={"Q5": {"discogs": ["10"], "gnd": ["50"]}}).fetch(catalogue_db, store, steps=["discogs"])
    value, _ = store.get("wikidata-by-discogs", "10")
    assert [i["wikidata"] for i in value] == ["Q5"] and value[0]["gnd"] == ["50"]
    assert store.get("wikidata-by-discogs", "11") == ([], True)
    assert stats["discogs"] == {"asked": 2, "stored": 2, "failed": 0}
    assert json.loads((tmp_path / "wikidata-by-discogs.json").read_text(encoding="utf-8"))["11"]["v"] == []


def test_isni_keys_are_normalised(catalogue_db, tmp_path):
    catalogue_db.execute("insert into person (name, isni) values ('P', %s)", (["0000000123456789"],))
    store = AuthorityStore(tmp_path)
    Services(items={"Q7": {"isni": ["0000 0001 2345 6789"]}}).fetch(catalogue_db, store, steps=["isni"])
    value, present = store.get("wikidata-by-isni", "0000000123456789")
    assert present and value[0]["wikidata"] == "Q7" and value[0]["isni"] == ["0000000123456789"]


def test_names_include_gnd_ids_from_wikidata_answers_but_not_dnb_names(catalogue_db, tmp_path):
    add(catalogue_db, gnd="1")
    add(catalogue_db, gnd="2")
    add_dnb_record(catalogue_db, "d1", ("100", person_field("2", "Zwei, Name")))
    store = AuthorityStore(tmp_path)
    store.put("wikidata-by-discogs", "9", [{"wikidata": "Q9", "gnd": ["3"]}], TODAY)
    services = Services(names={"1": "Eins", "3": "Drei"})
    services.fetch(catalogue_db, store, steps=["names"])
    assert sorted(services.asked["search"]) == ["1", "3"]
    assert store.get("gnd-names", "1") == ("Eins", True) and store.get("gnd-names", "3") == ("Drei", True)
    assert store.get("gnd-names", "2") == (None, False)


def test_failed_lobid_id_is_not_stored(catalogue_db, tmp_path):
    add(catalogue_db, gnd="500")
    store = AuthorityStore(tmp_path)
    stats = Services(fail_lobid={"500"}).fetch(catalogue_db, store, steps=["names"])
    assert store.get("gnd-names", "500") == (None, False)
    assert stats["names"]["failed"] == 1


def test_not_found_is_stored_as_null(catalogue_db, tmp_path):
    add(catalogue_db, gnd="404")
    add(catalogue_db, gnd="301")
    store = AuthorityStore(tmp_path)
    services = Services(records={"301": "Umgeleitet, Name"})
    services.fetch(catalogue_db, store, steps=["names"])
    assert services.asked["record"] == ["301", "404"]
    assert store.get("gnd-names", "404") == (None, True)
    assert store.get("gnd-names", "301") == ("Umgeleitet, Name", True)


def test_labels_only_for_qids_without_gnd_name(catalogue_db, tmp_path):
    add(catalogue_db, gnd="1", wikidata="Q1")      # GND name in the store: no label needed
    add(catalogue_db, gnd="2", wikidata="Q2")      # GND unknown (null): label
    add(catalogue_db, wikidata="Q3")               # no GND: label
    store = AuthorityStore(tmp_path)
    store.put("gnd-names", "1", "Eins", TODAY)
    store.put("gnd-names", "2", None, TODAY)
    store.put("wikidata-by-discogs", "8", [{"wikidata": "Q8", "gnd": []}], TODAY)   # from an answer: label
    services = Services(labels={"Q2": "Zwei", "Q8": "Acht"})
    services.fetch(catalogue_db, store, steps=["labels"])
    assert sorted(services.asked["labels"]) == ["Q2", "Q3", "Q8"]
    assert store.get("wikidata-labels", "Q2") == ("Zwei", True)
    assert store.get("wikidata-labels", "Q3") == (None, True)


def test_limit_caps_each_step(catalogue_db, tmp_path):
    for i in range(5):
        add(catalogue_db, gnd=str(i), discogs=str(i))
    store = AuthorityStore(tmp_path)
    stats = Services().fetch(catalogue_db, store, steps=["gnd", "discogs"], limit=2)
    assert stats["gnd"]["asked"] == 2 and stats["discogs"]["asked"] == 2
    assert len(store.entries("wikidata-by-gnd")) == 2


def test_checkpoint_called_by_clock_and_at_end(catalogue_db, tmp_path):
    catalogue_db.execute("insert into person (name, discogs) select 'P', g::text from generate_series(1, 450) g")
    calls = []
    Services().fetch(catalogue_db, AuthorityStore(tmp_path), steps=["discogs"], checkpoint=lambda: calls.append(1),
                     clock=lambda: 0.0)
    assert len(calls) == 1                                    # the clock never moved: only at the end
    ticks = iter(range(0, 100000, 700))
    calls.clear()
    Services().fetch(catalogue_db, AuthorityStore(tmp_path / "b"), steps=["discogs"],
                     checkpoint=lambda: calls.append(1), clock=lambda: float(next(ticks)))
    assert len(calls) >= 3                                    # after the batches, and at the end


def test_restart_continues_after_checkpoint(catalogue_db, tmp_path):
    catalogue_db.execute("insert into person (name, discogs) select 'P', g::text from generate_series(1, 450) g")
    with pytest.raises(ConnectionError):
        Services(fail_on_query=3).fetch(catalogue_db, AuthorityStore(tmp_path), steps=["discogs"])
    assert len(AuthorityStore(tmp_path).entries("wikidata-by-discogs")) == 400   # saved after every batch
    services = Services()
    services.fetch(catalogue_db, AuthorityStore(tmp_path), steps=["discogs"])
    assert len(services.asked["discogs"]) == 50


def test_no_transaction_open_while_asking(catalogue_db, tmp_path):
    add(catalogue_db, gnd="1", discogs="1", wikidata="Q1")
    catalogue_db.commit()
    Services(conn=catalogue_db).fetch(catalogue_db, AuthorityStore(tmp_path))


def test_database_unchanged(catalogue_db, tmp_path):
    add(catalogue_db, "Old", gnd="1", discogs="1")
    before = catalogue_db.execute("select * from person order by id").fetchall()
    Services(items={"Q1": {"gnd": ["1"], "discogs": ["1"]}}, names={"1": "New"}, labels={"Q1": "L"}).fetch(
        catalogue_db, AuthorityStore(tmp_path))
    assert catalogue_db.execute("select * from person order by id").fetchall() == before


def test_label_asked_when_the_persons_own_gnd_has_no_name(catalogue_db, tmp_path):
    # Review finding: the item Q1 also carries G2, which has a name; person-names still needs
    # Q1's label, because it looks only at the person's own GND (G1, unknown to lobid).
    add(catalogue_db, gnd="G1", wikidata="Q1")
    store = AuthorityStore(tmp_path)
    store.put("gnd-names", "G1", None, TODAY)
    store.put("gnd-names", "G2", "Zwei", TODAY)
    store.put("wikidata-by-gnd", "G1", [{"wikidata": "Q1", "gnd": ["G1", "G2"]}], TODAY)
    services = Services(labels={"Q1": "Eins"})
    services.fetch(catalogue_db, store, steps=["labels"])
    assert services.asked["labels"] == ["Q1"]


def test_failed_lobid_id_is_retried_only_after_retry_days(catalogue_db, tmp_path):
    # Seen on staging 2026-12-03: 49 GND IDs that lobid always answers with errors cost
    # about 18 minutes of retries in every names fetch.
    from datetime import timedelta
    add(catalogue_db, gnd="500")
    store = AuthorityStore(tmp_path)
    services = Services(fail_lobid={"500"})
    services.fetch(catalogue_db, store, steps=["names"])
    assert store.get("gnd-failures", "500")[1] and store.get("gnd-names", "500") == (None, False)
    services.fetch(catalogue_db, store, steps=["names"], today=TODAY + timedelta(days=6))
    assert services.asked["record"] == ["500"]                      # not asked again within 7 days
    services.records["500"] = "Fünfhundert, Name"
    services.fail_lobid.clear()
    services.fetch(catalogue_db, store, steps=["names"], today=TODAY + timedelta(days=7))
    assert services.asked["record"] == ["500", "500"]
    assert store.get("gnd-names", "500") == ("Fünfhundert, Name", True)
    assert store.get("gnd-failures", "500") == (None, False)        # the mark is gone after a success


def test_sbn_ids_are_asked(catalogue_db, tmp_path):
    add(catalogue_db, sbn="DDSV025927")
    store = AuthorityStore(tmp_path)
    services = Services(items={"Q5": {"sbn": ["DDSV025927"], "gnd": ["7"]}})
    services.fetch(catalogue_db, store, steps=["sbn"])
    assert services.asked["sbn"] == ["DDSV025927"]
    [item] = store.get("wikidata-by-sbn", "DDSV025927")[0]
    assert item["gnd"] == ["7"]


PERSON = {"preferredName": "Moritz, Edvard", "type": ["Person", "DifferentiatedPerson"],
          "gender": [{"id": "https://d-nb.info/standards/vocab/gnd/gender#male"}],
          "dateOfBirth": ["1860"], "variantName": ["Moritz, Eduard"]}


def test_profiles_for_all_gnd_ids_also_those_with_dnb_names(catalogue_db, tmp_path):
    add(catalogue_db, gnd="1")
    add(catalogue_db, gnd="2")
    add_dnb_record(catalogue_db, "d1", ("100", person_field("2", "Zwei, Name")))
    store = AuthorityStore(tmp_path)
    store.put("wikidata-by-discogs", "9", [{"wikidata": "Q9", "gnd": ["3"]}], TODAY)
    services = Services(lobid={"1": PERSON, "2": {"type": ["CorporateBody"]}}, records={"3": PERSON})
    stats = services.fetch(catalogue_db, store, steps=["profiles"])
    assert sorted(services.asked["search"]) == ["1", "2", "3"] and services.asked["record"] == ["3"]
    profile, _ = store.get("gnd-profiles", "1")
    assert profile["gender"] == "male" and profile["birth"] == "1860" and profile["variants"] == ["Moritz, Eduard"]
    assert store.get("gnd-profiles", "2")[0]["types"] == ["CorporateBody"]
    assert store.get("gnd-profiles", "3")[0]["name"] == "Moritz, Edvard"
    assert stats["profiles"] == {"asked": 3, "stored": 3, "failed": 0}
    assert store.get("gnd-names", "1") == (None, False)        # names are their own step


def test_profile_unknown_to_lobid_is_null_and_failures_wait(catalogue_db, tmp_path):
    add(catalogue_db, gnd="404")
    add(catalogue_db, gnd="500")
    store = AuthorityStore(tmp_path)
    stats = Services(fail_lobid={"500"}).fetch(catalogue_db, store, steps=["profiles"])
    assert store.get("gnd-profiles", "404") == (None, True)
    assert store.get("gnd-profiles", "500") == (None, False) and store.get("gnd-failures", "500")[1]
    assert stats["profiles"]["failed"] == 1


def test_genders_for_person_qids_and_stored_items(catalogue_db, tmp_path):
    add(catalogue_db, wikidata="Q1")
    add(catalogue_db, wikidata="Q2")
    store = AuthorityStore(tmp_path)
    store.put("wikidata-by-gnd", "7", [{"wikidata": "Q3", "gnd": ["7"]}], TODAY)
    store.put("wikidata-genders", "Q2", ["female"], TODAY)          # fresh: not asked
    services = Services(genders={"Q1": ["Q6581097"], "Q3": ["Q6581072"]})
    stats = services.fetch(catalogue_db, store, steps=["genders"])
    assert sorted(services.asked["genders"]) == ["Q1", "Q3"]
    assert store.get("wikidata-genders", "Q1") == (["male"], True)
    assert store.get("wikidata-genders", "Q3") == (["female"], True)
    assert stats["genders"] == {"asked": 2, "stored": 2, "failed": 0}


def test_item_without_gender_is_stored_as_empty_list(catalogue_db, tmp_path):
    add(catalogue_db, wikidata="Q4")
    store = AuthorityStore(tmp_path)
    Services().fetch(catalogue_db, store, steps=["genders"])
    assert store.get("wikidata-genders", "Q4") == ([], True)
