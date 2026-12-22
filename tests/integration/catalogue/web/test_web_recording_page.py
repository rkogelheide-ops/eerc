# Recording detail page: content, redirects, labelling, escaping.

import re

from tests.catalogue_web_data import add_person, add_statement, disc_of, load_fixtures, person_id, recording_of_dnb


def test_recording_page_shows_sources_and_copy(web, catalogue_db):
    load_fixtures(catalogue_db)
    rid = recording_of_dnb(catalogue_db, "380749696")
    html = web.get(f"/de/recording/{rid}").get_data(as_text=True)
    assert "Richard Tauber" in html and "Titelabgleich" in html   # DNB name in direct order (#192)
    assert 'class="listen"' in html and '"@type": "MusicRecording"' in html


def test_source_table_shows_title_check_and_matrix_reading(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="a", title="Vier Worte", matrix_uncertain=True,
                           link_status="candidate", link_method="matrix_uncertain")
    add_statement(catalogue_db, source="discogs", external_id="b", title="Vier Worte")
    add_statement(catalogue_db, source="discogs", external_id="c", title="Ave Maria")
    add_statement(catalogue_db, source="discogs", external_id="d", title="Lied", link_method="manual")
    html = web.get(f"/de/recording/{rid}").get_data(as_text=True)
    head = html.split('class="kicker"')[1].split("<h1")[0]
    assert "mono--uncertain" not in head          # the manual "d" is the anchor, read safely
    table = html.split('id="h-sources"')[1].split("</table>")[0]
    assert table.count("passt zum Titel") == 0 and table.count("abweichender Titel") == 3
    assert table.count("mx--uncertain") == 1
    assert "Zuordnung ungeprüft" not in html and "Zuordnung bestätigt" not in html
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    assert "different title" in html and "unconfirmed link" not in html


def test_uncertain_anchor_is_marked_in_the_header(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="u", title="Lied", matrix_uncertain=True)
    add_statement(catalogue_db, source="discogs", external_id="v", title="Lied")
    add_statement(catalogue_db, source="discogs", external_id="w", title="Lied", link_method="manual")
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    table = html.split('id="h-sources"')[1].split("</table>")[0]
    assert "linked by hand" not in table          # the manual "w" is the anchor: no verdict on its row
    rid2, _ = add_statement(catalogue_db, external_id="x", matrix_raw="Be 9", recording_key="lindstrom|BE|9|",
                            title="Lied", matrix_uncertain=True)
    add_statement(catalogue_db, source="discogs", external_id="y", matrix_raw="Be 9",
                  recording_key="lindstrom|BE|9|", title="Lied")
    html = web.get(f"/en/recording/{rid2}").get_data(as_text=True)
    head = html.split('class="kicker"')[1].split("<h1")[0]
    assert "mono--uncertain" in head and "pill" not in head
    table = html.split('id="h-sources"')[1].split("</table>")[0]
    assert table.count("matches the title") == 1


def test_merged_id_redirects_permanently(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="a")
    old = rid + 1000
    catalogue_db.execute("insert into recording_redirect (old_id, new_id) values (%s, %s)", (old, rid))
    catalogue_db.commit()
    r = web.get(f"/en/recording/{old}")
    assert r.status_code == 301 and r.headers["Location"].endswith(f"/en/recording/{rid}")


def test_neutral_url_redirects_by_language(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="a")
    r = web.get(f"/recording/{rid}", headers={"Accept-Language": "en"})
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/en/recording/{rid}")
    r = web.get(f"/recording/{rid}", headers={"Accept-Language": "de"})
    assert r.headers["Location"].endswith(f"/de/recording/{rid}")


def test_unknown_recording_404(web, catalogue_db):
    assert web.get("/en/recording/999999").status_code == 404


def test_orphan_recording_200_with_notice(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="w", withdrawn=True)
    r = web.get(f"/en/recording/{rid}")
    assert r.status_code == 200
    assert "This recording currently has no published source statements." in r.get_data(as_text=True)


def test_orphan_keeps_see_also_links_and_hides_the_row(web, catalogue_db):
    a, _ = add_statement(catalogue_db, external_id="w", withdrawn=True, recording_key="lindstrom|BE|91|")
    b, _ = add_statement(catalogue_db, external_id="t", matrix_raw="Be 92", recording_key="lindstrom|BE|92|")
    catalogue_db.execute("insert into recording_split (from_id, to_id) values (%s, %s)", (a, b))
    catalogue_db.commit()
    r = web.get(f"/en/recording/{a}")
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert "This recording currently has no published source statements." in html
    assert f'href="/en/recording/{b}"' in html and 'lang="zxx">Be 92' in html
    assert "lindstrom|BE|91|" not in html and "Be 7123" not in html


def test_orphan_see_also_without_public_target_falls_back_to_text(web, catalogue_db):
    a, _ = add_statement(catalogue_db, external_id="w", withdrawn=True, recording_key="lindstrom|BE|91|")
    b, _ = add_statement(catalogue_db, external_id="w2", withdrawn=True, recording_key="lindstrom|BE|92|")
    catalogue_db.execute("insert into recording_split (from_id, to_id) values (%s, %s)", (a, b))
    catalogue_db.commit()
    html = web.get(f"/en/recording/{a}").get_data(as_text=True)
    assert f'href="/en/recording/{b}"' in html and "lindstrom|BE|92|" not in html


def test_credit_names_link_to_person_pages(web, catalogue_db):
    load_fixtures(catalogue_db)
    pid = person_id(catalogue_db, gnd="118620967")
    html = web.get(f"/en/recording/{recording_of_dnb(catalogue_db, '380749696')}").get_data(as_text=True)
    assert f'href="/en/person/{pid}"' in html
    rid, mid = add_statement(catalogue_db, external_id="lnk", title="Lnk",
                             credits=(("Komp", "Komponist", pid),))
    disc = web.get(f"/en/disc/{disc_of(catalogue_db, 'dnb', 'lnk')}").get_data(as_text=True)
    assert f'href="/en/person/{pid}"' in disc


def test_citation_uses_neutral_url(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="a")
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    assert f"http://localhost/recording/{rid} (accessed " in html


def test_markup_in_title_is_escaped(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="x", title='</script><script>alert(1)</script> & "q"')
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    assert "<script>alert(1)" not in html and "</script><script>" not in html


def test_no_copy_note_for_discogs_only_is_on_the_record(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, source="discogs", external_id="d", link_status="candidate")
    assert 'class="listen"' not in web.get(f"/en/recording/{rid}").get_data(as_text=True)
    disc = disc_of(catalogue_db, "discogs", "d")
    sources = web.get(f"/en/disc/{disc}").get_data(as_text=True).split('id="h-copies"', 1)[1]
    assert "None known (discography, not a collection)" in sources.split("</section>", 1)[0]


def test_performers_deduplicated_authority_links_only_in_json_ld(web, catalogue_db):
    # Authority links are shown once on the person page, not after every credit;
    # the recording's JSON-LD still names them (sameAs).
    pid = add_person(catalogue_db, "Tauber, Richard", gnd="118620967", wikidata="Q77213", name_source="gnd")
    credits = (("Richard Tauber", "Interpret, Tenor", pid),)
    rid, _ = add_statement(catalogue_db, external_id="a", credits=credits)
    add_statement(catalogue_db, source="discogs", external_id="b", link_status="candidate", credits=credits)
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    performers = _people(html)
    assert performers.count("Richard Tauber") == 1
    assert "d-nb.info" not in performers and "wikidata.org" not in performers
    json_ld = html.split('application/ld+json')[1].split("</script>")[0]
    assert "https://d-nb.info/gnd/118620967" in json_ld and "https://www.wikidata.org/wiki/Q77213" in json_ld
    disc = disc_of(catalogue_db, "dnb", "a")
    assert "d-nb.info" not in web.get(f"/en/disc/{disc}").get_data(as_text=True)


def test_issued_on_lists_discs(web, catalogue_db):
    a, _ = add_statement(catalogue_db, external_id="x", matrix_raw="Be 1", recording_key="lindstrom|BE|1|",
                         catalog_no="O-1234")
    b, _ = add_statement(catalogue_db, external_id="x", matrix_raw="Be 2", recording_key="lindstrom|BE|2|",
                         catalog_no="O-1234")
    c, _ = add_statement(catalogue_db, external_id="s", matrix_raw="Be 3", recording_key="lindstrom|BE|3|")
    catalogue_db.execute("insert into recording_split (from_id, to_id) values (%s, %s)", (a, c))
    catalogue_db.commit()
    html = web.get(f"/en/recording/{a}").get_data(as_text=True)
    issued = html.split('id="h-issued"', 1)[1].split("</section>", 1)[0]
    assert "Issued on" in html and "Other side" not in html
    assert f'href="/en/disc/{disc_of(catalogue_db, "dnb", "x")}"' in issued and "O-1234" in issued
    assert f'href="/en/recording/{b}"' in issued and 'lang="zxx">Be 2</span>' in issued
    assert f"/en/recording/{c}" in html      # see also
    assert "Erschienen auf" in web.get(f"/de/recording/{a}").get_data(as_text=True)


def test_other_side_and_see_also_titles_link(web, catalogue_db):
    a, _ = add_statement(catalogue_db, external_id="x", matrix_raw="Be 1", recording_key="lindstrom|BE|1|")
    b, _ = add_statement(catalogue_db, external_id="x", matrix_raw="Be 2", recording_key="lindstrom|BE|2|",
                         title="Other title")
    c, _ = add_statement(catalogue_db, external_id="s", matrix_raw="Be 3", recording_key="lindstrom|BE|3|",
                         title="Split title")
    catalogue_db.execute("insert into recording_split (from_id, to_id) values (%s, %s)", (a, c))
    catalogue_db.commit()
    html = web.get(f"/en/recording/{a}").get_data(as_text=True)
    assert f'<a class="main" href="/en/recording/{b}">Other title</a>' in _issued(html)
    assert f'<a class="main" href="/en/recording/{c}">Split title</a>' in html


def _issued(html: str) -> str:
    return html.split('id="h-issued"', 1)[1].split("</section>", 1)[0]


def test_sources_link_to_disc(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="src")
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    sources = html.split('id="h-sources"', 1)[1].split("</section>", 1)[0]
    assert f'href="/en/disc/{disc_of(catalogue_db, "dnb", "src")}"' in sources and "/entry/" not in html


def test_matrix_key_and_json_ld_url(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="a")
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    assert "lindstrom|BE|7123|" in html
    assert re.search(r'"url": "http://localhost/recording/%d"' % rid, html)


def _people(html: str) -> str:
    """The page's people section (performers and composers in one list)."""
    return html.split('id="h-people"')[1].split("</section>")[0]


def test_recording_person_once_with_term(web, catalogue_db):
    gigli = add_person(catalogue_db, "Gigli, Beniamino")
    rid, _ = add_statement(catalogue_db, source="slub", external_id="s", credits=(
        ("Gigli, Beniamino", "Interpret, Tenor", gigli, "vocal", "tenor"),))
    add_statement(catalogue_db, source="bnf", external_id="b", credits=(
        ("Gigli, Beniamino", "721", gigli, "vocal", None),))
    add_statement(catalogue_db, source="dnb", external_id="d", credits=(
        ("Beniamino Gigli", None, gigli, "vocal", "tenor", "Beniamino Gigli, tenor"),))
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    section = _people(html)
    assert section.count("<dd>") == 1 and ">Tenor</span>" in section
    assert "slub" not in section and "dnb" not in section


def test_conflicting_terms_both_shown(web, catalogue_db):
    pid = add_person(catalogue_db, "Singer, A")
    rid, _ = add_statement(catalogue_db, source="slub", external_id="s", credits=(
        ("Singer, A", "Tenor", pid, "vocal", "tenor"),))
    add_statement(catalogue_db, source="dnb", external_id="d", credits=(
        ("A. Singer", None, pid, "vocal", "baritone"),))
    section = _people(web.get(f"/en/recording/{rid}").get_data(as_text=True))
    assert ">Tenor, Baritone</span>" in section


def test_author_in_composer_section(web, catalogue_db):
    pid = add_person(catalogue_db, "Glazer, Tibor", discogs="1")   # a Discogs name: shown as stored
    rid, _ = add_statement(catalogue_db, source="discogs", external_id="g", credits=(
        ("Glazer", "Written By", pid, "author", None),))
    people = _people(web.get(f"/en/recording/{rid}").get_data(as_text=True))
    assert re.search(r">Composer / text</span></dt>\s*<dd><a [^>]*>Glazer", people)


def test_raw_roles_in_title_attribute(web, catalogue_db):
    pid = add_person(catalogue_db, "Gigli, Beniamino")
    rid, _ = add_statement(catalogue_db, source="dnb", external_id="d", credits=(
        ("Beniamino Gigli", "Interpret, Tenor", pid, "vocal", "tenor", "Beniamino Gigli, tenor. Maria Caniglia, soprano"),))
    section = _people(web.get(f"/en/recording/{rid}").get_data(as_text=True))
    assert 'title="Interpret, Tenor · Beniamino Gigli, tenor. Maria Caniglia, soprano"' in section


def test_unlinked_names_merge_on_name_key_and_generic_label_is_dropped(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, source="dnb", external_id="d", credits=(
        ("Gigli, Beniamino", "Interpret", None, "vocal", None),
        ("Beniamino Gigli", None, None, "vocal", "tenor"),
        ("Orchestra X", None, None, "performer", None)))
    section = _people(web.get(f"/en/recording/{rid}").get_data(as_text=True))
    assert section.count("Beniamino") == 1 and ">Tenor</span>" in section and "Vocal" not in section
    assert ">Performer</span>" in section


def test_not_yet_normalised_credits_fall_back_to_the_raw_role(web, catalogue_db):
    pid = add_person(catalogue_db, "Gigli, Beniamino")
    rid, _ = add_statement(catalogue_db, external_id="d", credits=(("Gigli", "Interpret, Tenor", pid),))
    assert ">Tenor</span>" in web.get(f"/en/recording/{rid}").get_data(as_text=True)


def test_inverted_person_names_shown_in_direct_order(web, catalogue_db):
    cleva = add_person(catalogue_db, "Cleva, Fausto", name_source="gnd")
    verdi = add_person(catalogue_db, "Verdi, Giuseppe", name_source="gnd")
    rid, _ = add_statement(catalogue_db, source="dnb", external_id="c", title="Aida", credits=(
        ("Fausto Cleva", "Dirigent", cleva, "conductor", None),
        ("Breuer, Franz Josef", "Interpret", None, "vocal", None),
        ("Verdi, Giuseppe", "Komponist", verdi, "composer", None)))
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    people = _people(html)
    assert f'href="/en/person/{cleva}">Fausto Cleva</a>' in people
    assert "Cleva, Fausto" not in html
    # Unlinked names stay as the source credits them.
    assert "Breuer, Franz Josef" in people
    assert f'href="/en/person/{verdi}">Giuseppe Verdi</a>' in people
    assert '"name": "Fausto Cleva"' in html
    # The citation keeps the composer's surname only.
    assert "Aida (Verdi)" in html and "Fausto Cleva, Aida" in html
    disc = web.get(f"/en/disc/{disc_of(catalogue_db, 'dnb', 'c')}").get_data(as_text=True)
    assert ">Fausto Cleva</a>" in disc and "Cleva, Fausto" not in disc


def test_names_not_from_gnd_keep_their_comma(web, catalogue_db):
    mares = add_person(catalogue_db, "Joe Mares, Jr.")
    orchestra = add_person(catalogue_db, "Orchester Des Deutschen Opernhauses, Berlin")
    baxter = add_person(catalogue_db, "Les Baxter, His Chorus and Orchestra", name_source="gnd")
    rid, _ = add_statement(catalogue_db, source="discogs", external_id="m", title="Song", credits=(
        ("Joe Mares, Jr.", "Clarinet", mares, "instrumental", "clarinet"),
        ("Orchester Des Deutschen Opernhauses, Berlin", "Orchestra", orchestra, "ensemble", None),
        ("Les Baxter, His Chorus and Orchestra", "Performer", baxter, "performer", None)))
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    performers = _people(html)
    for name in ("Joe Mares, Jr.", "Orchester Des Deutschen Opernhauses, Berlin",
                 "Les Baxter, His Chorus and Orchestra"):
        assert f">{name}</a>" in performers
    assert '"name": "Joe Mares, Jr."' in html and "Joe Mares, Jr., Song" in html
    assert "Jr. Joe Mares" not in html and "Berlin Orchester" not in html


def test_library_names_shown_in_direct_order_discogs_names_as_stored(web, catalogue_db):
    """#192: names from BnF and SBN credits are stored surname first and shown in direct order;
    a Discogs name with a comma is no inverted name ("Master Records, Inc.")."""
    lionel = add_person(catalogue_db, "Lionel, Guy", bnf="13802478g")
    torri = add_person(catalogue_db, "Torri, Rosina", sbn="RAVV029838")
    label = add_person(catalogue_db, "Master Records, Inc.", discogs="1")
    rid, _ = add_statement(catalogue_db, source="bnf", external_id="l", title="Song", credits=(
        ("Lionel, Guy", "Interprète", lionel, "performer", None),
        ("Torri, Rosina", "Interprete", torri, "vocal", None),
        ("Master Records, Inc.", "Performer", label, "performer", None)))
    performers = _people(web.get(f"/en/recording/{rid}").get_data(as_text=True))
    assert f'href="/en/person/{lionel}">Guy Lionel</a>' in performers
    assert f'href="/en/person/{torri}">Rosina Torri</a>' in performers
    assert ">Master Records, Inc.</a>" in performers
    assert "<h1>Guy Lionel</h1>" in web.get(f"/en/person/{lionel}").get_data(as_text=True)


GALLICA = {"institution": "BnF", "rism_siglum": "F-Pn", "shelfmark": "SD 1", "digitised": True,
           "listen_url": "https://gallica.example/1"}


def test_recording_header_has_no_catalogue_numbers(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="h", catalog_no="O-1234")
    catalogue_db.execute("update mention set take = 2"); catalogue_db.commit()
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    head = html.split('class="kicker"', 1)[1].split("</h1>", 1)[0]
    assert "Cat. no." not in head and "O-1234" not in head


def test_recording_header_shows_normalised_key_not_raw_form_and_take(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="k", matrix_raw="2 EA 5256 II", label="Electrola",
                           recording_key="gramophone|2EA|5256|")
    catalogue_db.execute("update mention set take = 2"); catalogue_db.commit()
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    head = html.split('class="kicker"', 1)[1].split("</h1>", 1)[0]
    assert ">2EA 5256</span>" in head and "Electrola" in head
    assert "2 EA 5256 II" not in head and "take 2" not in head
    assert "2 EA 5256 II" in html  # the raw form stays in the source table


def test_recording_header_falls_back_to_raw_form_for_unparsed_key(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="r", matrix_raw="Side A BS 551", recording_key="decca|raw:SideABS551")
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    head = html.split('class="kicker"', 1)[1].split("</h1>", 1)[0]
    assert ">Side A BS 551</span>" in head


def test_catalogue_numbers_in_issued_on(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="i", catalog_no="O-1234")
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    issued = html.split('id="h-issued"', 1)[1].split("</section>", 1)[0]
    assert "O-1234" in issued and f'href="/en/disc/{disc_of(catalogue_db, "dnb", "i")}"' in issued


def test_no_preserved_section_but_listen_line(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, source="bnf", external_id="l", copy=GALLICA)
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    assert 'id="h-preserved"' not in html
    row = _issued(html)
    assert 'class="listen" href="https://gallica.example/1"' in row
    assert f'href="/en/disc/{disc_of(catalogue_db, "bnf", "l")}"' in row


def test_listen_line_without_disc_keeps_link(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, source="bnf", external_id="n", copy=GALLICA)
    catalogue_db.execute("update source_record set disc_id = null"); catalogue_db.commit()
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    assert 'href="https://gallica.example/1"' in _issued(html) and "Digitised copy" in _issued(html)


def test_source_comparison_heading(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="sc")
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    assert '<h2 id="h-sources">What each source says</h2>' in html


def test_listen_in_the_row_of_its_record(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, source="bnf", external_id="l1", label="Odeon", catalog_no="O-1",
                           copy=GALLICA)
    add_statement(catalogue_db, source="bnf", external_id="l2", label="Parlophon", catalog_no="P-2",
                  copy={**GALLICA, "shelfmark": "SD 2", "listen_url": "https://gallica.example/2"})
    rows = _issued(web.get(f"/en/recording/{rid}").get_data(as_text=True)).split('class="track"')[1:]
    odeon = next(r for r in rows if "Odeon O-1" in r)
    parlophon = next(r for r in rows if "Parlophon P-2" in r)
    assert "gallica.example/1" in odeon and "gallica.example/2" not in odeon
    assert "gallica.example/2" in parlophon
    assert "Anhören" in _issued(web.get(f"/de/recording/{rid}").get_data(as_text=True))


def test_issued_on_groups_same_catalogue_number(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, source="slub", external_id="g1", label="Electrola", catalog_no="32-4827")
    add_statement(catalogue_db, source="slub", external_id="g2", label="Electrola", catalog_no="32-4827")
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    issued = _issued(html)
    assert issued.count('class="track"') == 1 and "2 entries" in issued
    assert f'href="/en/disc/{disc_of(catalogue_db, "slub", "g1")}"' in issued
    sources = html.split('id="h-sources"', 1)[1]     # every entry stays reachable from the source table
    for ext in ("g1", "g2"):
        assert f'href="/en/disc/{disc_of(catalogue_db, "slub", ext)}"' in sources


def test_discogs_only_names_are_folded(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, source="slub", external_id="p1", credits=(
        ("Gigli, Beniamino", "Tenor", None, "vocal", "tenor"),))
    add_statement(catalogue_db, source="discogs", external_id="p2", credits=(
        ("Gigli, Beniamino", "Tenor", None, "vocal", "tenor"), ("Iva Pacetti", "Soprano", None, "vocal", "soprano")))
    people = _people(web.get(f"/en/recording/{rid}").get_data(as_text=True))
    shown, folded = people.split("<details", 1)
    assert "Gigli" in shown and "Pacetti" not in shown
    assert "Pacetti" in folded and "1 more name from one discography only" in folded


def test_year_line_names_disagreeing_sources(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, source="bnf", external_id="y1", date_text="[1938]", year_from=1938)
    add_statement(catalogue_db, source="discogs", external_id="y2", year_from=1947)
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    line = html.split('class="years"', 1)[1].split("</p>", 1)[0]
    assert "sources disagree" in line and "1947 (Discogs" in line and "[1938] (Biblioth" in line


def test_year_line_shows_the_year_a_range_contains(web, catalogue_db):
    # A vague "[19xx]" (no year since #221) and a range containing 1938 agree with "[1938]" (#65).
    rid, _ = add_statement(catalogue_db, source="slub", external_id="y3", date_text="[19xx]")
    add_statement(catalogue_db, source="dnb", external_id="y4", date_text="1937-1939", year_from=1937, year_to=1939)
    add_statement(catalogue_db, source="bnf", external_id="y5", date_text="[1938]", year_from=1938, year_to=1938)
    line = web.get(f"/en/recording/{rid}").get_data(as_text=True).split('class="years"', 1)[1].split("</p>", 1)[0]
    assert "disagree" not in line and "Year [1938]" in line


def test_recording_place_is_shown(web, catalogue_db):
    # SBN gives the place apart from the date (#193).
    rid, _ = add_statement(catalogue_db, source="sbn", external_id="pl", date_text="1925-03-16", year_from=1925,
                           year_to=1925, recording_place="Milano")
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    line = html.split('class="places"', 1)[1].split("</p>", 1)[0]
    assert "Recorded in Milano" in line
    assert "1925-03-16, Milano" not in html


def test_disagreeing_places_name_their_sources(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, source="sbn", external_id="p1", recording_place="Milano")
    add_statement(catalogue_db, source="sbn", external_id="p2", recording_place="New York")
    line = web.get(f"/en/recording/{rid}").get_data(as_text=True).split('class="places"', 1)[1].split("</p>", 1)[0]
    assert "sources disagree" in line and "Milano (" in line and "New York (" in line


def test_restricted_listen_keeps_note(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, source="bnf", external_id="r", copy={**GALLICA, "access_note": "on site only"})
    issued = _issued(web.get(f"/en/recording/{rid}").get_data(as_text=True))
    assert "on site only" in issued and 'class="listen"' not in issued


def test_no_source_codes_next_to_names(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, source="slub", external_id="n", credits=(
        ("Gigli, Beniamino", "Tenor", None, "vocal", "tenor"),))
    assert "· slub" not in web.get(f"/en/recording/{rid}").get_data(as_text=True)


def test_group_counts_entries_per_source(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, source="dnb", external_id="c1", label="Electrola", catalog_no="DB 3158")
    add_statement(catalogue_db, source="dnb", external_id="c2", label="Electrola", catalog_no="DB 3158")
    add_statement(catalogue_db, source="discogs", external_id="c3", label="Electrola", catalog_no="DB 3158")
    sub = _issued(web.get(f"/en/recording/{rid}").get_data(as_text=True)).split('class="track__sub"', 1)[1].split("</p>", 1)[0]
    assert "3 entries" in sub and sub.count("Deutsche Nationalbibliothek") == 1
    assert "Deutsche Nationalbibliothek (2)" in sub and "Discogs" in sub and "Discogs (" not in sub


def test_long_list_of_other_sides_is_cut(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, source="discogs", external_id="set", matrix_raw="Be 1",
                           recording_key="lindstrom|BE|1|")
    for n in range(2, 8):
        add_statement(catalogue_db, source="discogs", external_id="set", matrix_raw=f"Be {n}",
                      recording_key=f"lindstrom|BE|{n}|")
    issued = _issued(web.get(f"/en/recording/{rid}").get_data(as_text=True))
    assert issued.count('class="mx-link"') == 3 and "and 3 more sides" in issued


def test_year_line_does_not_claim_disagreement_for_one_year(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, source="dnb", external_id="ya", date_text="[1937]", year_from=1937)
    add_statement(catalogue_db, source="discogs", external_id="yb", date_text="1937-05-00", year_from=1937)
    line = web.get(f"/en/recording/{rid}").get_data(as_text=True).split('class="years"', 1)[1].split("</p>", 1)[0]
    assert "disagree" not in line and "1937" in line


# Works of the recording (catalogue.web.queries.works.recording_works).

from catalogue.web.queries.works import recording_works  # noqa: E402
from tests.catalogue_web_data import add_part, add_work, closed_source, link_work  # noqa: E402


def test_recording_shows_work_and_parent(web, catalogue_db):
    conn = catalogue_db
    opera = add_work(conn, "Gianni Schicchi")
    aria = add_work(conn, "O mio babbino caro", composer_text="Puccini, Giacomo")
    add_part(conn, aria, opera)
    rid, mid = add_statement(conn, external_id="a")
    link_work(conn, mid, aria)
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    assert "Work:" in html and f'href="/en/work/{aria}"' in html
    assert "from" in html and f'href="/en/work/{opera}"' in html and "(Puccini)" in html


def test_side_unknown_works_in_second_line(web, catalogue_db):
    conn = catalogue_db
    a, b = add_work(conn, "Habanera"), add_work(conn, "Seguidilla")
    rid, mid = add_statement(conn, external_id="a")
    link_work(conn, mid, a, side_uncertain=True)
    link_work(conn, mid, b, side_uncertain=True)
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    assert "On this record (side unknown):" in html and "Work:" not in html
    assert f'href="/en/work/{a}"' in html and f'href="/en/work/{b}"' in html


def test_certain_wins_over_uncertain(catalogue_db):
    conn = catalogue_db
    w = add_work(conn, "Habanera")
    rid, m1 = add_statement(conn, external_id="a")
    _, m2 = add_statement(conn, source="bnf", external_id="b")
    link_work(conn, m1, w)
    link_work(conn, m2, w, side_uncertain=True)
    certain, uncertain = recording_works(conn, rid)
    assert [r.id for r in certain] == [w] and uncertain == ()


def test_weak_only_work_marked(catalogue_db):
    conn = catalogue_db
    w = add_work(conn, "Habanera")
    rid, mid = add_statement(conn, external_id="a")
    link_work(conn, mid, w, method="title_only")
    certain, _ = recording_works(conn, rid)
    assert certain[0].weak is True


def test_rejected_and_closed_links_not_shown(catalogue_db):
    conn = catalogue_db
    w, v = add_work(conn, "Habanera"), add_work(conn, "Seguidilla")
    rid, m1 = add_statement(conn, external_id="a")
    _, m2 = add_statement(conn, source=closed_source(conn), external_id="b")
    link_work(conn, m1, w, status="rejected")
    link_work(conn, m2, v)
    assert recording_works(conn, rid) == ((), ())


def test_old_url_redirects_after_merge_recordings(web, catalogue_db):
    from catalogue.merge_recordings import merge_recordings
    from tests.integration.catalogue.test_merge_recordings import strong_tosca

    a, b = strong_tosca(catalogue_db)
    merge_recordings(catalogue_db)
    r = web.get(f"/en/recording/{b}")
    assert r.status_code == 301 and r.headers["Location"].endswith(f"/en/recording/{a}")
    assert web.get(f"/en/recording/{a}").status_code == 200


def test_page_title_prefers_the_original_over_a_translated_anchor(web, catalogue_db):
    # #139: the SLUB anchor carries the German translation; most entries name the original.
    conn = catalogue_db
    duet = add_work(conn, "O soave fanciulla")
    rid, anchor = add_statement(conn, source="slub", external_id="s",
                                title="O Du süßestes Mädchen : aus Die Bohème / Puccini")
    _rid, de = add_statement(conn, external_id="d1", title="O du süssestes Mädchen : aus \"Die Bohème\"")
    _rid, it = add_statement(conn, external_id="d2", title="O soave fanciulla : \"Bohème\"")
    for mid in (anchor, de, it):
        link_work(conn, mid, duet)
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    assert "<h1>O soave fanciulla : &#34;Bohème&#34;</h1>" in html
    assert "<title>O soave fanciulla : &#34;Bohème&#34; - " in html


def test_weak_links_do_not_choose_the_title(web, catalogue_db):
    conn = catalogue_db
    duet = add_work(conn, "O soave fanciulla")
    rid, anchor = add_statement(conn, source="slub", external_id="s", title="O Du süßestes Mädchen")
    _rid, it = add_statement(conn, external_id="d2", title="O soave fanciulla")
    for mid in (anchor, it):
        link_work(conn, mid, duet, method="title_only")
    assert "<h1>O Du süßestes Mädchen</h1>" in web.get(f"/en/recording/{rid}").get_data(as_text=True)


def test_wide_date_ranges_are_not_shown(web, catalogue_db):
    # "1900-1959" says as little as no date (#221): neither the recording nor the disc page shows it.
    rid, _ = add_statement(catalogue_db, external_id="wide", title="Lied", date_text="1900-1959",
                           year_from=1900, year_to=1959)
    add_statement(catalogue_db, source="slub", external_id="near", title="Lied", date_text="[1906/07]",
                  year_from=1906, year_to=1907)
    recording = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    assert "1900-1959" not in recording and "[1906/07]" in recording
    disc = disc_of(catalogue_db, "dnb", "wide")
    assert "1900-1959" not in web.get(f"/en/disc/{disc}").get_data(as_text=True)


def test_placeholder_credit_shows_text_without_link(web, catalogue_db):
    # A placeholder credit keeps the text the source gave, but links nowhere and is
    # left out of the JSON-LD performers (#162).
    pid = add_person(catalogue_db, "Various artists", discogs="194", kind="placeholder")
    rid, _ = add_statement(catalogue_db, external_id="a", credits=(("Verschiedene", "Interpret", pid, "vocal"),))
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    assert "Verschiedene" in _people(html) and f"/person/{pid}" not in html
    json_ld = html.split('application/ld+json')[1].split("</script>")[0]
    assert "byArtist" not in json_ld or ("Verschiedene" not in json_ld and "Various artists" not in json_ld)


def test_recording_json_ld_types_ensembles_as_music_group(web, catalogue_db):
    orchestra = add_person(catalogue_db, "Berliner Philharmoniker", kind="ensemble")
    singer = add_person(catalogue_db, "Tauber, Richard")
    rid, _ = add_statement(catalogue_db, external_id="a", credits=(
        ("Richard Tauber", "Interpret", singer, "vocal"),
        ("Berliner Philharmoniker", "Orchester", orchestra, "ensemble")))
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    json_ld = html.split('application/ld+json')[1].split("</script>")[0]
    assert re.search(r'"@type": "MusicGroup",\s*"name": "Berliner Philharmoniker"', json_ld)
    assert re.search(r'"@type": "Person",\s*"name": "Richard Tauber"', json_ld)
