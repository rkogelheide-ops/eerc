"""Browser tests of the catalogue website: main journeys, mobile layout, keyboard, privacy."""

import re
from urllib.parse import urlparse

import pytest
from playwright.sync_api import expect


def test_search_person_recording_journey(page, catalogue_url):
    page.goto(f"{catalogue_url}/en/")
    page.fill("input[name=q]", "Tauber")
    page.keyboard.press("Enter")
    expect(page).to_have_url(f"{catalogue_url}/en/search?q=Tauber")

    page.locator(".person-hits a", has_text="Tauber").first.click()
    expect(page).to_have_url(re.compile(r"/en/person/\d+$"))
    rows = page.locator("table.row-list tbody tr")
    assert rows.count() >= 1

    page.locator("table.row-list a.main").first.click()
    expect(page).to_have_url(re.compile(r"/en/disc/\d+$"))

    page.locator("#h-sides ~ ol .track__title a").first.click()
    expect(page).to_have_url(re.compile(r"/en/recording/\d+$"))
    expect(page.locator(".kicker")).not_to_contain_text("Mx.")
    expect(page.locator("table.src-table")).to_be_visible()
    assert page.locator("table.src-table tbody tr").count() >= 1

    page.locator("#h-issued ~ ol .track__title a").first.click()
    expect(page).to_have_url(re.compile(r"/en/disc/\d+$"))
    expect(page.locator("#h-sides")).to_be_visible()


def test_search_disc_recording_journey(page, catalogue_url, catalogue_db):
    title = catalogue_db.execute(
        "select coalesce(r.title, m.title) title from source_record r join source s on s.id = r.source_id"
        " join mention m on m.source_record_id = r.id"
        " where s.code = 'dnb' and r.external_id = '380749696' order by m.id limit 1").fetchone()["title"]
    page.goto(f"{catalogue_url}/en/")
    page.fill("input[name=q]", title)
    page.keyboard.press("Enter")
    expect(page.locator("#h-discs")).to_be_visible()
    page.locator("table.row-list a.main").first.click()
    expect(page).to_have_url(re.compile(r"/en/disc/\d+$"))
    disc_path = urlparse(page.url).path

    page.locator("#h-sides ~ ol .track__title a").first.click()
    expect(page).to_have_url(re.compile(r"/en/recording/\d+$"))
    expect(page.locator(f'#h-issued ~ ol a[href="{disc_path}"]').first).to_be_visible()


def test_copy_button_copies_citation_and_announces(page, context, catalogue_url, catalogue_data):
    context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.goto(f"{catalogue_url}/en/recording/{catalogue_data['recording']}")
    button = page.locator("[data-copy-target]")
    expect(button).to_be_visible()
    button.click()
    expect(page.locator("#copy-status")).to_have_text("Copied")
    copied = page.evaluate("navigator.clipboard.readText()")
    assert copied == page.locator("#citation-text").inner_text().strip()
    assert copied


def _work_on_fixture_recording(conn, recording_id):
    """A work linked to every mention of the fixture recording, plus a translation-linked side."""
    from tests.catalogue_web_data import add_statement, add_work, link_work
    w = add_work(conn, "Testwerk Habanera", composer_text="Bizet, Georges")
    for row in conn.execute("select id from mention where recording_id = %s", (recording_id,)).fetchall():
        link_work(conn, row["id"], w)
    _, mid = add_statement(conn, external_id="work-translation", matrix_raw="Be 1", recording_key="lindstrom|BE|1|")
    link_work(conn, mid, w, title_kind="translation", method="title_only")
    return w


def test_search_work_recording_journey(page, catalogue_url, catalogue_data, catalogue_db):
    work_id = _work_on_fixture_recording(catalogue_db, catalogue_data["recording"])
    page.goto(f"{catalogue_url}/en/")
    page.fill("input[name=q]", "Testwerk")
    page.keyboard.press("Enter")
    page.locator("#h-works ~ ul a", has_text="Testwerk Habanera").click()
    expect(page).to_have_url(re.compile(rf"/en/work/{work_id}$"))
    expect(page.locator("table.row-list .row-group").first).to_be_visible()
    page.locator("table.row-list a.main").first.click()
    expect(page).to_have_url(re.compile(r"/en/disc/\d+$"))
    page.locator(f'#h-sides ~ ol .track__title a[href$="/recording/{catalogue_data['recording']}"]').first.click()
    expect(page.locator("main")).to_contain_text("Work:")
    expect(page.locator(f'main a[href="/en/work/{work_id}"]').first).to_be_visible()


@pytest.fixture
def mobile(page):
    page.set_viewport_size({"width": 375, "height": 740})
    return page


def test_mobile_layout_has_no_horizontal_scroll(mobile, catalogue_url, catalogue_data, catalogue_db):
    urls = [
        f"{catalogue_url}/en/search?q=Tauber",
        f"{catalogue_url}/en/person/{catalogue_data['tauber']}",
        f"{catalogue_url}/en/recording/{catalogue_data['recording']}",
        f"{catalogue_url}/en/work/{_work_on_fixture_recording(catalogue_db, catalogue_data['recording'])}",
    ]
    for url in urls:
        mobile.goto(url)
        width = mobile.evaluate("document.documentElement.scrollWidth")
        assert width <= 375, f"{url}: scrollWidth {width}"


def test_mobile_search_field_visible_without_scrolling(mobile, catalogue_url):
    mobile.goto(f"{catalogue_url}/en/")
    box = mobile.locator("input[name=q]").first.bounding_box()
    assert box is not None and box["y"] >= 0 and box["y"] + box["height"] <= 740
    assert box["x"] >= 0 and box["x"] + box["width"] <= 375


def test_mobile_listen_links_are_tall_enough(mobile, catalogue_url, catalogue_data):
    mobile.goto(f"{catalogue_url}/en/person/{catalogue_data['tauber']}")
    links = mobile.locator("a.listen")
    assert links.count() >= 1
    for i in range(links.count()):
        box = links.nth(i).bounding_box()
        assert box is not None and box["height"] >= 44, f"listen link {i}: {box}"


def test_skip_link_is_first_tab_stop_and_moves_focus_to_main(page, catalogue_url):
    # Not the start page: its search field has autofocus on purpose.
    page.goto(f"{catalogue_url}/en/sources")
    page.keyboard.press("Tab")
    expect(page.locator("a.skip-link")).to_be_focused()
    page.keyboard.press("Enter")
    assert page.evaluate("document.activeElement.id") == "main"


def test_language_switch_keeps_the_disc(page, catalogue_url, catalogue_db):
    disc = catalogue_db.execute("select disc_id from source_record where external_id = '380749696'").fetchone()["disc_id"]
    page.goto(f"{catalogue_url}/en/disc/{disc}")
    page.locator(".lang-switch a[lang=de]").click()
    expect(page).to_have_url(f"{catalogue_url}/de/disc/{disc}")


def test_language_switch_keeps_the_recording(page, catalogue_url, catalogue_data):
    rid = catalogue_data["recording"]
    page.goto(f"{catalogue_url}/en/recording/{rid}")
    page.locator(".lang-switch a[lang=de]").click()
    expect(page).to_have_url(f"{catalogue_url}/de/recording/{rid}")
    expect(page.locator("a.skip-link")).to_have_text("Zum Inhalt springen")
    expect(page.locator("html")).to_have_attribute("lang", "de")
    expect(page.locator(".kicker")).not_to_contain_text("Mx.")
    assert {c["name"]: c["value"] for c in page.context.cookies()}.get("lang") == "de"


def test_pages_make_no_third_party_requests_and_declare_alternates(page, catalogue_url, catalogue_data):
    hosts = set()
    page.on("request", lambda request: hosts.add(urlparse(request.url).hostname))
    paths = [
        "/en/",
        "/en/sources",
        "/en/search?q=Tauber",
        f"/en/person/{catalogue_data['tauber']}",
        f"/en/recording/{catalogue_data['recording']}",
    ]
    for path in paths:
        page.goto(catalogue_url + path)
        page.wait_for_load_state("networkidle")
        for code in ("de", "en"):
            assert page.locator(f'link[rel=alternate][hreflang="{code}"]').count() == 1, (path, code)
        inline = page.evaluate(
            "[...document.scripts].filter(s => !s.src && s.type !== 'application/ld+json').length")
        assert inline == 0, path
    hosts.discard(None)  # data: URLs have no host
    assert hosts == {"127.0.0.1"}


def test_mobile_recording_header_stays_inside_the_viewport(mobile, catalogue_url, catalogue_db):
    # Long, real-world header values: kicker, title and meta line must wrap, not run out of the page.
    from tests.catalogue_web_data import add_statement
    rid, _ = add_statement(
        catalogue_db, external_id="long-header", matrix_raw="2PG.1603-1", recording_key="gramophone|2PG|1603|",
        label="His Master's Voice (LC 0002)", catalog_no="DB 2101/DB 2104",
        title='Concerto in D major ("Adelaide") : 1st movement, concl.')
    mobile.goto(f"{catalogue_url}/en/recording/{rid}")
    overflow = mobile.evaluate("""() => {
        const width = document.documentElement.clientWidth;
        return [...document.querySelectorAll('.kicker, .kicker *, h1, .meta, .years')]
            .filter(el => el.getBoundingClientRect().right > width + 0.5)
            .map(el => el.tagName + '.' + el.className);
    }""")
    assert overflow == []


def test_mobile_start_page_does_not_scroll_sideways(mobile, catalogue_url, catalogue_data):
    # The showcase quotes long titles and the sources table has long names; neither may widen the page,
    # and no table column may hide in the table's own sideways scroller.
    for width in (320, 375):
        mobile.set_viewport_size({"width": width, "height": 740})
        for lang in ("en", "de"):
            mobile.goto(f"{catalogue_url}/{lang}/")
            assert mobile.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (width, lang)
            assert mobile.evaluate(
                "[...document.querySelectorAll('.start .rows')].every(r => r.scrollWidth <= r.clientWidth)"), (width, lang)


def test_start_page_showcase_titles_stay_readable_at_tablet_width(page, catalogue_url, catalogue_data):
    # Between phone and desktop the showcase must not squeeze the quoted titles into a narrow column.
    # Measure the title column (the grid cell), not the inline <q>: a short title is only as wide as its text.
    for width in (768, 960, 1280):
        page.set_viewport_size({"width": width, "height": 900})
        page.goto(f"{catalogue_url}/de/")
        narrowest = page.evaluate(
            "Math.min(...[...document.querySelectorAll('.converge__text')].map(e => e.getBoundingClientRect().width))")
        assert narrowest >= 200, (width, narrowest)


def test_record_page_listen_is_visible_without_scrolling_on_desktop(page, catalogue_url, catalogue_db, catalogue_data):
    disc = catalogue_db.execute(
        "select r.disc_id from source_record r join source s on s.id = r.source_id"
        " join mention m on m.source_record_id = r.id join copy c on c.mention_id = m.id"
        " where c.listen_url is not null and s.publishable order by r.id limit 1").fetchone()["disc_id"]
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{catalogue_url}/en/disc/{disc}")
    box = page.locator(".track .listen").first.bounding_box()
    assert box is not None and box["y"] + box["height"] <= 800, box


def test_merged_disc_shows_both_sides(page, catalogue_url, catalogue_db):
    from tests.catalogue_web_data import add_statement, disc_of
    add_statement(catalogue_db, external_id="e2e-m1", matrix_raw="Be 8801", recording_key="lindstrom|BE|8801|",
                  title="Merged side one", catalog_no="E 1")
    add_statement(catalogue_db, external_id="e2e-m2", matrix_raw="Be 8802", recording_key="lindstrom|BE|8802|",
                  title="Merged side two", catalog_no="E 1")
    disc, old = disc_of(catalogue_db, "dnb", "e2e-m1"), disc_of(catalogue_db, "dnb", "e2e-m2")
    catalogue_db.execute("update source_record set disc_id = %s where external_id = 'e2e-m2'", (disc,))
    catalogue_db.execute("insert into disc_redirect (old_id, new_id) values (%s, %s)", (old, disc))
    catalogue_db.commit()
    page.goto(f"{catalogue_url}/en/disc/{old}")
    expect(page).to_have_url(f"{catalogue_url}/en/disc/{disc}")
    expect(page.locator("h1")).to_have_text("Merged side one · Merged side two")
    expect(page.locator("#h-sides ~ ol").get_by_text("Merged side one")).to_be_visible()
    expect(page.locator("#h-sides ~ ol").get_by_text("Merged side two")).to_be_visible()
