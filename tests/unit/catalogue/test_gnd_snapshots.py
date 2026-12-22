# GND snapshots (#136): the persons snapshot streamed from lobid, reduced, with its marker.

import gzip
import json

import pytest

from catalogue import gnd_snapshots
from catalogue.gnd_snapshots import PERSONS, reduce_person
from tests.unit.catalogue.works.test_work_snapshot import FakeResponse, lobid

MORITZ = {"gndIdentifier": "1024128849", "preferredName": "Moritz, Edvard", "type": ["AuthorityResource", "Person", "DifferentiatedPerson"],
          "variantName": ["Moritz, Edward"], "dateOfBirth": ["1891-02-23"], "dateOfDeath": ["1974-09-30"],
          "professionOrOccupation": [{"id": "https://d-nb.info/gnd/4032009-1", "label": "Komponist"},
                                     {"id": "https://d-nb.info/gnd/4156379-1", "label": "Geiger"},
                                     {"id": "https://d-nb.info/gnd/4012966-4", "label": "Dirigent"}],
          "gender": [{"id": "https://d-nb.info/standards/vocab/gnd/gender#male"}], "biographicalOrHistoricalInformation": ["x"]}
LUTHER = {"gndIdentifier": "1026719860", "preferredName": "Luther, Frank", "type": ["Person"], "dateOfBirth": ["[19XX]"]}
LINES = [(json.dumps(r) + "\n").encode() for r in (MORITZ, LUTHER)]


def test_reduce_person():
    assert reduce_person(MORITZ) == {
        "gnd": "1024128849", "name": "Moritz, Edvard", "variants": ["Moritz, Edward"],
        "birth": "1891-02-23", "death": "1974-09-30", "types": ["DifferentiatedPerson", "Person"],
        "occupations": ["Komponist", "Geiger", "Dirigent"]}
    assert reduce_person(LUTHER)["birth"] is None


def test_persons_snapshot_keeps_reduced_records(tmp_path):
    n = gnd_snapshots.fetch(PERSONS, tmp_path, opener=lobid(lambda: FakeResponse(LINES), 2), sleep=lambda s: None)
    assert n == 2
    with gzip.open(tmp_path / PERSONS.file, "rt", encoding="utf-8") as f:
        assert [json.loads(line) for line in f] == [reduce_person(MORITZ), reduce_person(LUTHER)]
    assert json.loads((tmp_path / PERSONS.marker).read_text())["records"] == 2
    assert list(gnd_snapshots.read(PERSONS, tmp_path / PERSONS.file)) == [reduce_person(MORITZ), reduce_person(LUTHER)]


def test_persons_snapshot_cut_stream_leaves_nothing(tmp_path):
    with pytest.raises(gnd_snapshots.StreamBroken):
        gnd_snapshots.fetch(PERSONS, tmp_path, opener=lobid(lambda: FakeResponse(LINES[:1]), 3), sleep=lambda s: None)
    assert not (tmp_path / PERSONS.file).exists() and not (tmp_path / PERSONS.marker).exists()
    with pytest.raises(gnd_snapshots.SnapshotMissing):
        gnd_snapshots.require_complete(PERSONS, tmp_path / PERSONS.file)


def test_persons_query_asks_the_music_pool():
    assert "type%3APerson" in PERSONS.url and "format=jsonl" in PERSONS.url and "size=0" in PERSONS.count_url
    assert "14.4p" in gnd_snapshots.POOL and '"Kapellmeister"' in gnd_snapshots.POOL
