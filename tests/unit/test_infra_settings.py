"""Static checks on the Terraform settings shared by the website and the job (#111).

The prerender job renders pages through the website's app; its render version only matches the
website's when both get the same HTML-shaping settings (catalogue/web/page_cache.py,
HTML_SETTINGS). One Terraform local feeds both containers, so they cannot drift.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TF = ROOT / "infra/environment"


def _resource(text: str, resource: str) -> str:
    return text.split(f'resource "{resource}"', 1)[1].split('\nresource "', 1)[0]


def test_job_gets_the_html_settings_of_the_website():
    web = _resource((TF / "web.tf").read_text(), 'azurerm_container_app" "web')
    job = _resource((TF / "jobs.tf").read_text(), 'azurerm_container_app_job" "pipeline')
    for block in (web, job):
        assert "for_each = local.html_settings" in block
        assert re.search(r'name\s*=\s*"APP_ENV"', block)


def test_website_sets_html_settings_only_through_the_local():
    web = _resource((TF / "web.tf").read_text(), 'azurerm_container_app" "web')
    for name in ("PLATFORM_NAME", "CATALOGUE_LANGUAGES", "IMPRINT_NAME"):
        assert not re.search(rf'name\s*=\s*"{name}"', web)


def test_html_settings_local_covers_platform_languages_and_imprint():
    text = (TF / "web.tf").read_text()
    local = text.split("html_settings = merge(", 1)[1].split("\n  )", 1)[0]
    for name in ("PLATFORM_NAME", "CATALOGUE_LANGUAGES", "local.imprint"):
        assert name in local
