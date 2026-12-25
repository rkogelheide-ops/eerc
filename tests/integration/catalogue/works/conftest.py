"""Shared fixtures for the work-level integration tests."""

import pytest

from tests.works_helpers import write_snapshot


@pytest.fixture
def gnd_loaded(catalogue_db, tmp_path):
    from catalogue.works import anchors, snapshot
    anchors.load(catalogue_db, snapshot.read_gnd(write_snapshot(tmp_path / "gnd")))
    return catalogue_db
