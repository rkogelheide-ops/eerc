# Discogs importer (releases of the Discogs monthly dump, re-extracted with IDs).

from catalogue.importers import discogs
from catalogue.importers.discogs import side_of, side_token
from catalogue.importers.model import PersonCredit
from tests.catalogue_helpers import pick


def fixture(external_id):
    return pick(discogs, external_id)


def test_side_of():
    assert side_of("Label side A") == ("A", "label")
    assert side_of("B side runout") == ("B", "runout")
    assert side_of("Side A") == ("A", "other")
    assert side_of("A") == ("A", "other")
    assert side_of("Label B") == ("B", "label")
    assert side_of("Etched Side 2") == ("2", "runout")
    assert side_of("") == (None, "other") and side_of(None) == (None, "other")


def test_king_release_one_mention_per_side():
    a, b = discogs.derive(fixture("372679"))
    assert (a.side, a.matrix_raw, a.matrix_variants) == ("A", "King.9007", ["K 9007-1-MA"])
    assert (b.side, b.title) == ("B", "Sleep = Sommeil")
    assert a.title == "Flamingo" and a.catalog_no == "V. 3137" and a.date_text == "1952"
    assert (a.year_from, a.year_to) == (1952, 1952)
    assert a.label == "Vogue Productions"
    assert a.catalog_url == "https://www.discogs.com/release/372679"
    assert a.copies == []
    assert PersonCredit("Earl Bostic His Alto Sax And His Orchestra", None, ["discogs:446642"]) == a.persons[0]
    assert any(p.authority_hints == ["discogs:706619"] for p in a.persons)       # side A writer
    assert not any(p.authority_hints == ["discogs:799078"] for p in a.persons)   # side B writer


def test_researched_runout_value_is_preferred():
    release = {"id": "1", "title": "T", "labels": [{"name": "Columbia", "catno": "DB 1"}], "released": None,
               "artists": [], "extraartists": [], "tracks": [],
               "identifiers": [{"type": "Matrix / Runout", "desc": "Label side A", "value": "CA 1234"},
                               {"type": "Matrix / Runout", "desc": "Runout side A", "value": "CA 1234-2"}]}
    [m] = discogs.derive(release)
    assert (m.matrix_raw, m.matrix_variants) == ("CA 1234-2", ["CA 1234"])


def test_values_without_side_follow_the_track_sides():
    ms = discogs.derive(fixture("772209"))    # two values, tracks A and B: assigned in order, a guess
    assert [(m.side, m.matrix_raw, m.side_uncertain) for m in ms] == [("A", "MSD 1644", True), ("B", "MSD 1645", True)]
    assert ms[0].title != "Why Baby Why / I'm Just Waiting For You"


def test_release_without_identifiers_gives_one_empty_mention():
    release = {"id": "2", "title": "T", "labels": [], "identifiers": [], "tracks": []}
    [m] = discogs.derive(release)
    assert (m.matrix_raw, m.label, m.catalog_no) == ("", None, None)


def test_repeated_value_gives_one_mention():
    # The database allows one mention per record and raw value.
    release = {"id": "3", "title": "T", "labels": [], "tracks": [],
               "identifiers": [{"type": "Matrix / Runout", "desc": "", "value": "X 1"},
                               {"type": "Matrix / Runout", "desc": "", "value": "X 1"}]}
    assert [m.matrix_raw for m in discogs.derive(release)] == ["X 1"]


def test_track_side_token_must_end():
    from catalogue.importers.discogs import _on_side
    assert _on_side("A1", "A") and _on_side("a", "A") and _on_side("A-2", "A")
    assert not _on_side("AA1", "A")      # double-A side is not side A
    assert _on_side("1", "1") and _on_side("1-2", "1")
    assert not _on_side("10", "1") and not _on_side("11", "1")
    assert not _on_side("B1", "A")


def test_free_text_authors_split():
    def credits(name, id_):
        return discogs._credits([{"name": name, "role": "Written By", "id": id_}])

    two = credits("Glazer - Alstone", 0)
    assert [c.name_as_credited for c in two] == ["Glazer", "Alstone"]
    assert all(c.source_text == "Glazer - Alstone" and c.authority_hints == []
               and c.role == "Written By" for c in two)
    three = credits("Fowler-Freeman-Stone", 0)
    assert [c.name_as_credited for c in three] == ["Fowler", "Freeman", "Stone"]
    one = credits("Jean-Pierre Rampal", 5)
    assert [c.name_as_credited for c in one] == ["Jean-Pierre Rampal"]
    assert one[0].authority_hints == ["discogs:5"]
    # Not an authoring role: never split.
    perf = discogs._credits([{"name": "Glazer - Alstone", "role": "Vocals"}])
    assert len(perf) == 1


def test_record_title_is_the_release_title():
    payload = fixture("372679")
    assert discogs.record_title(payload) == payload["title"]
    assert discogs.record_title(payload) != discogs.derive(payload)[0].title   # first track


def test_issues_are_all_labels_with_their_ids():
    from catalogue.importers.model import IssueData
    payload = dict(fixture("372679"))
    payload["labels"] = payload["labels"] + [{"id": "1", "name": "Co-Label", "catno": "CL 1"}]
    assert discogs.issues(payload) == [IssueData("Vogue Productions", "V. 3137", discogs_label_id=33633),
                                       IssueData("Co-Label", "CL 1", discogs_label_id=1)]


def test_side_of_more_forms():
    assert side_of("Runout side-A")[0] == "A"
    assert side_of("A label")[0] == "A"
    assert side_of("Etching A")[0] == "A"
    assert side_of("A stamped")[0] == "A"
    assert side_of("Stamped Runout B")[0] == "B"
    assert side_of("Runout A")[0] == "A"
    assert side_of("Stamped Runout A (under label)")[0] == "A"
    assert side_of("Α-side label")[0] == "A"            # Greek Alpha
    assert side_of("В")[0] == "B"                       # Cyrillic Ve looks like B
    assert side_of("Side В runout - stamped")[0] == "B"
    assert side_of("F label")[0] == "F"
    assert side_of("Stamped Runout E")[0] == "E"


def test_side_of_words_without_side():
    for desc in ("Etched", "Runout", "Stamped", "Label", "Matrix", "Runout (variant 2)"):
        assert side_of(desc)[0] is None, desc


def test_side_of_kind_unchanged():
    assert side_of("Runout A") == ("A", "runout")
    assert side_of("A label") == ("A", "label")


def test_side_token():
    assert [side_token(p) for p in ("A1", "AA", "b2", "2", "10", "", "1-2")] == ["A", "AA", "B", "2", "10", None, "1"]


def release(identifiers, tracks, qty=1):
    return {"id": 1, "title": "A / B", "labels": [], "artists": [], "extraartists": [],
            "identifiers": identifiers, "tracks": tracks, "formats": [{"qty": str(qty)}]}


def track(pos, title, writer=None):
    extra = [{"name": writer, "role": "Written-By", "id": 9}] if writer else []
    return {"position": pos, "title": title, "extraartists": extra}


def test_no_matrix_splits_by_tracks():
    a, b = discogs.derive(release([], [track("A", "Divoké Husy", "Josef Tichý"),
                                       track("B", "Snubní Prstýnek", "Jaromír Vejvoda")]))
    assert (a.side, a.matrix_raw, a.title, a.side_uncertain) == ("A", "", "Divoké Husy", False)
    assert (b.side, b.title) == ("B", "Snubní Prstýnek")
    assert [p.name_as_credited for p in a.persons] == ["Josef Tichý"]
    assert [p.name_as_credited for p in b.persons] == ["Jaromír Vejvoda"]


def test_sideless_values_assigned_in_order():
    ids = [{"type": "Matrix / Runout", "desc": "", "value": "CL 8231"},
           {"type": "Matrix / Runout", "value": "CL 8233"}]
    a, b = discogs.derive(release(ids, [track("A", "One"), track("B", "Two")]))
    assert (a.side, a.matrix_raw, a.title, a.side_uncertain) == ("A", "CL 8231", "One", True)
    assert (b.side, b.matrix_raw, b.title, b.side_uncertain) == ("B", "CL 8233", "Two", True)


def test_sideless_values_count_mismatch_stays_as_today():
    ids = [{"type": "Matrix / Runout", "value": v} for v in ("X 1", "X 2", "X 3")]
    ms = discogs.derive(release(ids, [track("A", "One"), track("B", "Two")]))
    assert [(m.side, m.title) for m in ms] == [(None, "A / B")] * 3


def test_duplicate_sideless_values_stay_as_today():
    # [X, X] on sides A, B: assigning in order and then deduplicating by raw would drop side B
    ids = [{"type": "Matrix / Runout", "value": "X 1"}, {"type": "Matrix / Runout", "value": "X 1"}]
    ms = discogs.derive(release(ids, [track("A", "One"), track("B", "Two")]))
    assert [(m.side, m.matrix_raw, m.title, m.side_uncertain) for m in ms] == [(None, "X 1", "A / B", False)]


def test_missing_side_gets_empty_matrix_mention():
    ids = [{"type": "Matrix / Runout", "desc": "Runout A", "value": "M 1"}]
    a, b = discogs.derive(release(ids, [track("A", "One"), track("B", "Two", "W")]))
    assert (a.side, a.matrix_raw) == ("A", "M 1")
    assert (b.side, b.matrix_raw, b.title, b.side_uncertain) == ("B", "", "Two", False)


def test_album_sides_from_tracks():
    ms = discogs.derive(release([], [track(p, p) for p in "ABCD"], qty=2))
    assert [m.side for m in ms] == ["A", "B", "C", "D"]


def test_guard_keeps_numbered_tracks_unsplit():
    ms = discogs.derive(release([], [track(p, p) for p in "1234"], qty=1))
    assert [(m.side, m.title) for m in ms] == [(None, "A / B")]


def test_single_side_and_no_positions_stay_one_mention():
    assert len(discogs.derive(release([], [track("A1", "x"), track("A2", "y")]))) == 1
    assert len(discogs.derive(release([], [track("", "x"), track("", "y")]))) == 1


def test_track_sides_ignores_unparsable_positions_and_bad_qty():
    p = release([], [track("A1", "x"), track("", "y"), track("B", "z"), track("A2", "w")])
    assert discogs.track_sides(p) == ["A", "B"]
    p["formats"] = [{"qty": "x"}, {"qty": None}]
    assert len(discogs.derive(p)) == 2


def test_side_of_ordinary_words_are_not_sides():
    for desc in ("No matrix", "Etched in", "Stamped on"):
        assert side_of(desc)[0] is None, desc


def test_identifier_sides_in_other_notation_add_no_empty_mentions():
    def ids(a, b):
        return [{"type": "Matrix / Runout", "desc": f"Side {a}", "value": "M1"},
                {"type": "Matrix / Runout", "desc": f"Side {b}", "value": "M2"}]
    ms = discogs.derive(release(ids("A", "B"), [track("1", "x"), track("2", "y")]))
    assert [(m.side, m.matrix_raw) for m in ms] == [("A", "M1"), ("B", "M2")]
    ms = discogs.derive(release(ids("1", "2"), [track("A", "x"), track("B", "y")]))
    assert [(m.side, m.side_raw, m.matrix_raw) for m in ms] == [("A", "1", "M1"), ("B", "2", "M2")]


def test_digits_become_letters():
    sides = {(m.side, m.side_raw) for m in discogs.derive(fixture("3481905"))}
    assert sides == {("A", "1"), ("B", "2")}


def test_letters_keep_their_token_as_side_raw():
    assert {(m.side, m.side_raw) for m in discogs.derive(fixture("372679"))} == {("A", "A"), ("B", "B")}


def test_double_a_is_side_b():
    ms = discogs.derive(fixture("3042856"))
    assert {(m.side, m.side_raw) for m in ms} == {("A", "A"), ("B", "AA")}


def test_double_a_alone_stays_raw():
    ids = [{"type": "Matrix / Runout", "desc": "Label AA", "value": "M 1"}]
    [m] = discogs.derive(release(ids, [track("AA", "x")]))
    assert (m.side, m.side_raw) == ("AA", "AA")


def test_both_sides_is_no_side():
    assert discogs.side_of("Runout both sides")[0] is None
    assert discogs.side_of("Sides A & B label")[0] is None
    assert "S" not in {m.side for m in discogs.derive(fixture("9097149"))}


def test_album_sides_stay_raw():
    ms = discogs.derive(fixture("1944476"))
    assert {"C", "D"} <= {m.side for m in ms}
    assert all(m.side == m.side_raw for m in ms)


def test_mixed_notation_keeps_one_mention_per_letter():
    ms = discogs.derive(fixture("3525566"))
    keys = [(m.matrix_raw, m.side) for m in ms]
    assert len(keys) == len(set(keys)) and {m.side for m in ms} == {"A", "B"}
    assert [(m.side, m.side_raw, m.matrix_raw) for m in ms] == [("A", "1", "37371/1-2"), ("B", "2", "37372/1-2")]


def test_tracks_on_a_only_give_side_a():
    ms = discogs.derive(fixture("1307242"))
    assert [(m.side, m.side_raw, m.side_uncertain) for m in ms] == [("A", "A", False)]


def test_side_token_reads_look_alike_letters():
    assert [side_token(p) for p in ("А", "В", "А1", "Β2")] == ["A", "B", "A", "B"]   # Cyrillic, Greek


def test_cyrillic_positions_give_each_side_its_track():    # as in release 13618738
    ids = [{"type": "Matrix / Runout", "desc": "A-side Run-out", "value": "20318"},
           {"type": "Matrix / Runout", "desc": "B-side Run-out", "value": "20319"}]
    a, b = discogs.derive(release(ids, [track("А", "One", "X"), track("В", "Two", "Y")]))
    assert [(m.side, m.title, [p.name_as_credited for p in m.persons]) for m in (a, b)] == [
        ("A", "One", ["X"]), ("B", "Two", ["Y"])]


def person(id_, name, role=None):
    return {"id": id_, "name": name, "role": role}


def names_by_side(payload):
    return {m.side: [p.name_as_credited for p in m.persons] for m in discogs.derive(payload)}


def two_sides(artists, a, b, extra=()):
    """a and b: (track artists, track extra artists)"""
    p = release([], [{"position": pos, "title": pos, "artists": t[0], "extraartists": t[1]}
                     for pos, t in (("A", a), ("B", b))])
    return {**p, "artists": list(artists), "extraartists": list(extra)}


MATEI, HODOVANSCHI = person("1425652", "Roxana Matei"), person("2460486", "Rodion Hodovanschi")


def test_track_artists_replace_release_artists():
    x, y = person("1", "X"), person("2", "Y")
    assert names_by_side(two_sides([x, y], ([x], []), ([y], []))) == {"A": ["X"], "B": ["Y"]}


def test_various_is_no_performer_when_tracks_have_artists():     # 6226901
    p = two_sides([person("194", "Various")], ([person("1", "X")], []), ([person("2", "Y")], []))
    assert names_by_side(p) == {"A": ["X"], "B": ["Y"]}


def test_release_artist_named_on_no_track_stays():      # 15670954
    jo, quartet = person("269596", "Jo Stafford"), person("959655", "The Ravenscroft Quartet")
    p = two_sides([jo, quartet], ([jo], []), ([jo], []))
    assert names_by_side(p) == {s: ["The Ravenscroft Quartet", "Jo Stafford"] for s in "AB"}


def test_singers_credited_per_side():       # 5564455
    p = two_sides([MATEI, HODOVANSCHI], ([], [person("1425652", "Roxana Matei", "Vocals")]),
                  ([], [person("2460486", "Rodion Hodovanschi", "Vocals")]))
    got = names_by_side(p)
    assert set(got["A"]) == {"Roxana Matei"} and set(got["B"]) == {"Rodion Hodovanschi"}


def test_singer_of_one_side_stays_when_the_other_names_no_singer():
    p = two_sides([MATEI], ([], [person("1425652", "Roxana Matei", "Vocals")]), ([], []))
    assert names_by_side(p)["B"] == ["Roxana Matei"]


def test_performer_who_arranged_one_side_stays_on_both():        # 13367455
    p = two_sides([person("97399", "Liberace")], ([], [person("97399", "Liberace", "Arranged By")]),
                  ([], [person("508131", "Irving Berlin", "Written-By")]))
    assert names_by_side(p) == {"A": ["Liberace", "Liberace"], "B": ["Liberace", "Irving Berlin"]}


def test_artists_without_id_are_compared_by_name_ignoring_case():
    p = two_sides([person(None, "X Band"), person(None, "Y")], ([person(None, "X BAND")], []),
                  ([person(None, "Y")], []))
    assert names_by_side(p) == {"A": ["X BAND"], "B": ["Y"]}


def test_mention_without_side_keeps_all_release_artists():
    p = two_sides([MATEI, HODOVANSCHI], ([MATEI], []), ([HODOVANSCHI], []))
    p["identifiers"] = [{"type": "Matrix / Runout", "value": v} for v in ("X 1", "X 2", "X 3")]
    assert all(len(m.persons) == 2 and m.side is None for m in discogs.derive(p))


def test_credited_tracks():
    lp = ["A1", "A2", "B1", "B2"]
    cases = [("A", ["A", "B"], {0}), ("A, B", ["A", "B"], {0, 1}), ("A2 to B1", lp, {1, 2}),
             ("B", lp, {2, 3}), ("A1, B1 to B2", lp, {0, 2, 3}), ("В", ["А", "В"], {1}),
             ("Side A", ["A", "B"], {0}), ("A-side", ["A", "B"], {0}), ("B Side", ["A", "B"], {1}),
             ("A & B", ["A", "B"], {0, 1}), ("A+B", ["A", "B"], {0, 1}), ("A / B", ["A", "B"], {0, 1}),
             ("C", ["A", "B"], None), ("A, C", ["A", "B"], None), ("B", [], None),
             ("", ["A"], None), (None, ["A"], None)]
    for value, positions, expected in cases:
        assert discogs.credited_tracks(value, positions) == expected, value


def test_extra_artist_only_on_the_sides_discogs_names():     # Eddie Lang on 12549868: one entry per side
    extra = [{**person("301357", "Eddie Lang", "Guitar"), "tracks": "A"},
             {**person("301357", "Eddie Lang", "Guitar [Uncredited]"), "tracks": "B"},
             person("740183", "Ted Shapiro", "Piano")]
    ms = discogs.derive(two_sides([], ([], []), ([], []), extra))
    assert {m.side: [p.role for p in m.persons] for m in ms} == {
        "A": ["Guitar", "Piano"], "B": ["Guitar [Uncredited]", "Piano"]}


def test_unreadable_tracks_value_keeps_the_credit_on_every_side():
    extra = [{**person("1", "X", "Piano"), "tracks": "C"}]
    assert names_by_side(two_sides([], ([], []), ([], []), extra)) == {"A": ["X"], "B": ["X"]}


def test_mention_without_side_keeps_extra_artists():
    p = two_sides([], ([], []), ([], []), [{**person("1", "X", "Piano"), "tracks": "A"}])
    p["identifiers"] = [{"type": "Matrix / Runout", "value": v} for v in ("X 1", "X 2", "X 3")]
    assert all([c.name_as_credited for c in m.persons] == ["X"] for m in discogs.derive(p))


def test_reversed_range_means_the_tracks_between():
    assert discogs.credited_tracks("B to A", ["A", "B"]) == {0, 1}
    assert discogs.credited_tracks("A to B", ["B", "A"]) == {0, 1}      # track list starts with B
    extra = [{**person("1", "X", "Piano"), "tracks": "B to A"}]
    assert names_by_side(two_sides([], ([], []), ([], []), extra)) == {"A": ["X"], "B": ["X"]}


def test_a_track_without_position_is_no_evidence_for_a_side():
    p = two_sides([person("9", "L")], ([person("1", "S1")], []), ([person("2", "S2")], []))
    p["tracks"].insert(1, {"position": "", "title": "medley", "artists": [person("9", "L")], "extraartists": []})
    assert names_by_side(p) == {"A": ["L", "S1"], "B": ["L", "S2"]}
