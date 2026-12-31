# An export folder is opened only when it is complete and of a known format. No database.

import json

import pytest

from rebuild.lab.files import Export, LabFilesError, open_export, require


def test_folder_without_manifest_is_refused(tmp_path):
    with pytest.raises(LabFilesError, match="manifest"):
        open_export(tmp_path)


def test_part_folder_is_refused_even_with_a_manifest(tmp_path):
    part = tmp_path / "build-1.part"
    part.mkdir()
    (part / "manifest.json").write_text(json.dumps({"format": 1, "tables": {}}))
    with pytest.raises(LabFilesError, match="not finished"):
        open_export(part)


def test_unknown_format_is_refused(tmp_path):
    (tmp_path / "manifest.json").write_text(json.dumps({"format": 2, "tables": {}}))
    with pytest.raises(LabFilesError, match="format"):
        open_export(tmp_path)


def test_missing_table_file_is_refused(tmp_path):
    (tmp_path / "manifest.json").write_text(json.dumps({"format": 1, "tables": {"credit": {"rows": 1}}}))
    with pytest.raises(LabFilesError, match="credit"):
        open_export(tmp_path)


def test_require_names_what_is_missing(tmp_path):
    export = Export(tmp_path, {"tables": {"record": {"rows": 1, "columns": ["record_id"]}}}, None)
    require(export, {"record": {"record_id"}})
    with pytest.raises(LabFilesError, match=r"issue\.record_id, record\.disc_id.*lab-export"):
        require(export, {"record": {"record_id", "disc_id"}, "issue": {"record_id"}})
