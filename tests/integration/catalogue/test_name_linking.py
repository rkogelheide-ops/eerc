# Linking parsed credits to existing persons by name: recording context first,
# then a unique name in the whole catalogue (spec "Linking rule").

import pytest

from catalogue.name_linking import link_by_name
from tests.catalogue_helpers import World


@pytest.fixture
def world(catalogue_db):
    return World(catalogue_db)


def test_recording_3094_shape(world):
    gigli = world.person("Gigli, Beniamino", gnd="118694871")
    caniglia = world.person("Caniglia, Maria", gnd="132588366")
    puccini = world.person("Puccini, Giacomo", gnd="118596942")
    goehr = world.person("Goehr, Walter", gnd="11670313X")
    pseudo = world.person("Orchestra Conducted By Walter Goehr", discogs="185669")
    giacosa = world.person("Giacosa, Giuseppe", gnd="118717251")
    illica = world.person("Illica, Luigi", gnd="119533219")
    for p, name in ((giacosa, "Giacosa, Giuseppe"), (illica, "Illica, Luigi")):
        world.elsewhere(p, name, "lyricist")
    world.elsewhere(puccini, "Puccini, Giacomo", "composer")

    rec = world.recording()
    discogs = world.mention(rec, source="discogs")
    world.credit(discogs, "Benjamino Gigli", "vocal", gigli)
    world.credit(discogs, "Maria Caniglia", "vocal", caniglia)
    world.credit(discogs, "Giacomo Puccini", "composer", puccini)
    world.credit(discogs, "Orchestra Conducted By Walter Goehr", "ensemble", pseudo)
    slub = world.mention(rec, status="candidate", source="slub")
    world.credit(slub, "Goehr, Walter", "conductor", goehr)

    dnb = world.mention(rec)
    c_puccini = world.credit(dnb, "Puccini", "author")
    c_giacosa = world.credit(dnb, "Giacosa", "author")
    c_illica = world.credit(dnb, "Illica", "author")
    c_gigli = world.credit(dnb, "Beniamino Gigli", "vocal", term="tenor")
    c_caniglia = world.credit(dnb, "Maria Caniglia", "vocal", term="soprano")
    c_goehr = world.credit(dnb, "W. Goehr", "conductor", term="conductor")
    c_benjamino = world.credit(world.mention(rec), "Benjamino Gigli", "performer")

    counts = link_by_name(world.conn, {rec})

    assert world.link(c_puccini) == (puccini, "recording_context", "composer")
    assert world.link(c_giacosa) == (giacosa, "unique_name", "lyricist")
    assert world.link(c_illica) == (illica, "unique_name", "lyricist")
    assert world.link(c_gigli) == (gigli, "recording_context", "vocal")
    assert world.link(c_benjamino) == (gigli, "recording_context", "performer")
    assert world.link(c_caniglia) == (caniglia, "recording_context", "vocal")
    assert world.link(c_goehr) == (goehr, "recording_context", "conductor")
    assert counts == {"recording_context": 5, "unique_name": 2, "ensemble_members": 0, "changed": 7, "cleared": 0}


def test_contradicting_initial_unlinked(world):
    goehr = world.person("Goehr, Walter", gnd="11670313X")
    rec = world.recording()
    other = world.mention(rec, source="discogs")
    world.credit(other, "Walter Goehr", "conductor", goehr)
    world.credit(other, "Goehr", "conductor", goehr)   # a surname-only variant does not open the door
    dnb = world.mention(rec)
    wrong, right = world.credit(dnb, "R. Goehr", "conductor"), world.credit(dnb, "W. Goehr", "conductor")
    link_by_name(world.conn, {rec})
    assert world.link(wrong) == (None, None, "conductor")
    assert world.link(right) == (goehr, "recording_context", "conductor")


def test_two_same_surname_unlinked(world):
    rec = world.recording()
    other = world.mention(rec, source="discogs")
    world.credit(other, "Beniamino Gigli", "vocal", world.person("Gigli, Beniamino", gnd="118694871"))
    world.credit(other, "Rina Gigli", "vocal", world.person("Gigli, Rina", gnd="1"))
    credit = world.credit(world.mention(rec), "Gigli", "vocal")
    assert link_by_name(world.conn, {rec})["recording_context"] == 0
    assert world.link(credit) == (None, None, "vocal")


@pytest.mark.parametrize("other_status,own_status,linked", [
    ("confirmed", "confirmed", True), ("candidate", "confirmed", True),
    ("rejected", "confirmed", False), ("confirmed", "rejected", False), ("confirmed", "candidate", True),
])
def test_candidate_counts_rejected_not(world, other_status, own_status, linked):
    goehr = world.person("Goehr, Walter", gnd="11670313X")
    rec = world.recording()
    world.credit(world.mention(rec, status=other_status, source="slub"), "Goehr, Walter", "conductor", goehr)
    credit = world.credit(world.mention(rec, status=own_status), "Goehr", "conductor")
    link_by_name(world.conn, {rec})
    assert world.link(credit) == ((goehr, "recording_context", "conductor") if linked else (None, None, "conductor"))


def test_context_ignores_ensemble_only_and_author_needs_authoring(world):
    rec = world.recording()
    other = world.mention(rec, source="discogs")
    world.credit(other, "Kapelle Hans Huber", "ensemble", world.person("Huber, Hans", discogs="1"))
    world.elsewhere(world.person("Huber, Heinrich", gnd="2"), "Heinrich Huber", "conductor")  # global: ambiguous
    singer = world.person("Lehár, Franz", gnd="118571249")
    world.credit(other, "Franz Lehár", "vocal", singer)
    dnb = world.mention(rec)
    huber, lehar = world.credit(dnb, "H. Huber", "conductor"), world.credit(dnb, "Lehár", "author")
    link_by_name(world.conn, {rec})
    assert world.link(huber) == (None, None, "conductor")
    assert world.link(lehar) == (None, None, "author")


def test_global_full_name_needs_unique(world):
    first = world.person("Müller, Hans", gnd="1")
    world.elsewhere(first, "Hans Müller", "vocal")
    credit = world.credit(world.mention(None), "Hans Müller", "vocal")
    link_by_name(world.conn)
    assert world.link(credit) == (first, "unique_name", "vocal")

    world.elsewhere(world.person("Müller, Hans", gnd="2"), "Müller, Hans", "instrumental")
    counts = link_by_name(world.conn)
    assert world.link(credit) == (None, None, "vocal")
    assert counts["cleared"] == 1


def test_global_given_name_beats_surname_only_person(world):
    # Owner's decision V1: "Max Kuttner" -> Kuttner, Max although a Discogs "Kuttner" exists.
    max_kuttner = world.person("Kuttner, Max", gnd="134437470")
    world.elsewhere(max_kuttner, "Max Kuttner", "vocal")
    world.elsewhere(world.person("Kuttner", discogs="2"), "Kuttner", "composer")
    willy = world.person("Willy Breuer", discogs="3165250")
    world.elsewhere(willy, "Willy Breuer", "vocal")
    world.elsewhere(world.person("Willi Breuer", discogs="6558812"), "Willi Breuer", "vocal")
    dnb = world.mention(None)
    c_max, c_willy = world.credit(dnb, "Max Kuttner", "vocal"), world.credit(dnb, "Willy Breuer", "vocal")
    c_moritz = world.credit(dnb, "Moritz Kuttner", "vocal")
    link_by_name(world.conn)
    assert world.link(c_max) == (max_kuttner, "unique_name", "vocal")
    assert world.link(c_willy) == (willy, "unique_name", "vocal")
    assert world.link(c_moritz) == (None, None, "vocal")


def test_global_surname_only_needs_identity(world):
    # Owner's decision V2: surname-only authors link only to the one compatible
    # author with a GND or Wikidata ID; persons without one still compete.
    world.elsewhere(world.person("W. O. Ullmann", discogs="1"), "W. O. Ullmann", "composer")
    franz = world.person("Lehár, Franz", gnd="118571249")
    world.elsewhere(franz, "Franz Lehár", "composer")
    world.elsewhere(world.person("Lehar", discogs="2"), "Lehar", "composer")
    loewe = world.person("Loewe, Carl", wikidata="Q57266")
    world.elsewhere(loewe, "Carl Loewe", "composer")
    world.elsewhere(world.person("Loewe, Frederick", gnd="9"), "Frederick Loewe", "vocal")  # not an author
    dnb = world.mention(None)
    ullmann, lehar = world.credit(dnb, "von Ullmann", "author"), world.credit(dnb, "Lehar", "author")
    c_loewe, sung = world.credit(dnb, "Loewe", "author"), world.credit(dnb, "Loewe", "vocal")
    link_by_name(world.conn)
    assert world.link(ullmann) == (None, None, "author")
    assert world.link(lehar) == (None, None, "author")
    assert world.link(c_loewe) == (loewe, "unique_name", "composer")
    assert world.link(sung) == (None, None, "vocal")


def test_unreadable_credit_not_linked(world):
    crosby = world.person("Crosby, Bing", discogs="1")
    rec = world.recording()
    world.credit(world.mention(rec, source="discogs"), "Bing Crosby", "vocal", crosby)
    dnb = world.mention(rec)
    whole = world.credit(dnb, "Orchestra with Crosby", "performer")
    listed = world.credit(dnb, "Gigli, tenor, Crosby", "performer")
    link_by_name(world.conn)
    assert world.link(whole) == (None, None, "performer")
    assert world.link(listed) == (None, None, "performer")


def test_link_cleared_when_ambiguous(world):
    puccini = world.person("Puccini, Giacomo", gnd="118596942")
    rec = world.recording()
    world.credit(world.mention(rec, source="discogs"), "Giacomo Puccini", "composer", puccini)
    credit = world.credit(world.mention(rec), "Puccini", "author")
    assert link_by_name(world.conn, {rec}) == {"recording_context": 1, "unique_name": 0, "ensemble_members": 0, "changed": 1,
                                             "cleared": 0}
    assert world.link(credit) == (puccini, "recording_context", "composer")

    world.credit(world.mention(rec, source="discogs"), "Domenico Puccini", "composer",
                 world.person("Puccini, Domenico", gnd="2"))
    assert link_by_name(world.conn, {rec}) == {"recording_context": 0, "unique_name": 0, "ensemble_members": 0, "changed": 0,
                                             "cleared": 1}
    assert world.link(credit) == (None, None, "author")


def test_authority_links_untouched(world):
    goehr = world.person("Goehr, Walter", gnd="11670313X")
    rec = world.recording()
    linked = world.credit(world.mention(rec, source="discogs"), "R. Goehr", "conductor", goehr)
    hinted = world.credit(world.mention(rec), "Walter Goehr", "conductor", hints=["gnd:999"])
    link_by_name(world.conn)
    assert world.link(linked) == (goehr, "authority", "conductor")
    assert world.link(hinted) == (None, None, "conductor")


def test_scope_limits_the_run(world):
    goehr = world.person("Goehr, Walter", gnd="11670313X")
    rec, other = world.recording(), world.recording()
    for r in (rec, other):
        world.credit(world.mention(r, source="discogs"), "Walter Goehr", "conductor", goehr)
    inside, outside = (world.credit(world.mention(r), "Goehr", "conductor") for r in (rec, other))
    link_by_name(world.conn, {rec})
    assert world.link(inside)[1] == "recording_context"
    assert world.link(outside)[1] is None


def test_scope_by_source_record_reaches_mentions_without_a_recording(world):
    goehr = world.person("Goehr, Walter", gnd="11670313X")
    inside, outside = (world.credit(world.mention(None), "Walter Goehr", "conductor") for _ in range(2))
    record = world.conn.execute("select source_record_id from mention where id = %s", (inside[0],)).fetchone()
    assert link_by_name(world.conn, set(), {record["source_record_id"]})["unique_name"] == 1
    assert world.link(inside)[:2] == (goehr, "unique_name")
    assert world.link(outside)[1] is None


def test_abbreviated_given_names(world):
    franz = world.person("Hiller", discogs="1")
    world.elsewhere(franz, "F. Hiller", "composer")
    world.elsewhere(franz, "Franz Hiller", "composer")
    ferdinand = world.person("Hiller, Ferdinand", gnd="118704931")
    world.elsewhere(ferdinand, "Ferdinand Hiller", "conductor")
    horst = world.person("Hoffmann, Horst", gnd="2")
    world.elsewhere(horst, "H. Hoffmann", "vocal")
    hermann = world.person("Hoffmann, Hermann", gnd="3")
    world.elsewhere(hermann, "Hermann Hoffmann", "vocal")
    world.elsewhere(world.person("Otto", discogs="4"), "J. Otto", "composer")
    world.person("Otto, Julius", gnd="104141786")
    world.person("Duane Bass", discogs="5")
    world.person("Joyce, Archibald", gnd="6")
    dnb = world.mention(None)
    credits = {name: world.credit(dnb, name, "performer")
               for name in ("Ferd. Hiller", "Herm. Hoffmann", "Jul. Otto", "Deutsch. Bass", "Arr. Joyce")}
    link_by_name(world.conn)
    assert world.link(credits["Ferd. Hiller"])[0] == ferdinand
    assert world.link(credits["Herm. Hoffmann"])[0] == hermann
    assert world.link(credits["Jul. Otto"])[0] is None   # "J." and "Julius" both fit
    assert world.link(credits["Deutsch. Bass"])[0] is None
    assert world.link(credits["Arr. Joyce"])[0] is None


@pytest.mark.parametrize("persons,expected", [
    # only the father known: "Jr." does not link to him, the plain name does
    ({"father"}, {"Johann Strauss Jr.": None, "Johann Strauss": "father"}),
    # only the son known (with his suffix): both forms link to him
    ({"son"}, {"Johann Strauss Jr.": "son", "Johann Strauss": "son"}),
    # both known: the plain name is ambiguous, the suffix decides
    ({"father", "son"}, {"Johann Strauss Jr.": "son", "Johann Strauss": None}),
])
def test_generational_suffix(world, persons, expected):
    ids = {}
    if "father" in persons:
        ids["father"] = world.person("Strauss, Johann", gnd="118618997")
    if "son" in persons:
        ids["son"] = world.person("Strauss, Johann, Jr.", gnd="118618954")
        world.elsewhere(ids["son"], "Johann Strauss Jr.", "composer")
    dnb = world.mention(None)
    credits = {name: world.credit(dnb, name, "performer") for name in expected}
    link_by_name(world.conn)
    for name, who in expected.items():
        assert world.link(credits[name])[0] == (ids[who] if who else None), name


@pytest.mark.parametrize("times,linked", [(1, False), (2, True)])
def test_stray_variant_with_other_surname_needs_two_credits(world, times, linked):
    morena = world.person("Morena, Camillo", gnd="141536683")
    for _ in range(times):
        world.elsewhere(morena, "Ernest Tompa", "composer")
    credit = world.credit(world.mention(None), "Ernest Tompa", "performer")
    link_by_name(world.conn)
    assert world.link(credit)[0] == (morena if linked else None)


def test_weak_given_name_needs_identity_and_role(world):
    # Ruling (fix round 1): an initial or abbreviation links catalogue-wide only to a
    # person with a GND or Wikidata ID known in the credit's kind of role.
    world.elsewhere(world.person("Hermine Hoffmann", discogs="1"), "Hermine Hoffmann", "vocal")
    goehr = world.person("Goehr, Walter", gnd="11670313X")
    world.elsewhere(goehr, "Walter Goehr", "conductor")
    weill = world.person("Weill, Kurt", gnd="118630075")
    world.elsewhere(weill, "Kurt Weill", "vocal")
    dnb = world.mention(None)
    hermine, w_goehr = world.credit(dnb, "Herm. Hoffmann", "performer"), world.credit(dnb, "W. Goehr", "conductor")
    k_weill, kurt_weill = world.credit(dnb, "K. Weill", "author"), world.credit(dnb, "Kurt Weill", "author")
    link_by_name(world.conn)
    assert world.link(hermine) == (None, None, "performer")
    assert world.link(w_goehr) == (goehr, "unique_name", "conductor")
    assert world.link(k_weill) == (None, None, "author")
    assert world.link(kurt_weill)[:2] == (weill, "unique_name")   # full given names are unaffected


def test_title_in_a_variant_is_no_given_name(world):
    abendroth = world.person("Abendroth, Hermann", gnd="118500163")
    world.elsewhere(abendroth, "Generalmusikdirektor Abendroth", "conductor")
    world.elsewhere(abendroth, "Hermann Abendroth", "conductor")
    credit = world.credit(world.mention(None), "G. Abendroth", "conductor")
    link_by_name(world.conn)
    assert world.link(credit) == (None, None, "conductor")


def test_weak_performing_credit_needs_more_than_an_ensemble_role(world):
    huber = world.person("Huber, Hans", gnd="1")
    world.elsewhere(huber, "Hans Huber", "ensemble")
    credit = world.credit(world.mention(None), "H. Huber", "conductor")
    link_by_name(world.conn)
    assert world.link(credit) == (None, None, "conductor")
    world.elsewhere(huber, "Hans Huber", "conductor")
    link_by_name(world.conn)
    assert world.link(credit) == (huber, "unique_name", "conductor")


def test_second_run_writes_nothing(world):
    puccini = world.person("Puccini, Giacomo", gnd="118596942")
    goehr = world.person("Goehr, Walter", gnd="11670313X")
    world.elsewhere(goehr, "Walter Goehr", "conductor")
    rec = world.recording()
    world.credit(world.mention(rec, source="discogs"), "Giacomo Puccini", "composer", puccini)
    dnb = world.mention(rec)
    world.credit(dnb, "Puccini", "author")
    world.credit(dnb, "Walter Goehr", "conductor")
    world.credit(dnb, "Nobody Known", "vocal")
    assert link_by_name(world.conn) == {"recording_context": 1, "unique_name": 1, "ensemble_members": 0, "changed": 2,
                                               "cleared": 0}
    versions = world.conn.execute("select mention_id, position, xmin::text from mention_person order by 1, 2").fetchall()
    # The links still hold: counted, but no row is written again.
    assert link_by_name(world.conn) == {"recording_context": 1, "unique_name": 1, "ensemble_members": 0, "changed": 0,
                                               "cleared": 0}
    assert world.conn.execute("select mention_id, position, xmin::text from mention_person"
                              " order by 1, 2").fetchall() == versions


def test_changed_link_is_rewritten(world):
    goehr = world.person("Goehr, Walter", gnd="11670313X")
    world.elsewhere(goehr, "Walter Goehr", "conductor")
    credit = world.credit(world.mention(None), "Walter Goehr", "conductor")
    link_by_name(world.conn)
    world.conn.execute("update mention_person set person_id = %s, link_method = 'recording_context'"
                       " where (mention_id, position) = (%s, %s)", (world.person("Goehr, Other"), *credit))
    assert link_by_name(world.conn)["changed"] == 1
    assert world.link(credit) == (goehr, "unique_name", "conductor")


def _ensemble(world, name, discogs):
    entry = world.person(name, discogs=discogs)
    world.conn.execute("update person set kind = 'ensemble' where id = %s", (entry,))
    return entry


def test_ensemble_credit_links_to_the_one_entry(world):
    entry = _ensemble(world, "Kapelle Eugen Jahn", "e1")
    credit = world.credit(world.mention(world.recording()), "Kapelle Eugen Jahn", "ensemble")
    link_by_name(world.conn)
    assert world.link(credit) == (entry, "unique_name", "ensemble")


def test_ensemble_credit_with_two_entries_stays_unlinked(world):
    _ensemble(world, "Kapelle Eugen Jahn", "e1")
    _ensemble(world, "Kapelle Eugen Jahn", "e2")
    credit = world.credit(world.mention(world.recording()), "Kapelle Eugen Jahn", "ensemble")
    link_by_name(world.conn)
    assert world.link(credit) == (None, None, "ensemble")


def test_ensemble_credit_with_two_entries_linked_by_the_recording(world):
    _ensemble(world, "Kapelle Eugen Jahn", "e1")
    second = _ensemble(world, "Kapelle Eugen Jahn", "e2")
    rec = world.recording()
    world.credit(world.mention(rec, source="discogs"), "Kapelle Eugen Jahn", "ensemble", second)
    credit = world.credit(world.mention(rec), "Kapelle Eugen Jahn", "ensemble")
    link_by_name(world.conn)
    assert world.link(credit) == (second, "recording_context", "ensemble")


def test_ensemble_link_cleared_when_a_second_entry_appears(world):
    entry = _ensemble(world, "Kapelle Eugen Jahn", "e1")
    credit = world.credit(world.mention(world.recording()), "Kapelle Eugen Jahn", "ensemble")
    link_by_name(world.conn)
    assert world.link(credit) == (entry, "unique_name", "ensemble")
    _ensemble(world, "Kapelle Eugen Jahn", "e2")
    assert link_by_name(world.conn)["cleared"] == 1
    assert world.link(credit) == (None, None, "ensemble")


def test_members_credit_links_with_its_own_method(world):
    entry = _ensemble(world, "Kapelle Eugen Jahn", "e1")
    credit = world.credit(world.mention(world.recording()), "Mitglieder der Kapelle Eugen Jahn", "ensemble")
    link_by_name(world.conn)
    assert world.link(credit) == (entry, "ensemble_members", "ensemble")


def test_ensemble_credit_never_links_to_a_person(world):
    world.person("Michailow", gnd="1")
    credit = world.credit(world.mention(world.recording()), "Orchester Michailow", "ensemble")
    link_by_name(world.conn)
    assert world.link(credit) == (None, None, "ensemble")


def test_person_credit_with_ensemble_name_stays_out(world):
    _ensemble(world, "Paul Weston And His Orchestra", "e1")
    credit = world.credit(world.mention(world.recording()), "Paul Weston And His Orchestra", "performer")
    link_by_name(world.conn)
    assert world.link(credit) == (None, None, "performer")


def test_ensemble_authority_link_untouched(world):
    entry = _ensemble(world, "Kapelle Eugen Jahn", "e1")
    credit = world.credit(world.mention(world.recording(), source="discogs"), "Kapelle Eugen Jahn", "ensemble", entry)
    link_by_name(world.conn)
    assert world.link(credit) == (entry, "authority", "ensemble")


def test_second_run_writes_nothing_with_ensembles(world):
    _ensemble(world, "Kapelle Eugen Jahn", "e1")
    rec = world.recording()
    dnb = world.mention(rec)
    world.credit(dnb, "Kapelle Eugen Jahn", "ensemble")
    world.credit(dnb, "Mitglieder der Kapelle Eugen Jahn", "ensemble")
    first = link_by_name(world.conn)
    assert first["changed"] == 2
    second = link_by_name(world.conn)
    assert (second["changed"], second["cleared"]) == (0, 0)
