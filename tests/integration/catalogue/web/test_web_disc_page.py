# Disc page: a published issue (one source record in v1) with its sides, credits, copies and sources.

import re

from tests.catalogue_web_data import add_statement, closed_source, disc_of, load_fixtures

BNF_COPY = {"institution": "BnF", "rism_siglum": "F-Pn", "shelfmark": "SD 1", "digitised": True,
            "listen_url": "https://gallica.example/1"}


def _h1(html: str) -> str:
    return re.search(r"<h1>(.*?)</h1>", html, re.S).group(1).strip()


def _visible_text(html: str) -> str:
    """The page text a reader sees: no tags, attributes or script contents."""
    html = re.sub(r"<script\b.*?</script>", " ", html, flags=re.S)
    return re.sub(r"<[^>]+>", " ", html)


def _section(html: str, heading_id: str) -> str:
    return html.split(f'id="{heading_id}"', 1)[1].split("</section>", 1)[0]


CARUSO = ("Enrico Caruso", "Tenor", None, "vocal", "tenor")


def _two_sides(conn, source="discogs", external_id="rel1", a_credits=(CARUSO,), b_credits=(CARUSO,)):
    add_statement(conn, source=source, external_id=external_id, matrix_raw="Be 7123",
                  recording_key="lindstrom|BE|7123|", title="Celeste Aida", credits=a_credits)
    add_statement(conn, source=source, external_id=external_id, matrix_raw="Be 7124",
                  recording_key="lindstrom|BE|7124|", title="Una furtiva lagrima", credits=b_credits)
    return disc_of(conn, source, external_id)


def test_discogs_release_credits_shown_once(web, catalogue_db):
    disc = _two_sides(catalogue_db)
    html = web.get(f"/en/disc/{disc}").get_data(as_text=True)
    # Once in the people list, not again per side (the meta line and citation repeat it on purpose).
    assert _visible_text(_section(html, "h-sides") + _section(html, "h-people")).count("Enrico Caruso") == 1
    assert "Enrico Caruso" in _section(html, "h-people")


def test_side_shows_only_its_own_composer(web, catalogue_db):
    verdi = ("Giuseppe Verdi", "Komponist", None, "composer")
    donizetti = ("Gaetano Donizetti", "Komponist", None, "composer")
    disc = _two_sides(catalogue_db, a_credits=(CARUSO, verdi), b_credits=(CARUSO, donizetti))
    html = web.get(f"/en/disc/{disc}").get_data(as_text=True)
    sides = _section(html, "h-sides")
    assert "Giuseppe Verdi" in sides and "Gaetano Donizetti" in sides and "Enrico Caruso" not in sides
    assert 'id="h-composer"' not in html


def test_record_page_terms(web, catalogue_db):
    # Visible copy says record/Tonträger, never disc/Platte (Pathé also issued cylinders).
    disc = _two_sides(catalogue_db)
    en = _visible_text(web.get(f"/en/disc/{disc}").get_data(as_text=True))
    assert not re.search(r"\bdiscs?\b", re.sub(r"https?://\S+", "", en), re.I)
    de = _visible_text(web.get(f"/de/disc/{disc}").get_data(as_text=True))
    assert "Tonträger" in de and "Platte" not in de


def test_record_page_has_no_dates_section(web, catalogue_db):
    add_statement(catalogue_db, external_id="dated", date_text="1907-03-02", year_from=1907)
    html = web.get(f"/en/disc/{disc_of(catalogue_db, 'dnb', 'dated')}").get_data(as_text=True)
    assert 'id="h-dates"' not in html and "1907" in html.split('id="h-people"', 1)[0]


def test_disc_without_matrix(web, catalogue_db):
    add_statement(catalogue_db, source="bnf", external_id="d1", recording_key=None, matrix_raw="",
                  title="Canción / Polo", label="Pathé", catalog_no="X 3460", copy=BNF_COPY)
    disc = disc_of(catalogue_db, "bnf", "d1")
    r = web.get(f"/en/disc/{disc}")
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert _h1(html) == "Canción / Polo"
    assert "Pathé" in html and "X 3460" in html
    assert "Matrix not given" in html
    assert 'href="https://gallica.example/1"' in html
    assert "Matrize nicht angegeben" in web.get(f"/de/disc/{disc}").get_data(as_text=True)


def test_disc_sides_link_recordings(web, catalogue_db):
    r1, _ = add_statement(catalogue_db, external_id="d2", matrix_raw="Be 7123", recording_key="lindstrom|BE|7123|")
    r2, _ = add_statement(catalogue_db, external_id="d2", matrix_raw="Be 7124", recording_key="lindstrom|BE|7124|",
                          title="Other side")
    html = web.get(f"/en/disc/{disc_of(catalogue_db, 'dnb', 'd2')}").get_data(as_text=True)
    assert f'href="/en/recording/{r1}"' in html and f'href="/en/recording/{r2}"' in html
    assert "Be 7123" in html and "Be 7124" in html


def test_side_title_links_its_recording(web, catalogue_db):
    # The title is what readers click; the matrix chip alone did not look like a link.
    r1, _ = add_statement(catalogue_db, external_id="t1", matrix_raw="Be 7123", recording_key="lindstrom|BE|7123|",
                          title="Celeste Aida")
    for lang in ("en", "de"):
        sides = _section(web.get(f"/{lang}/disc/{disc_of(catalogue_db, 'dnb', 't1')}").get_data(as_text=True),
                         "h-sides")
        assert f'<a class="main" href="/{lang}/recording/{r1}">Celeste Aida</a>' in sides


def test_side_without_recording_has_plain_title(web, catalogue_db):
    add_statement(catalogue_db, external_id="t2", matrix_raw="", recording_key=None, title="Polo")
    sides = _section(web.get(f"/en/disc/{disc_of(catalogue_db, 'dnb', 't2')}").get_data(as_text=True), "h-sides")
    assert '<span class="main">Polo</span>' in sides and "<a " not in sides.split("Polo")[0].rsplit("<li", 1)[1]


def test_unparsed_matrix_is_shown_without_link(web, catalogue_db):
    add_statement(catalogue_db, external_id="d3", matrix_raw="??-1", recording_key=None)
    html = web.get(f"/en/disc/{disc_of(catalogue_db, 'dnb', 'd3')}").get_data(as_text=True)
    assert "??-1" in html and "/en/recording/" not in html and "Matrix not given" not in html


def test_record_level_copy_listed_once(web, catalogue_db):
    for raw, key in (("Be 7123", "lindstrom|BE|7123|"), ("Be 7124", "lindstrom|BE|7124|")):
        add_statement(catalogue_db, source="bnf", external_id="d4", matrix_raw=raw, recording_key=key, copy=BNF_COPY)
    html = web.get(f"/en/disc/{disc_of(catalogue_db, 'bnf', 'd4')}").get_data(as_text=True)
    assert _section(html, "h-copies").count("SD 1") == 1


def test_copy_in_row_of_its_record(web, catalogue_db):
    add_statement(catalogue_db, source="bnf", external_id="d5", copy=BNF_COPY)
    html = web.get(f"/en/disc/{disc_of(catalogue_db, 'bnf', 'd5')}").get_data(as_text=True)
    copies = _section(html, "h-copies")
    row = copies.split('<li', 1)[1].split("</li>", 1)[0]
    assert "BnF" in row and "SD 1" in row and 'href="https://gallica.example/1"' in row
    assert "F-Pn" in copies.split("<details", 1)[1] and "d5" in copies.split("<details", 1)[1]
    assert 'id="h-preserved"' not in html


def test_several_copies_share_the_cell_of_their_record(web, catalogue_db):
    add_statement(catalogue_db, source="bnf", external_id="d7", copy=BNF_COPY)
    add_statement(catalogue_db, source="bnf", external_id="d7", matrix_raw="Be 7124", recording_key="lindstrom|BE|7124|",
                  copy={**BNF_COPY, "shelfmark": "SD 2", "listen_url": "https://gallica.example/2"})
    html = web.get(f"/en/disc/{disc_of(catalogue_db, 'bnf', 'd7')}").get_data(as_text=True)
    items = _section(html, "h-copies").split("<details", 1)[0].split("<li")[1:]
    assert len(items) == 1 and "SD 1" in items[0] and "SD 2" in items[0]


def test_holding_record_without_copy_says_none_named(web, catalogue_db):
    add_statement(catalogue_db, external_id="d6")
    html = web.get(f"/en/disc/{disc_of(catalogue_db, 'dnb', 'd6')}").get_data(as_text=True)
    sources = _section(html, "h-copies")
    assert "None named" in sources and "discography" not in sources


def test_discogs_disc_shows_release_title(web, catalogue_db):
    load_fixtures(catalogue_db)
    html = web.get(f"/en/disc/{disc_of(catalogue_db, 'discogs', '372679')}").get_data(as_text=True)
    assert _h1(html) == "Flamingo / Sleep"
    assert "Sleep = Sommeil" in html      # side B's own title in the side list


def test_disc_sources_and_citation(web, catalogue_db):
    add_statement(catalogue_db, source="bnf", external_id="ark:/12148/cbX", recording_key=None, matrix_raw="",
                  title="Polo", label="Pathé", catalog_no="X 3460")
    catalogue_db.execute("update mention set catalog_url = 'https://catalogue.example/x'")
    catalogue_db.commit()
    disc = disc_of(catalogue_db, "bnf", "ark:/12148/cbX")
    html = web.get(f"/en/disc/{disc}").get_data(as_text=True)
    sources = _section(html, "h-copies")
    assert "Bibliothèque nationale de France" in sources or "BnF" in sources
    assert "ark:/12148/cbX" in sources and 'href="https://catalogue.example/x"' in sources
    cite = html.split('id="citation-text"', 1)[1].split("</p>", 1)[0]
    assert "Pathé X 3460" in cite and f"/disc/{disc}" in cite and "Mx." not in cite
    assert '"@type": "MusicRelease"' in html


def test_withdrawn_disc_is_410(web, catalogue_db):
    add_statement(catalogue_db, external_id="gone", title="Secret Title", withdrawn=True)
    disc = disc_of(catalogue_db, "dnb", "gone")
    r = web.get(f"/en/disc/{disc}")
    html = r.get_data(as_text=True)
    assert r.status_code == 410
    assert "The source no longer provides this entry." in html and "Secret Title" not in html
    assert "Die Quelle stellt diesen Eintrag nicht mehr bereit." in web.get(f"/de/disc/{disc}").get_data(as_text=True)


def test_closed_source_disc_is_404(web, catalogue_db):
    code = closed_source(catalogue_db)
    add_statement(catalogue_db, source=code, external_id="x1", title="Hidden")
    assert web.get(f"/en/disc/{disc_of(catalogue_db, code, 'x1')}").status_code == 404


def test_unknown_disc_is_404(web, catalogue_db):
    assert web.get("/en/disc/999999").status_code == 404


def test_neutral_disc_url_redirects_to_language(web, catalogue_db):
    add_statement(catalogue_db, external_id="d5")
    disc = disc_of(catalogue_db, "dnb", "d5")
    r = web.get(f"/disc/{disc}", headers={"Accept-Language": "de"})
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/de/disc/{disc}")


def test_disc_redirect_is_followed(web, catalogue_db):
    add_statement(catalogue_db, external_id="d6")
    disc = disc_of(catalogue_db, "dnb", "d6")
    old = catalogue_db.execute("insert into disc default values returning id").fetchone()["id"]
    catalogue_db.execute("insert into disc_redirect (old_id, new_id) values (%s, %s)", (old, disc))
    catalogue_db.commit()
    r = web.get(f"/en/disc/{old}")
    assert r.status_code == 301 and r.headers["Location"].endswith(f"/en/disc/{disc}")


def test_record_without_mentions_is_200_with_notice(web, catalogue_db):
    # DNB reproduction records derive no mention but still get their own disc.
    source_id = catalogue_db.execute("select id from source where code = 'dnb'").fetchone()["id"]
    disc = catalogue_db.execute(
        "insert into source_record (source_id, external_id, payload, payload_hash)"
        " values (%s, 'repro', '{}', 'test') returning disc_id", (source_id,)).fetchone()["disc_id"]
    catalogue_db.commit()
    r = web.get(f"/en/disc/{disc}")
    assert r.status_code == 200 and "The source names no side of this record." in r.get_data(as_text=True)


def _copy(url: str, shelfmark: str = "SD 1") -> dict:
    return {**BNF_COPY, "shelfmark": shelfmark, "listen_url": url}


def test_side_rows_have_listen_from_the_copy(web, catalogue_db):
    disc = _two_sides(catalogue_db, source="bnf", external_id="ls")
    catalogue_db.execute("insert into copy (mention_id, institution, rism_siglum, shelfmark, digitised, listen_url)"
                         " select min(m.id), 'BnF', 'F-Pn', 'SD 1', true, 'https://gallica.example/1' from mention m")
    catalogue_db.commit()
    sides = _section(web.get(f"/en/disc/{disc}").get_data(as_text=True), "h-sides")
    assert sides.count('class="listen" href="https://gallica.example/1"') == 2


def test_several_listen_urls_first_in_rows_all_in_copies(web, catalogue_db):
    add_statement(catalogue_db, source="bnf", external_id="lu", copy=_copy("https://gallica.example/1"))
    add_statement(catalogue_db, source="bnf", external_id="lu", matrix_raw="Be 7124", recording_key="lindstrom|BE|7124|",
                  copy=_copy("https://gallica.example/2", "SD 2"))
    html = web.get(f"/en/disc/{disc_of(catalogue_db, 'bnf', 'lu')}").get_data(as_text=True)
    sides = _section(html, "h-sides")
    assert "gallica.example/1" in sides and "gallica.example/2" not in sides
    copies = _section(html, "h-copies")
    assert "gallica.example/1" in copies and "gallica.example/2" in copies


def test_single_side_names_the_gap(web, catalogue_db):
    add_statement(catalogue_db, external_id="one")
    html = web.get(f"/en/disc/{disc_of(catalogue_db, 'dnb', 'one')}").get_data(as_text=True)
    assert "The sources name no other side." in html
    assert "Die Quellen nennen keine weitere Seite." in web.get(
        f"/de/disc/{disc_of(catalogue_db, 'dnb', 'one')}").get_data(as_text=True)
    disc = _two_sides(catalogue_db)
    assert "no other side" not in web.get(f"/en/disc/{disc}").get_data(as_text=True)


def test_record_without_sides_has_no_gap_note(web, catalogue_db):
    from catalogue.web.queries.discs import get_disc
    from catalogue.web.sides import record_layout
    add_statement(catalogue_db, external_id="ns", matrix_raw="", recording_key=None, title=None)
    disc = disc_of(catalogue_db, "dnb", "ns")
    r = web.get(f"/en/disc/{disc}")
    assert r.status_code == 200
    if not record_layout(get_disc(catalogue_db, disc).statements).sides:
        assert "no other side" not in r.get_data(as_text=True)


def test_entry_id_inside_details(web, catalogue_db):
    add_statement(catalogue_db, external_id="entry-xyz")
    copies = _section(web.get(f"/en/disc/{disc_of(catalogue_db, 'dnb', 'entry-xyz')}").get_data(as_text=True), "h-copies")
    assert "entry-xyz" not in copies.split("<details", 1)[0] and "entry-xyz" in copies.split("<details", 1)[1]


def test_record_page_has_no_source_codes_next_to_names(web, catalogue_db):
    disc = _two_sides(catalogue_db)
    assert "· discogs" not in web.get(f"/en/disc/{disc}").get_data(as_text=True)


def test_record_page_starts_with_kicker_and_catalogue_number(web, catalogue_db):
    add_statement(catalogue_db, source="slub", external_id="k", label="Electrola", catalog_no="32-4827")
    html = web.get(f"/en/disc/{disc_of(catalogue_db, 'slub', 'k')}").get_data(as_text=True)
    kicker = html.split('class="kicker"', 1)[1].split("</p>", 1)[0]
    assert "Electrola · 32-4827" in kicker and 'class="card"' not in html.split("<h1", 1)[0]


def test_copy_lines_have_no_paragraph_margins():
    from pathlib import Path
    css = Path("catalogue/web/static/css/catalogue.css").read_text(encoding="utf-8")
    assert ".copies p { margin: 0; }" in css


def test_record_year_line_keeps_the_source_text(web, catalogue_db):
    add_statement(catalogue_db, source="slub", external_id="yx", date_text="[19xx]", year_from=1900)
    html = web.get(f"/en/disc/{disc_of(catalogue_db, 'slub', 'yx')}").get_data(as_text=True)
    line = html.split('class="years"', 1)[1].split("</p>", 1)[0]
    assert "[19xx]" in line and "1900" not in line


def _merge(conn, source, keep, *others):
    """Put the records `others` on the disc of record `keep` (what the merge-discs job does)."""
    disc = disc_of(conn, source, keep)
    for other in others:
        conn.execute("update source_record set disc_id = %s where external_id = %s"
                     " and source_id = (select id from source where code = %s)", (disc, other, source))
    conn.commit()
    return disc


def test_merged_dnb_disc_title_joins_sides(web, catalogue_db):
    add_statement(catalogue_db, external_id="04983", matrix_raw="Be 7123", title="Romanze, I. Teil", catalog_no="E 9563")
    add_statement(catalogue_db, external_id="04897", matrix_raw="Be 7124", recording_key="lindstrom|BE|7124|",
                  title="Romanze, II. Teil", catalog_no="E 9563")
    disc = _merge(catalogue_db, "dnb", "04983", "04897")
    html = web.get(f"/en/disc/{disc}").get_data(as_text=True)
    assert _h1(html) == "Romanze, I. Teil · Romanze, II. Teil"
    sides = _section(html, "h-sides")
    assert "Romanze, I. Teil" in sides and "Romanze, II. Teil" in sides


def test_discogs_disc_title_unchanged(web, catalogue_db):
    disc = _two_sides(catalogue_db)
    assert _h1(web.get(f"/en/disc/{disc}").get_data(as_text=True)) == "Celeste Aida"


def test_listen_link_only_on_its_own_side(web, catalogue_db):
    add_statement(catalogue_db, source="slub", external_id="la", title="Side A",
                  copy={**BNF_COPY, "listen_url": "https://slub.example/a"})
    add_statement(catalogue_db, source="slub", external_id="lb", matrix_raw="Be 7124",
                  recording_key="lindstrom|BE|7124|", title="Side B")
    disc = _merge(catalogue_db, "slub", "la", "lb")
    sides = _section(web.get(f"/en/disc/{disc}").get_data(as_text=True), "h-sides")
    assert sides.count('class="listen"') == 1
    first_row, second_row = sides.split('<li class="track">')[1:3]
    assert "slub.example/a" in first_row and "Side A" in first_row and 'class="listen"' not in second_row


def test_kicker_shows_both_side_numbers(web, catalogue_db):
    add_statement(catalogue_db, source="slub", external_id="ka", label="Odeon", catalog_no="Rxx 76591")
    add_statement(catalogue_db, source="slub", external_id="kb", label="Odeon", catalog_no="Rxx 76592",
                  matrix_raw="Be 7124", recording_key="lindstrom|BE|7124|")
    disc = _merge(catalogue_db, "slub", "ka", "kb")
    html = web.get(f"/en/disc/{disc}").get_data(as_text=True)
    kicker = html.split('class="kicker"', 1)[1].split("</p>", 1)[0]
    assert "Rxx 76591 / Rxx 76592" in kicker


def test_joined_title_matches_the_disc_page_title(catalogue_db):
    """The list (joined_titles) and the page (DiscPage.title) give one title for a merged disc, also with
    several mentions per record, empty record titles and a manual link on a later mention."""
    from catalogue.web.queries.discs import get_disc, joined_titles
    # record "p": first mention sorts last by catalog number, a later one first; empty record title
    add_statement(catalogue_db, external_id="p", matrix_raw="Be 1", recording_key="k|BE|1|", title="P first",
                  catalog_no="Z 9")
    add_statement(catalogue_db, external_id="p", matrix_raw="Be 2", recording_key="k|BE|2|", title="P second",
                  catalog_no="A 1")
    # record "q": a manual link on the second mention makes it the anchor mention
    add_statement(catalogue_db, external_id="q", matrix_raw="Be 3", recording_key="k|BE|3|", title="Q first",
                  catalog_no="M 5")
    add_statement(catalogue_db, external_id="q", matrix_raw="Be 4", recording_key="k|BE|4|", title="Q second",
                  catalog_no="B 2", link_method="manual")
    # record "r": own record title, no catalog number, matrix needs code point order
    add_statement(catalogue_db, external_id="r", matrix_raw="be 5", recording_key="k|BE|5|", title="R mention")
    catalogue_db.execute("update source_record set title = '' where external_id = 'p'")
    catalogue_db.execute("update source_record set title = 'R record' where external_id = 'r'")
    disc = _merge(catalogue_db, "dnb", "p", "q", "r")
    page_title = get_disc(catalogue_db, disc).title
    assert " · " in page_title
    assert joined_titles(catalogue_db, [disc])[disc] == page_title


def test_merged_multi_copy_disc_title_and_sides(web, catalogue_db):
    """Copies of one disc from DNB and Discogs: the sources' recordings differ only in the scope of
    their matrix key, the page shows each side once."""
    from catalogue.web.queries.discs import joined_titles
    for ext, matrix, key, title in (("a1", "KI 1067", "generic:odéon|KI|1067|", "A"),
                                    ("a2", "KI 1067", "generic:odéon|KI|1067|", "A"),
                                    ("b1", "KI 1068", "generic:odéon|KI|1068|", "B"),
                                    ("b2", "KI 1068", "generic:odéon|KI|1068|", "B")):
        add_statement(catalogue_db, external_id=ext, matrix_raw=matrix, recording_key=key, title=title)
    add_statement(catalogue_db, source="discogs", external_id="rel", matrix_raw="KI 1067",
                  recording_key="lindstrom|KI|1067|", title="A")
    add_statement(catalogue_db, source="discogs", external_id="rel", matrix_raw="KI 1068",
                  recording_key="lindstrom|KI|1068|", title="B")
    disc = _merge(catalogue_db, "dnb", "a1", "a2", "b1", "b2")
    catalogue_db.execute("update source_record set disc_id = %s where external_id = 'rel'", (disc,))
    catalogue_db.commit()
    html = web.get(f"/en/disc/{disc}").get_data(as_text=True)
    assert _h1(html) == "A · B"
    assert joined_titles(catalogue_db, [disc])[disc] == "A · B"
    assert _section(html, "h-sides").count('<li class="track">') == 2


def _year_line(web, disc_id: int) -> str:
    html = web.get(f"/en/disc/{disc_id}").get_data(as_text=True)
    return html.split('class="years"', 1)[1].split("</p>", 1)[0] if 'class="years"' in html else ""


def test_disc_page_shows_estimate_and_own_year_wins(web, catalogue_db):
    # Years estimated from catalogue-number neighbours (#227).
    from rebuild.stage_b_estimates import run_year_estimates
    from tests.catalogue_web_data import add_numbered_disc
    for i, n in enumerate((800, 810, 820)):
        add_numbered_disc(catalogue_db, f"n{i}", n, 1908, title="Other")
    add_numbered_disc(catalogue_db, "t", 805)
    add_numbered_disc(catalogue_db, "o", 5000, 1911)   # far from the others: no neighbour
    run_year_estimates(catalogue_db)
    catalogue_db.commit()   # the web client reads through its own connection
    estimated = _year_line(web, disc_of(catalogue_db, "discogs", "t"))
    assert "Year" in estimated and "ca. 1908" in estimated
    assert "Estimated from 3 dated records with catalogue numbers 800–820 (1908)" in estimated
    own = _year_line(web, disc_of(catalogue_db, "discogs", "o"))
    assert "1911" in own and "ca." not in own


# --- performers from another entry of the same recording (#129) ---

DERIVED_MARK = "Performer from another entry for this recording (Discogs)"


def _derived_caruso(conn, dnb_credits=()):
    from rebuild.stage_b_facts import run_recording_facts
    from tests.catalogue_web_data import add_person

    p = add_person(conn, "Enrico Caruso")
    rid, _ = add_statement(conn, source="discogs", external_id="rel", credits=(("Caruso", "Vocals", p, "vocal"),))
    add_statement(conn, source="dnb", external_id="idn", credits=dnb_credits)
    run_recording_facts(conn)
    conn.commit()
    return p, rid


def test_disc_page_marks_derived_performer(web, catalogue_db):
    p, _ = _derived_caruso(catalogue_db)
    html = web.get(f"/en/disc/{disc_of(catalogue_db, 'dnb', 'idn')}").get_data(as_text=True)
    people = _section(html, "h-people")
    assert f"/person/{p}" in people and DERIVED_MARK in people


def test_derived_performer_hidden_when_entry_names_a_performer(web, catalogue_db):
    # the entry's own (unlinked) performer wins; the carried-over one would repeat it (#129)
    p, _ = _derived_caruso(catalogue_db, dnb_credits=(("Caruso", "Tenor", None, "vocal"),))
    html = web.get(f"/en/disc/{disc_of(catalogue_db, 'dnb', 'idn')}").get_data(as_text=True)
    people = _section(html, "h-people")
    assert "Caruso" in people and DERIVED_MARK not in people and f"/person/{p}" not in people


def test_recording_page_shows_no_derived_credit(web, catalogue_db):
    _, rid = _derived_caruso(catalogue_db)
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    assert "Enrico Caruso" in html and DERIVED_MARK not in html


def test_own_writer_and_derived_performer_stay_two_entries(web, catalogue_db):
    from tests.catalogue_web_data import add_person

    composer = add_person(catalogue_db, "Ruggero Leoncavallo")
    p, _ = _derived_caruso(catalogue_db, dnb_credits=(("Leoncavallo", "Komponist", composer, "composer"),))
    html = web.get(f"/en/disc/{disc_of(catalogue_db, 'dnb', 'idn')}").get_data(as_text=True)
    people = _section(html, "h-people")
    assert f"/person/{composer}" in people and f"/person/{p}" in people
    assert people.count('class="derived"') == 1


def test_citation_names_no_derived_performer(web, catalogue_db):
    _derived_caruso(catalogue_db)
    html = web.get(f"/en/disc/{disc_of(catalogue_db, 'dnb', 'idn')}").get_data(as_text=True)
    citation = html.split('id="citation-text"', 1)[1].split("</p>", 1)[0]
    assert "Caruso" not in citation


def test_shared_entry_is_unmarked_when_one_side_credits_it_itself():
    from catalogue.web.sides import _split

    def entry(derived_from):
        return {"key": ("p", 1), "labels": ["Vocals"], "sources": ["dnb"], "derived_from": derived_from}

    for sides in ([[entry("Discogs")], [entry(None)]], [[entry(None)], [entry("Discogs")]]):
        shared, _rest = _split(sides)
        assert [e["derived_from"] for e in shared] == [None]
