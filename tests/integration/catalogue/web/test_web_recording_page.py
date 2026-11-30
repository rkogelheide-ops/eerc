# Recording detail page: content, redirects, labelling, escaping.

import re

from tests.catalogue_web_data import add_person, add_statement, load_fixtures, person_id, recording_of_dnb


def test_recording_page_shows_sources_and_copy(web, catalogue_db):
    load_fixtures(catalogue_db)
    rid = recording_of_dnb(catalogue_db, "380749696")
    html = web.get(f"/de/recording/{rid}").get_data(as_text=True)
    assert "Tauber, Richard" in html and "D-Dl" in html and "Titelabgleich" in html
    assert 'class="listen"' in html and '"@type": "MusicRecording"' in html


def test_source_table_shows_title_check_and_matrix_reading(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="a", title="Vier Worte", matrix_uncertain=True,
                           link_status="candidate", link_method="matrix_uncertain")
    add_statement(catalogue_db, source="discogs", external_id="b", title="Vier Worte")
    add_statement(catalogue_db, source="discogs", external_id="c", title="Ave Maria")
    add_statement(catalogue_db, source="discogs", external_id="d", title="Lied", link_method="manual")
    html = web.get(f"/de/recording/{rid}").get_data(as_text=True)
    head = html.split('class="card__head"')[1].split("</p>")[0]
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
    head = html.split('class="card__head"')[1].split("</p>")[0]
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
    entry = web.get("/en/entry/dnb/lnk").get_data(as_text=True)
    assert f'href="/en/person/{pid}"' in entry


def test_citation_uses_neutral_url(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="a")
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    assert f"http://localhost/recording/{rid} (accessed " in html


def test_markup_in_title_is_escaped(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="x", title='</script><script>alert(1)</script> & "q"')
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    assert "<script>alert(1)" not in html and "</script><script>" not in html


def test_no_copy_note_for_discogs_only(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, source="discogs", external_id="d", link_status="candidate")
    assert "no copy in a public collection found" in web.get(f"/en/recording/{rid}").get_data(as_text=True)
    assert "kein Exemplar in einer öffentlichen Sammlung gefunden" in web.get(
        f"/de/recording/{rid}").get_data(as_text=True)


def test_performers_deduplicated_with_authority_links(web, catalogue_db):
    pid = add_person(catalogue_db, "Tauber, Richard", gnd="118620967", wikidata="Q77213")
    credits = (("Richard Tauber", "Interpret, Tenor", pid),)
    rid, _ = add_statement(catalogue_db, external_id="a", credits=credits)
    add_statement(catalogue_db, source="discogs", external_id="b", link_status="candidate", credits=credits)
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    assert html.count("Tauber, Richard") >= 1
    performers = html.split('id="performers"')[1].split("</section>")[0]
    assert performers.count("Tauber, Richard") == 1
    assert "https://d-nb.info/gnd/118620967" in html
    assert "https://www.wikidata.org/wiki/Q77213" in html


def test_couplings_and_see_also(web, catalogue_db):
    a, _ = add_statement(catalogue_db, external_id="x", matrix_raw="Be 1", recording_key="lindstrom|BE|1|")
    b, _ = add_statement(catalogue_db, external_id="x", matrix_raw="Be 2", recording_key="lindstrom|BE|2|")
    c, _ = add_statement(catalogue_db, external_id="s", matrix_raw="Be 3", recording_key="lindstrom|BE|3|")
    catalogue_db.execute("insert into recording_split (from_id, to_id) values (%s, %s)", (a, c))
    catalogue_db.commit()
    html = web.get(f"/en/recording/{a}").get_data(as_text=True)
    assert f"/en/recording/{b}" in html and f"/en/recording/{c}" in html
    assert 'lang="zxx">Be 2' in html


def test_matrix_key_and_json_ld_url(web, catalogue_db):
    rid, _ = add_statement(catalogue_db, external_id="a")
    html = web.get(f"/en/recording/{rid}").get_data(as_text=True)
    assert "lindstrom|BE|7123|" in html
    assert re.search(r'"url": "http://localhost/recording/%d"' % rid, html)
