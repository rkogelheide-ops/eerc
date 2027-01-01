# Every build module and every documented command-line module imports: a name moved or deleted
# elsewhere (#236) must not break a module that no other test imports.

import importlib

import pytest

from rebuild.cli import MODULES

CLI_MODULES = ("catalogue.cce.__main__", "catalogue.works.__main__", "catalogue.merge_recordings_report",
               "catalogue.web.perfcheck", "catalogue.check_credit_sample", "catalogue.harvest.discogs_extract",
               "catalogue.harvest.extract_fixtures", "catalogue.jobs", "rebuild.build", "rebuild.job",
               "catalogue.works.index", "catalogue.works.sides", "catalogue.work_composer_links",
               "catalogue.dominant_name_links", "catalogue.title_person_links", "catalogue.disc_side_links",
               "catalogue.works.recording_rule", "catalogue.works.recording_works", "catalogue.side_pairs", "pilot.__main__")


@pytest.mark.parametrize("name", MODULES + CLI_MODULES)
def test_module_imports(name):
    importlib.import_module(name)
