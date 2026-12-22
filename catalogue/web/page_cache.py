"""Page cache of the catalogue website (#111): pre-rendered heavy person and work pages.

The pipeline job "prerender" (catalogue/prerender.py) writes page_cache; the website only
reads it. A row is usable while its render version equals the app's: a hash over the code of
the catalogue package and the settings that shape the HTML. Website and job run the same image
with the same settings, so they compute the same value; a deploy or a settings change makes
old rows unusable at once.
"""

import functools
import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import psycopg

import catalogue

# app.config keys whose values end up in the HTML.
HTML_SETTINGS = ("APP_ENV", "PLATFORM_NAME", "IMPRINT_NAME", "IMPRINT_ADDRESS", "IMPRINT_EMAIL", "LANGUAGES")

PACKAGE_DIR = Path(catalogue.__file__).resolve().parent


def tree_digest(root: Path) -> bytes:
    """sha256 over every file below root: relative path and bytes, sorted by path,
    without __pycache__ directories and *.pyc files."""
    digest = hashlib.sha256()
    files = sorted(p for p in root.rglob("*")
                   if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc")
    for path in files:
        digest.update(path.relative_to(root).as_posix().encode() + b"\0")
        digest.update(path.read_bytes() + b"\0")
    return digest.digest()


@functools.cache
def package_digest() -> bytes:
    """tree_digest of the catalogue package, once per process: the code does not change while
    the process runs, and reading the files takes seconds on a bind mount (tests create an
    app per test)."""
    return tree_digest(PACKAGE_DIR)


def render_version(config: Mapping, root: Path | None = None) -> str:
    """First 16 hex chars of a sha256 over the files below root (default: the catalogue
    package) and the HTML_SETTINGS values of config."""
    digest = hashlib.sha256(package_digest() if root is None else tree_digest(root))
    for key in HTML_SETTINGS:
        digest.update(f"{key}={config.get(key)!r}\0".encode())
    return digest.hexdigest()[:16]


@dataclass(frozen=True)
class CachedPage:
    body: str
    data_version: datetime | None


# kind -> (entity table, redirect table); never taken from input.
TABLES = {"person": ("person", "person_redirect"), "work": ("work", "work_redirect")}
# A placeholder person has no page (#162): a page stored before it became one is not served.
PLACEHOLDER_FREE = {"person": " and e.kind <> 'placeholder'", "work": ""}


def _lookup(conn, kind: str, entity_id: int, path: str, render_version: str):
    entity, redirect = TABLES[kind]
    return conn.execute(
        f"select c.body, c.data_version from page_cache c"
        f" where c.path = %s and c.render_version = %s"
        f" and exists (select 1 from {entity} e where e.id = %s{PLACEHOLDER_FREE[kind]})"
        f" and not exists (select 1 from {redirect} r where r.old_id = %s)",
        (path, render_version, entity_id, entity_id)).fetchone()


def cached_page(conn, kind: str, entity_id: int, path: str, render_version: str) -> CachedPage | None:
    """The stored page for path, if it was rendered with render_version and the person or work
    still exists and is not redirected (merged away); otherwise None, and the page renders live.
    A failing lookup (e.g. the table is missing before migration 020) also gives None."""
    try:
        row = _lookup(conn, kind, entity_id, path, render_version)
    except psycopg.Error:
        conn.rollback()
        return None
    return None if row is None else CachedPage(row["body"], row["data_version"])


# Browsers (and Cloudflare in front of prod) may keep a page for ten minutes.
PAGE_CACHE_CONTROL = "public, max-age=600"


def current_data_version(conn) -> datetime | None:
    """The data version: when the pipeline last stored the public figures (refresh_figures)."""
    return conn.execute("select max(computed_at) version from public_figures").fetchone()["version"]


def page_etag(data_version: datetime | None, render_version: str, path: str) -> str:
    """ETag of a person or work page: the same data, code and URL give the same page."""
    stamp = data_version.isoformat() if data_version is not None else ""
    return hashlib.sha256(f"{stamp}\n{render_version}\n{path}".encode()).hexdigest()[:20]
