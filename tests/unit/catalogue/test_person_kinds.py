# Person kinds (#64, #162): person, ensemble or placeholder, from the placeholder file,
# life dates, the name and the share of ensemble credits.

from catalogue.person_kinds import ID_KINDS, KIND_COLUMNS, decide_kind, load_placeholders


def row(name, **kw):
    return {c: None for c in KIND_COLUMNS} | {"name": name} | kw


def test_a_listed_id_makes_a_placeholder():
    assert decide_kind(row("unbekannter Urheber", wikidata="Q56678558"), 40000, 0,
                       {"wikidata:Q56678558"}) == ("placeholder", "placeholder")


def test_placeholder_wins_over_ensemble_words():
    assert decide_kind(row("Unknown Artist", discogs="355"), 5, 0, {"discogs:355"})[0] == "placeholder"


def test_ensemble_by_name():
    assert decide_kind(row("The Philadelphia Orchestra"), 10, 0, set()) == ("ensemble", "name")


def test_ensemble_by_roles():
    assert decide_kind(row("Conjunto Bajan"), 4, 4, set()) == ("ensemble", "roles")


def test_ensemble_by_name_and_roles():
    assert decide_kind(row("Peerless Quartet"), 10, 9, set()) == ("ensemble", "name+roles")


def test_roles_need_three_credits_and_a_majority():
    assert decide_kind(row("Conjunto Bajan"), 2, 2, set())[0] == "person"
    assert decide_kind(row("Conjunto Bajan"), 4, 2, set())[0] == "person"


def test_life_dates_make_a_person():
    assert decide_kind(row("Vi Burnside & Orchestra", birth_text="1915"), 5, 5, set()) == ("person", "life_dates")
    assert decide_kind(row("Pitz, Wilhelm", death_text="1973"), 5, 5, set()) == ("person", "life_dates")


def test_no_credits_uses_the_name_only():
    assert decide_kind(row("Temple Church Choir"), 0, 0, set()) == ("ensemble", "name")
    assert decide_kind(row("Caruso, Enrico"), 0, 0, set()) == ("person", "person")


def test_unknown_placeholder_ids_are_ignored():
    assert decide_kind(row("Caruso, Enrico", gnd="1"), 9, 0, {"wikidata:Q404"}) == ("person", "person")


def test_load_placeholders_reads_the_file(tmp_path):
    path = tmp_path / "placeholders.csv"
    path.write_text("id,name,reason\nwikidata:Q1,x,unknown author\n", encoding="utf-8")
    assert load_placeholders(path) == {"wikidata:Q1"}


def test_the_shipped_placeholder_file_names_authority_ids():
    ids = load_placeholders()
    assert {"wikidata:Q56678558", "wikidata:Q3108914", "wikidata:Q56260622"} <= ids
    assert all(i.partition(":")[0] in ID_KINDS and i.partition(":")[2] for i in ids)
