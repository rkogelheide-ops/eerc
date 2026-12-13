# Render version of the page cache: a hash over the code and the HTML-shaping settings.

import re

from catalogue.web import create_app
from catalogue.web.page_cache import render_version

CONFIG = {"APP_ENV": "development", "PLATFORM_NAME": "EERC", "IMPRINT_NAME": None,
          "IMPRINT_ADDRESS": None, "IMPRINT_EMAIL": None, "LANGUAGES": ("en", "de")}


def _tree(tmp_path):
    (tmp_path / "web" / "templates").mkdir(parents=True)
    (tmp_path / "web" / "views.py").write_text("x = 1\n")
    (tmp_path / "web" / "templates" / "person.html").write_text("<p>{{ name }}</p>\n")
    return tmp_path


def test_same_files_and_settings_same_version(tmp_path):
    root = _tree(tmp_path)
    assert render_version(CONFIG, root) == render_version(dict(CONFIG), root)


def test_changed_file_changes_version(tmp_path):
    root = _tree(tmp_path)
    before = render_version(CONFIG, root)
    (root / "web" / "templates" / "person.html").write_text("<p>{{ name }}!</p>\n")
    assert render_version(CONFIG, root) != before


def test_changed_setting_changes_version(tmp_path):
    root = _tree(tmp_path)
    assert render_version(CONFIG, root) != render_version({**CONFIG, "PLATFORM_NAME": "Other"}, root)


def test_pycache_is_ignored(tmp_path):
    root = _tree(tmp_path)
    before = render_version(CONFIG, root)
    (root / "web" / "__pycache__").mkdir()
    (root / "web" / "__pycache__" / "x.pyc").write_bytes(b"\x00\x01")
    (root / "web" / "stray.pyc").write_bytes(b"\x02")
    assert render_version(CONFIG, root) == before


def test_app_has_render_version():
    app = create_app({"DATABASE_URL": "postgresql://x/none_test"})
    assert re.fullmatch(r"[0-9a-f]{16}", app.config["RENDER_VERSION"])
    assert app.config["PAGE_CACHE_READ"] is True


def test_package_files_are_hashed_once_per_process(monkeypatch):
    from catalogue.web import page_cache

    calls = []
    monkeypatch.setattr(page_cache, "tree_digest", lambda root: calls.append(root) or b"x")
    page_cache.package_digest.cache_clear()
    create_app({"DATABASE_URL": "postgresql://x/none_test"})
    create_app({"DATABASE_URL": "postgresql://x/none_test", "PLATFORM_NAME": "Other"})
    page_cache.package_digest.cache_clear()
    assert calls == [page_cache.PACKAGE_DIR]
