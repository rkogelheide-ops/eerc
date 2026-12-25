# SLUB importer (items of the SLUB "Archiv der Stimmen" via the DDB API).

import json

from catalogue.importers import slub
from catalogue.importers.model import PersonCredit
from tests.catalogue_helpers import pick


def fixture(external_id):
    return pick(slub, external_id)


def test_zonophone_item():
    [m] = slub.derive(fixture("222OD35DLQ2OWKMV3XY3V7IATFPCHAVU"))
    assert (m.matrix_raw, m.label, m.catalog_no) == ("12088 h", "Zonophone Record", "X-22685")
    assert m.title.startswith("Spottlied des Hans")
    assert (m.date_text, m.year_from, m.year_to) == ("Berlin, Februar 1907", 1907, 1907)
    assert m.catalog_url == "https://www.deutsche-digitale-bibliothek.de/item/222OD35DLQ2OWKMV3XY3V7IATFPCHAVU"
    [c] = m.copies
    assert (c.institution, c.rism_siglum, c.shelfmark, c.digitised) == ("SLUB Dresden", "D-Dl", "Fon-SNP-B 6250", True)
    assert c.listen_url == m.catalog_url
    assert m.persons[0] == PersonCredit("Kienzl, Wilhelm", "Komponist", ["gnd:118777149"])
    assert PersonCredit("Königliches Opernhaus <Berlin> / Chor", "Ensemble", []) in m.persons


def test_role_with_voice():
    m = slub.derive(fixture("225WO6TWPGVT27NXTCIKIHGLJIOSABW4"))[0]
    assert PersonCredit("Jörn, Karl", "Interpret, Tenor", ["gnd:117150185"]) in m.persons


def test_two_matrix_values_give_two_mentions():
    mentions = slub.derive(fixture("22IMK6C4VU6N5G6VURECGONQPXN6IJC6"))
    assert [m.matrix_raw for m in mentions] == ["25508", "25509"]
    assert mentions[0].copies == mentions[1].copies


def test_item_without_matrix_gives_one_empty_mention():
    [m] = slub.derive({"id": "X", "label": ["Titel"], "view": ["Fon-SNP-A 1"], "persons": [], "file": None})
    assert m.matrix_raw == ""
    assert m.copies[0].shelfmark == "Fon-SNP-A 1"


def test_read_joins_index_and_persons(tmp_path):
    (tmp_path / "slub_index.json").write_text(json.dumps([
        {"id": "A", "label": ["a"], "view": []}, {"id": "B", "label": ["b"], "view": []}]), encoding="utf-8")
    (tmp_path / "slub_persons.jsonl").write_text(
        json.dumps({"id": "A", "persons": [{"name": "X, Y (Komponist)", "gnd": "1"}], "file": "a.mp3"}) + "\n",
        encoding="utf-8")
    records = {r.external_id: r.payload for r in slub.read(tmp_path)}
    assert records["A"]["persons"] == [{"name": "X, Y (Komponist)", "gnd": "1"}]
    assert records["A"]["file"] == "a.mp3"
    assert records["B"]["persons"] == []
    assert set(records["B"]) == {"id", "label", "view", "persons", "file"}


def test_record_title_is_the_mention_title():
    payload = fixture("222OD35DLQ2OWKMV3XY3V7IATFPCHAVU")
    assert slub.record_title(payload) == slub.derive(payload)[0].title
    assert slub.record_title({**payload, "label": []}) is None


def test_issues_pair_label_and_number_by_position():
    from catalogue.importers.model import IssueData
    assert slub.issues(pick(slub, "222OD35DLQ2OWKMV3XY3V7IATFPCHAVU")) == [IssueData("Zonophone Record", "X-22685")]
    assert slub.issues(pick(slub, "EJW2JRJ6S4CGJJDYTW7DPKC6CEID6LD4")) == [IssueData("Odeon", None)]


def test_slub_side_from_file_suffix():
    m = slub.derive(fixture("6RDRH5FTHUB67GLRX2Y7CH2PQL3LF6RH"))[0]
    assert (m.side, m.side_raw, m.side_uncertain) == ("A", "_01", True)
    m = slub.derive(fixture("222OD35DLQ2OWKMV3XY3V7IATFPCHAVU"))[0]
    assert (m.side, m.side_raw, m.side_uncertain) == ("B", "_02", True)


def test_slub_without_side_suffix_has_no_side():
    # file name without the _NN.mp3 tail
    m = slub.derive(fixture("2AM2CRLTBCY7EGF6JIB3JK634BNKAXBQ"))[0]
    assert (m.side, m.side_raw, m.side_uncertain) == (None, None, False)


def test_slub_without_file_has_no_side():
    [m] = slub.derive({"id": "X", "label": ["T"], "view": ["Fon-SNP-A 1"], "persons": [], "file": None})
    assert m.side is None


def test_slub_unknown_suffix_has_no_side():
    [m] = slub.derive({"id": "X", "label": ["T"], "view": [], "persons": [], "file": "DE-14_1_fon_snp_a_000001_03.mp3"})
    assert m.side is None
