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
from pathlib import Path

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
