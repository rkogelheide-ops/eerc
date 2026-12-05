# Recording detail page: content, redirects, labelling, escaping.

import re

from tests.catalogue_web_data import add_person, add_statement, disc_of, load_fixtures, person_id, recording_of_dnb


def test_recording_page_shows_sources_and_copy(web, catalogue_db):
    load_fixtures(catalogue_db)
    rid = recording_of_dnb(catalogue_db, "380749696")
    html = web.get(f"/de/recording/{rid}").get_data(as_text=True)
    assert "Tauber, Richard" in html and "Titelabgleich" in html
    assert 'class="listen"' in html and '"@type": "MusicRecording"' in html


def test_source_table_shows_title_check_and_matrix_reading(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="a", title="Vier Worte", matrix_uncertain=True,
                           link_status="candidate", link_method="matrix_uncertain")
    add_statement(catalogue_db, source="discogs", external_id="b", title="Vier Worte")
    add_statement(catalogue_db, source="discogs", external_id="c", title="Ave Maria")
    add_statement(catalogue_db, source="discogs", external_id="d", title="Lied", link_method="manual")
    html = web.get(f"/de/recording/{rid}").get_data(as_text=True)
    head = html.split('class="card__head"')[1].split("<h1")[0]
    assert "mx--uncertain" not in head          # the manual "d" is the anchor, read safely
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
    head = html.split('class="card__head"')[1].split("<h1")[0]
    assert "mx--uncertain" in head and "pill" not in head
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
    assert 'id="h-listen"' not in web.get(f"/en/recording/{rid}").get_data(as_text=True)
    disc = disc_of(catalogue_db, "discogs", "d")
    sources = web.get(f"/en/disc/{disc}").get_data(as_text=True).split('id="h-sources"', 1)[1]
    assert "None known (discography, not a collection)" in sources.split("</section>", 1)[0]


def test_performers_deduplicated_authority_links_only_in_json_ld(web, catalogue_db):
    # Authority links are shown once on the person page, not after every credit;
    # the recording's JSON-LD still names them (sameAs).
    pid = add_person(catalogue_db, "Tauber, Richard", gnd="118620967", wikidata="Q77213", name_source="gnd")
    credits = (("Richard Tauber", "Interpret, Tenor", pid),)
    rid, _ = add_statement(catalogue_db, external_id="a", credits=credits)
    add_statement(catalogue_db, source="discogs", external_id="b", link_status="candidate", credits=credits)
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    performers = html.split('id="performers"')[1].split("</section>")[0]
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
    assert f'href="/en/recording/{b}"' in issued and 'lang="zxx">Be 2' in issued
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


def _lists(html: str) -> dict[str, str]:
    """The credit lists of the page by section id (performers, composer)."""
    return {"performers": html.split('id="h-performers"')[1].split("</section>")[0],
            "composer": html.split('id="h-composer"')[1].split("</section>")[0] if 'id="h-composer"' in html else ""}


def test_recording_person_once_with_term(web, catalogue_db):
    gigli = add_person(catalogue_db, "Gigli, Beniamino")
    rid, _ = add_statement(catalogue_db, source="slub", external_id="s", credits=(
        ("Gigli, Beniamino", "Interpret, Tenor", gigli, "vocal", "tenor"),))
    add_statement(catalogue_db, source="bnf", external_id="b", credits=(
        ("Gigli, Beniamino", "721", gigli, "vocal", None),))
    add_statement(catalogue_db, source="dnb", external_id="d", credits=(
        ("Beniamino Gigli", None, gigli, "vocal", "tenor", "Beniamino Gigli, tenor"),))
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    section = _lists(html)["performers"]
    assert section.count('class="main"') == 1
    assert ">Tenor</span> · slub, bnf, dnb" in section


def test_conflicting_terms_both_shown(web, catalogue_db):
    pid = add_person(catalogue_db, "Singer, A")
    rid, _ = add_statement(catalogue_db, source="slub", external_id="s", credits=(
        ("Singer, A", "Tenor", pid, "vocal", "tenor"),))
    add_statement(catalogue_db, source="dnb", external_id="d", credits=(
        ("A. Singer", None, pid, "vocal", "baritone"),))
    section = _lists(web.get(f"/en/recording/{rid}").get_data(as_text=True))["performers"]
    assert ">Tenor, Baritone</span>" in section


def test_author_in_composer_section(web, catalogue_db):
    pid = add_person(catalogue_db, "Glazer, Tibor")
    rid, _ = add_statement(catalogue_db, source="discogs", external_id="g", credits=(
        ("Glazer", "Written By", pid, "author", None),))
    lists = _lists(web.get(f"/en/recording/{rid}").get_data(as_text=True))
    assert "Glazer" in lists["composer"]
    assert "Glazer" not in lists["performers"]


def test_raw_roles_in_title_attribute(web, catalogue_db):
    pid = add_person(catalogue_db, "Gigli, Beniamino")
    rid, _ = add_statement(catalogue_db, source="dnb", external_id="d", credits=(
        ("Beniamino Gigli", "Interpret, Tenor", pid, "vocal", "tenor", "Beniamino Gigli, tenor. Maria Caniglia, soprano"),))
    section = _lists(web.get(f"/en/recording/{rid}").get_data(as_text=True))["performers"]
    assert 'title="Interpret, Tenor · Beniamino Gigli, tenor. Maria Caniglia, soprano"' in section


def test_unlinked_names_merge_on_name_key_and_generic_label_is_dropped(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, source="dnb", external_id="d", credits=(
        ("Gigli, Beniamino", "Interpret", None, "vocal", None),
        ("Beniamino Gigli", None, None, "vocal", "tenor"),
        ("Orchestra X", None, None, "performer", None)))
    section = _lists(web.get(f"/en/recording/{rid}").get_data(as_text=True))["performers"]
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
    lists = _lists(html)
    assert f'href="/en/person/{cleva}">Fausto Cleva</a>' in lists["performers"]
    assert "Cleva, Fausto" not in html
    # Unlinked names stay as the source credits them.
    assert "Breuer, Franz Josef" in lists["performers"]
    assert f'href="/en/person/{verdi}">Giuseppe Verdi</a>' in lists["composer"]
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
    performers = _lists(html)["performers"]
    for name in ("Joe Mares, Jr.", "Orchester Des Deutschen Opernhauses, Berlin",
                 "Les Baxter, His Chorus and Orchestra"):
        assert f">{name}</a>" in performers
    assert '"name": "Joe Mares, Jr."' in html and "Joe Mares, Jr., Song" in html
    assert "Jr. Joe Mares" not in html and "Berlin Orchester" not in html


GALLICA = {"institution": "BnF", "rism_siglum": "F-Pn", "shelfmark": "SD 1", "digitised": True,
           "listen_url": "https://gallica.example/1"}


def test_recording_header_has_no_catalogue_numbers(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="h", catalog_no="O-1234")
    catalogue_db.execute("update mention set take = 2"); catalogue_db.commit()
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    head = html.split('class="card__head"', 1)[1].split("</div>", 1)[0]
    assert "Cat. no." not in head and "O-1234" not in head and "Take" in head


def test_catalogue_numbers_in_issued_on(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="i", catalog_no="O-1234")
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    issued = html.split('id="h-issued"', 1)[1].split("</section>", 1)[0]
    assert "O-1234" in issued and f'href="/en/disc/{disc_of(catalogue_db, "dnb", "i")}"' in issued


def test_no_preserved_section_but_listen_line(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, source="bnf", external_id="l", copy=GALLICA)
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    assert 'id="h-preserved"' not in html
    listen = html.split('id="h-listen"', 1)[1].split("</section>", 1)[0]
    assert 'href="https://gallica.example/1"' in listen
    assert f'href="/en/disc/{disc_of(catalogue_db, "bnf", "l")}"' in listen


def test_listen_line_without_disc_keeps_link(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, source="bnf", external_id="n", copy=GALLICA)
    catalogue_db.execute("update source_record set disc_id = null"); catalogue_db.commit()
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    assert 'href="https://gallica.example/1"' in html.split('id="h-listen"', 1)[1].split("</section>", 1)[0]


def test_source_comparison_heading(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="sc")
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    assert '<h2 id="h-sources">What each source says</h2>' in html


def test_listen_lines_name_their_record(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, source="bnf", external_id="l1", label="Odeon", catalog_no="O-1",
                           copy=GALLICA)
    add_statement(catalogue_db, source="bnf", external_id="l2", label="Parlophon", catalog_no="P-2",
                  copy={**GALLICA, "shelfmark": "SD 2", "listen_url": "https://gallica.example/2"})
    listen = web.get(f"/en/recording/{rid}").get_data(as_text=True).split('id="h-listen"', 1)[1].split("</section>", 1)[0]
    assert "on Odeon O-1" in listen and "on Parlophon P-2" in listen
    de = web.get(f"/de/recording/{rid}").get_data(as_text=True).split('id="h-listen"', 1)[1].split("</section>", 1)[0]
    assert "auf Odeon O-1" in de
