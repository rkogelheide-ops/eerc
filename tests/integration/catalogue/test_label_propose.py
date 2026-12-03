# Proposals for the label registry from the spellings in the database (owner review input).

import copy

from catalogue import labels
from catalogue.importers import discogs, dnb, slub
from catalogue.importers.flow import run_import
from catalogue.importers.model import SourceRecord
from catalogue.labels import load_registry
from tests.catalogue_helpers import FIXTURES, pick

HEADER = "id,name,family,parent_id,dnb_label_code,discogs_ids,wikidata,aliases\n"


def _registry(tmp_path):
    path = tmp_path / "labels.csv"
    path.write_text(HEADER + "3,Odeon,lindstrom,,,,,\n50,Vogue,,,,,,vogue productions\n", encoding="utf-8")
    return load_registry(path)


def _import(conn):
    for importer in (discogs, dnb, slub):
        run_import(conn, importer, importer.read(FIXTURES), complete=True)
    # A second release of the same Discogs label (ID 33633), spelled differently.
    payload = copy.deepcopy(pick(discogs, "372679"))
    payload["id"] = "999001"
    payload["labels"] = [{"id": "33633", "name": "Disques Vogue (2)", "catno": "V. 3138"}]
    run_import(conn, discogs, [SourceRecord("999001", payload)], complete=False)


def test_spellings_with_one_discogs_id_are_one_proposal(catalogue_db, tmp_path):
    _import(catalogue_db)
    proposals = labels.propose(catalogue_db, _registry(tmp_path))
    vogue = [p for p in proposals if 33633 in p.discogs_ids]
    assert len(vogue) == 1
    p = vogue[0]
    assert set(p.raw_examples) == {"Vogue Productions", "Disques Vogue (2)"}
    assert p.reason == "discogs_id"
    assert p.suggested_label_id == 50          # "vogue productions" is an alias of label 50
    assert p.mentions_by_source == {"discogs": 4}


def test_dnb_code_and_existing_label(catalogue_db, tmp_path):
    _import(catalogue_db)
    proposals = labels.propose(catalogue_db, _registry(tmp_path))
    odeon = next(p for p in proposals if "Odeon (LC 0015)" in p.raw_examples)
    assert "LC 0015" in odeon.dnb_codes
    assert "Odeon" in odeon.raw_examples         # SLUB spelling, same cleaned name
    assert odeon.suggested_label_id == 3
    unknown = next(p for p in proposals if "Telefunken" in p.raw_examples)
    assert unknown.suggested_label_id is None and unknown.reason == "name"


def test_cli_writes_csv(catalogue_db, tmp_path, monkeypatch):
    _import(catalogue_db)
    out = tmp_path / "proposals.csv"
    monkeypatch.setattr(labels, "default_registry", lambda: _registry(tmp_path))
    labels.write_proposals(catalogue_db, out)
    text = out.read_text(encoding="utf-8")
    assert text.startswith("group,suggested_label_id,reason,cleaned,raw_examples")
    assert "Disques Vogue (2)" in text
