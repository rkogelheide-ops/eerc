from catalogue.ensemble_names import (
    ambiguous_links, build_index, candidates, decide, index_from, is_generic, keys, members_rest, summarise)


def test_exact_key_ignores_case_accents_and_punctuation():
    assert keys("Orchester Arpád Varosz")[0] == keys("ORCHESTER ARPAD VAROSZ.")[0] == "orchester arpad varosz"


def test_normalised_key_ignores_order_connectors_and_possessive():
    assert keys("Orchester Michailow")[1] == keys("Michailow-Orchester")[1]
    assert keys("Grand Orchestre Philharmonique of Paris")[1] == keys("Grand Orchestre Philharmonique de Paris")[1]
    assert keys("Harry Jackson's Tanz-Orchester")[1] == keys("Harry Jackson Tanzorchester")[1] != ""
    assert keys("Eugen Jahn und sein Orchester")[1] == keys("Eugen Jahn Orchester")[1]


def test_leading_d_and_l_dropped_on_both_sides():
    assert keys("d'orchestre Géza Komor")[1] == keys("Orchestre Géza Komor")[1]
    assert keys("L'Orchestre de la Suisse Romande")[0] == keys("Orchestre de la Suisse Romande")[0]
    assert keys("D'Oyly Carte Opera Company")[0] == keys("d'Oyly Carte Opera Company")[0] != ""
    assert keys("D'Oyly Carte Opera Company")[1] == keys("d'Oyly Carte Opera Company")[1] != ""
    assert keys("L'Orchestre de la Suisse Romande")[1] == keys("Orchestre de la Suisse Romande")[1] != ""


def test_place_key_drops_trailing_place():
    assert keys("Nebe-Quartett, Berlin")[2] == keys("Nebe-Quartett")[2]
    assert keys("Basilica-Chor <Berlin>")[2] == keys("Basilica-Chor")[2]


def test_generic_names():
    assert is_generic("Orchester") and is_generic("Symphony Orchestra") and is_generic("Tanz-Orchester")
    assert not is_generic("Odeon-Orchester") and not is_generic("Kapelle Eugen Jahn")


def test_generic_name_with_place_has_generic_only_k2():
    k2 = keys("Orchester, Berlin")[2]
    assert k2 == keys("Orchester")[1] == "orch"
    assert is_generic(k2)
    assert not is_generic("Orchester, Berlin")  # k1 still holds the place
    assert not is_generic(keys("Odeon-Orchester, Berlin")[2])


def test_members_rest():
    assert members_rest("Mitglieder des Orchesters der Staatsoper, Berlin") == "Orchesters der Staatsoper, Berlin"
    assert members_rest("Mitgl. der Kapelle der Staatsoper Berlin") == "Kapelle der Staatsoper Berlin"
    assert members_rest("Members of the London Symphony Orchestra") == "London Symphony Orchestra"
    assert members_rest("Kapelle Eugen Jahn") is None


def test_members_rest_respects_word_boundaries():
    assert members_rest("Membri della Scala") == "Scala"
    assert members_rest("Membri dell'Orchestra della Scala") == "Orchestra della Scala"
    assert members_rest("Membri del Teatro alla Scala") == "Teatro alla Scala"
    assert members_rest("Members of Theatre X") == "Theatre X"
    assert members_rest("Mitglieder desX") is None


INDEX = build_index([(1, "Kapelle Eugen Jahn"), (2, "Eugen Jahn Mit Seinem Orchester"), (2, "Kapelle Eugen Jahn"),
                     (3, "Michailow-Orchester"), (4, "Orchester Berlin"), (5, "Orchester der Staatsoper Berlin")])


def test_one_entry_links_by_unique_name():
    assert decide("Orchester Michailow", [], INDEX) == (3, "unique_name")


def test_two_entries_stay_unlinked_unless_one_is_on_the_recording():
    assert candidates("Kapelle Eugen Jahn", INDEX) == {1, 2}
    assert decide("Kapelle Eugen Jahn", [], INDEX) is None
    assert decide("Kapelle Eugen Jahn", [2, 9], INDEX) == (2, "recording_context")
    assert decide("Kapelle Eugen Jahn", [1, 2], INDEX) is None


def test_generic_names_never_link():
    assert decide("Orchester, Berlin", [], INDEX) is None
    assert decide("Orchester", [4], INDEX) is None


def test_members_credit_links_to_the_ensemble():
    assert decide("Mitglieder des Orchesters der Staatsoper Berlin", [], INDEX) == (5, "ensemble_members")


def test_exact_key_wins_over_normalised():
    index = build_index([(1, "Orchester Hans Bund"), (2, "Hans Bund Orchester")])
    assert decide("Orchester Hans Bund", [], index) == (1, "unique_name")


def test_summarise_counts_by_source_and_outcome():
    rows = [
        {"source": "dnb", "name": "Kapelle Eugen Jahn", "recording_id": 1},
        {"source": "dnb", "name": "Orchester Michailow", "recording_id": 1},
        {"source": "dnb", "name": "Kapelle Eugen Jahn", "recording_id": 2},
        {"source": "slub", "name": "Mitglieder des Orchesters der Staatsoper Berlin", "recording_id": 3},
        {"source": "slub", "name": "Orchester, Berlin", "recording_id": 3},
        {"source": "slub", "name": "Unknown Ensemble X", "recording_id": None},
    ]
    present = {2: [2, 9]}
    assert summarise(rows, INDEX, present) == {
        ("dnb", "ambiguous"): 1, ("dnb", "unique_name"): 1, ("dnb", "recording_context"): 1,
        ("slub", "ensemble_members"): 1, ("slub", "none"): 2}


def test_ambiguous_links_finds_a_unique_name_link_with_two_entries():
    rows = [
        {"source": "dnb", "name": "Kapelle Eugen Jahn", "person_id": 1, "link_method": "unique_name"},
        {"source": "dnb", "name": "Kapelle Eugen Jahn", "person_id": 2, "link_method": "recording_context"},
        {"source": "dnb", "name": "Orchester Michailow", "person_id": 3, "link_method": "unique_name"},
        {"source": "dnb", "name": "Kapelle Eugen Jahn", "person_id": None, "link_method": None},
    ]
    assert ambiguous_links(rows, INDEX) == [rows[0]]


def test_index_from_uses_variants_seen_twice_only():
    index = index_from({1: "Kapelle Eugen Jahn"}, [(1, "Eugen Jahn Mit Seinem Orchester", 2), (1, "Jahn Band", 1)])
    assert decide("Eugen Jahn Orchester", [], index) == (1, "unique_name")
    assert candidates("Jahn Band", index) == frozenset()


PLACE_INDEX = build_index([(1, "Orchester der Staatsoper <Berlin>"), (2, "Städtisches Orchester, Bochum"),
                           (3, "Polizeikapelle <Hamburg>")])


def test_place_free_key_never_links_to_an_entry_of_another_place():
    assert decide("Orchester der Staatsoper, Dresden", [], PLACE_INDEX) is None
    assert decide("Städtisches Orchester, Dortmund", [], PLACE_INDEX) is None
    assert decide("Polizeikapelle, Berlin", [], PLACE_INDEX) is None
    assert decide("Members of the Orchester der Staatsoper, Wien", [], PLACE_INDEX) is None


def test_same_place_still_links_and_placeless_entry_is_found_from_a_credit_with_place():
    assert decide("Orchester der Staatsoper, Berlin", [], PLACE_INDEX) == (1, "unique_name")
    assert decide("Städtisches Orchester <Bochum>", [], PLACE_INDEX) == (2, "unique_name")
    index = build_index([(7, "Nebe-Quartett")])
    assert decide("Nebe-Quartett, Berlin", [], index) == (7, "unique_name")


def test_initials_stay_in_the_key():
    assert keys("Kapelle A. Schmidt")[1] != keys("Kapelle E. Schmidt")[1]
    assert keys("Kapelle A. Schmidt")[0] != keys("Kapelle E. Schmidt")[0]
    assert keys("Kapelle Schmidt und Sohn")[1] == keys("Kapelle Schmidt Sohn")[1]  # a connector without a dot goes


def test_curly_apostrophe_and_place_length_limits():
    assert keys("Harry Jackson’s Tanzorchester")[1] == keys("Harry Jackson's Tanzorchester")[1]
    assert keys("L’Orchestre de la Suisse Romande")[1] == keys("Orchestre de la Suisse Romande")[1]
    assert keys("Nebe-Quartett, Be")[2] == keys("Nebe-Quartett")[2]
    long_place = "x" * 26
    assert keys(f"Nebe-Quartett, {long_place}")[2] == keys(f"Nebe-Quartett, {long_place}")[1]
