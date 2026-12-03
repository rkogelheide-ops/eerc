import json
import urllib.error

import pytest

from catalogue.person_names import gnd_names_from_fields, lobid_names, marc_person_name, wikidata_labels


# --- GND names from the DNB records (MARC person fields) ---------------------

def test_marc_person_name_mirrors_the_gnd_preferred_name():
    # Checked 2026-12-02 against lobid: all 29 GND IDs in the DNB person fields give $a unchanged.
    assert marc_person_name([["a", "Čajkovskij, Pëtr Ilʹič"]]) == "Čajkovskij, Pëtr Ilʹič"
    # Numeration ($b) follows with a space, titles ($c) with a comma: "Friedrich II., Preußen, König".
    assert marc_person_name([["a", "Friedrich"], ["b", "II."], ["c", "Preußen, König"]]) == "Friedrich II., Preußen, König"
    assert marc_person_name([["a", "Johannes"], ["b", "XXIII."], ["c", "Papst"], ["c", "Heiliger"]]) \
        == "Johannes XXIII., Papst, Heiliger"


def test_marc_person_name_drops_the_non_sorting_marks():
    # The DNB marks non-sorting parts with U+0098 ... U+009C; lobid gives "Zeska, Philipp von".
    assert marc_person_name([["a", "Zeska, Philipp \u0098von\u009c"]]) == "Zeska, Philipp von"


def test_marc_person_name_is_composed_like_lobid():
    # The DNB records hold decomposed letters (e + U+0301); lobid answers composed ones (NFC).
    assert marc_person_name([["a", "Mayol, Félix"]]) == "Mayol, Félix"


def test_marc_person_name_without_a_name():
    assert marc_person_name([]) is None
    assert marc_person_name([["a", "  "]]) is None


def test_gnd_names_from_fields_takes_the_most_frequent_spelling():
    rows = [("1", [["a", "Mozart, Wolfgang Amadeus"]], 5),
            ("1", [["a", "Mozart, W. A."]], 2),
            ("1", [["a", "Mozart, W. A."]], 1),
            ("2", [["a", "Beta"]], 1), ("2", [["a", "Alpha"]], 1),   # a tie: alphabetical, so stable
            ("3", [], 4)]
    assert gnd_names_from_fields(rows) == {"1": "Mozart, Wolfgang Amadeus", "2": "Alpha"}


# --- lobid: batch search, per-ID fallback, cache -----------------------------


class Lobid:
    def __init__(self, known, fail=()):
        self.known, self.fail = known, set(fail)
        self.searched, self.fetched = [], []

    def search(self, ids):
        self.searched.append(list(ids))
        return {"member": [{"gndIdentifier": i, "preferredName": self.known[i]} for i in ids if i in self.known]}

    def fetch(self, kind, ident):
        self.fetched.append(ident)
        if ident in self.fail:
            raise urllib.error.HTTPError("u", 500, "Internal Server Error", {}, None)
        return None


def test_lobid_names_batches_and_caches_each_id(tmp_path):
    lobid = Lobid({"1": "One", "2": "Two", "3": "Three"})
    names = lobid_names(["1", "2", "3"], tmp_path, search=lobid.search, fetch=lobid.fetch, batch_size=2, pause=0)
    assert names == {"1": "One", "2": "Two", "3": "Three"}
    assert lobid.searched == [["1", "2"], ["3"]] and lobid.fetched == []
    assert gnd_map(tmp_path) == {"1": "One", "2": "Two", "3": "Three"}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["gnd-names.json"]   # one file, no temporary left
    assert lobid_names(["1", "2", "3"], tmp_path, search=lobid.search, fetch=lobid.fetch, pause=0) == names
    assert len(lobid.searched) == 2   # all cached now


def test_lobid_names_asks_one_by_one_only_for_ids_the_search_misses(tmp_path):
    (tmp_path / "gnd-9.json").write_text('{"name": "Cached"}', encoding="utf-8")
    lobid = Lobid({"1": "One"}, fail={"500"})
    names = lobid_names(["1", "9", "404", "500"], tmp_path, search=lobid.search, fetch=lobid.fetch, pause=0)
    assert names == {"1": "One", "9": "Cached"}
    assert lobid.searched == [["1", "404", "500"]]
    assert lobid.fetched == ["404", "500"]
    assert gnd_map(tmp_path)["404"] is None
    assert "500" not in gnd_map(tmp_path)   # failed: asked again next run


def gnd_map(cache_dir):
    return json.loads((cache_dir / "gnd-names.json").read_text(encoding="utf-8"))


def test_per_id_cache_files_are_moved_into_the_map_once(tmp_path):
    (tmp_path / "gnd-1.json").write_text('{"name": "One"}', encoding="utf-8")
    (tmp_path / "gnd-2.json").write_text('{"name": null}', encoding="utf-8")
    (tmp_path / "gnd-3.json").write_text('{"na', encoding="utf-8")   # from a killed run: a miss
    lobid = Lobid({"3": "Three"})
    assert lobid_names(["1", "2", "3"], tmp_path, search=lobid.search, fetch=lobid.fetch, pause=0) ==         {"1": "One", "3": "Three"}
    assert lobid.searched == [["3"]]
    assert gnd_map(tmp_path) == {"1": "One", "2": None, "3": "Three"}
    assert (tmp_path / "gnd-1.json").exists()   # the old files are left alone ...
    (tmp_path / "gnd-1.json").write_text('{"name": "Changed"}', encoding="utf-8")
    assert lobid_names(["1"], tmp_path, search=lobid.search, fetch=lobid.fetch, pause=0) == {"1": "One"}
    assert lobid.searched == [["3"]]   # ... and no longer read once their ID is in the map


def test_broken_map_counts_as_empty(tmp_path):
    (tmp_path / "gnd-names.json").write_text('{"1": "On', encoding="utf-8")
    lobid = Lobid({"1": "One"})
    assert lobid_names(["1"], tmp_path, search=lobid.search, fetch=lobid.fetch, pause=0) == {"1": "One"}
    assert gnd_map(tmp_path) == {"1": "One"}


# --- Wikidata labels in SPARQL batches ---------------------------------------

def label_binding(qid, **labels):
    row = {"item": {"type": "uri", "value": f"http://www.wikidata.org/entity/{qid}"}}
    row.update({k: {"type": "literal", "xml:lang": k, "value": v} for k, v in labels.items()})
    return row


def test_wikidata_labels_batches_and_caches(tmp_path):
    queries = []

    def fetch(query):
        queries.append(query)
        qids = [part[3:] for part in query.split() if part.startswith("wd:Q")]
        return {"results": {"bindings": [label_binding(q, en=f"Name {q}") for q in qids]}}

    qids = [f"Q{i}" for i in range(1, 6)]
    first = wikidata_labels(qids, tmp_path, fetch=fetch, batch_size=2, pause=0)
    assert first == {q: f"Name {q}" for q in qids}
    assert len(queries) == 3
    assert wikidata_labels(qids, tmp_path, fetch=fetch, batch_size=2, pause=0) == first
    assert len(queries) == 3


def test_wikidata_labels_reuses_the_old_per_id_cache(tmp_path):
    (tmp_path / "wikidata-Q1.json").write_text('{"name": "Old Answer"}', encoding="utf-8")
    (tmp_path / "wikidata-Q2.json").write_text('{"name": null}', encoding="utf-8")
    queries = []

    def fetch(query):
        queries.append(query)
        return {"results": {"bindings": [label_binding("Q3", de="Drei")]}}

    assert wikidata_labels(["Q1", "Q2", "Q3"], tmp_path, fetch=fetch, pause=0) == {"Q1": "Old Answer", "Q3": "Drei"}
    assert len(queries) == 1 and "wd:Q1" not in queries[0] and "wd:Q2" not in queries[0]

