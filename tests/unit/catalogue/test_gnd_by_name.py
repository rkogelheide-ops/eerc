# Persons matched to the GND by name (#136): name keys, the fit of life dates, the decision.

from catalogue.gnd_by_name import decide, fit, gnd_key, index_candidates, load_exceptions, our_key


def cand(gnd, name, birth=None, death=None, variants=()):
    return {"gnd": gnd, "name": name, "variants": list(variants), "birth": birth, "death": death,
            "types": ["DifferentiatedPerson", "Person"], "occupations": ["Musiker"]}


MORITZ = cand("1024128849", "Moritz, Edvard", "1891-02-23", "1974-09-30")


def test_our_key():
    assert our_key("Edvard Moritz") == ("moritz,edvard", None)
    assert our_key("Frank Luther (2)") == ("luther,frank", None)
    assert our_key("Ludwig van Beethoven") == ("beethoven,ludwig van", None)
    assert our_key("Moritz, Edvard") == ("moritz,edvard", None)
    assert our_key("Kahn") == (None, "one_word")
    assert our_key("J. Young") == (None, "initials")
    assert our_key("J. R. Young") == (None, "initials")
    assert our_key("Collins And Harlan") == (None, "composite")
    assert our_key("Ferera & Franchini") == (None, "composite")
    assert our_key("Hammerstein - Kern") == (None, "composite")
    assert our_key("Styne, Kahn, Cahn") == (None, "composite")


def test_our_key_odd_names_never_raise():
    for name in ("Sammy Davis, Jr.", "Фёдор Шаляпин", "  ", "(2)", "", "Müller,  Hans", ","):
        our_key(name)
    assert our_key("Müller,  Hans") == ("muller,hans", None)
    assert our_key("Фёдор Шаляпин") == ("шаляпин,федор", None)


def test_gnd_key():
    assert gnd_key("Kreuder, Peter, Sr.") == "kreuder,peter"
    assert gnd_key("Rachmaninov, Sergej Vasilʹevič") == "rachmaninov,sergej vasilʹevic"
    assert gnd_key("Platon") is None


def test_fit():
    assert fit(MORITZ, 1941, True) == "fits"
    assert fit(cand("1", "X, Y"), 1941, True) == "no_dates"
    assert fit(cand("1", "X, Y", "1930"), 1941, False) == "too_young"
    assert fit(cand("1", "X, Y", "1860", "1903"), 1927, True) == "dead"
    assert fit(cand("1", "X, Y", "1860", "1903"), 1927, False) == "fits"
    assert fit(cand("1", "X, Y", "1860", "1926"), 1927, True) == "fits"      # died the year before


def test_edvard_moritz_links():
    d = decide("Edvard Moritz", 1941, True, index_candidates([MORITZ]))
    assert (d.outcome, d.gnd, d.candidate) == ("linked", "1024128849", MORITZ)


def test_rachmaninoff_links_through_a_variant():
    r = cand("118641832", "Rachmaninov, Sergej Vasilʹevič", "1873-04-01", "1943-03-28",
             variants=["Rachmaninoff, Sergei", "Rakhmaninov, Sergei"])
    assert decide("Sergei Rachmaninoff", 1908, True, index_candidates([r])).gnd == "118641832"


def test_father_and_son_are_several():
    index = index_candidates([cand("118566725", "Kreuder, Peter", "1905-08-18", "1981-06-28"),
                              cand("136523870", "Kreuder, Peter", "1870-03-28", "1930-11-05")])
    d = decide("Peter Kreuder", 1931, False, index)
    assert (d.outcome, d.gnd) == ("several", None) and len(d.candidates) == 2


def test_an_undated_namesake_blocks():
    index = index_candidates([cand("134450019", "Luther, Frank"), cand("1026719860", "Luther, Frank", "1905-08-04")])
    assert decide("Frank Luther (2)", 1925, True, index).outcome == "blocked"


def test_hugo_wolf_is_blocked():
    index = index_candidates([cand("118634712", "Wolf, Hugo", "1860-03-13", "1903-02-22"),
                              cand("1128737957", "Wolf, Hugo", "1871-08-10")])
    assert decide("Hugo Wolf", 1927, True, index).outcome == "blocked"


def test_too_young_namesake_does_not_block():
    index = index_candidates([cand("1", "Weber, Marek", "1888"), cand("2", "Weber, Marek", "1950")])
    assert decide("Marek Weber", 1930, True, index).gnd == "1"


def test_a_record_is_indexed_once_per_key():
    index = index_candidates([cand("1", "Weber, Marek", "1888", variants=["Weber, Marek", "Weber, Marek."])])
    assert len(index["weber,marek"]) == 1


def test_outcomes_without_a_link():
    index = index_candidates([MORITZ, cand("5", "Lang, Eddie", "1930")])
    assert decide("Edvard Moritz", None, True, index).outcome == "no_years"
    assert decide("Henry Burr", 1902, True, index).outcome == "no_candidate"
    assert decide("Kahn", 1930, False, index).outcome == "one_word"
    assert decide("Eddie Lang", 1928, True, index).outcome == "dates_misfit"
    assert decide("Frank Luther", 1925, True, index_candidates([cand("9", "Luther, Frank")])).outcome == "no_dates"


def test_exception_listed_pair():
    d = decide("Edvard Moritz", 1941, True, index_candidates([MORITZ]), {("discogs:7337203", "1024128849")},
               ["discogs:7337203"])
    assert (d.outcome, d.gnd) == ("exception", None)


def test_load_exceptions(tmp_path):
    path = tmp_path / "x.csv"
    path.write_text("person,gnd,reason\ndiscogs:1,123,wrong person\n,,\n", encoding="utf-8")
    assert load_exceptions(path) == {("discogs:1", "123")}
    assert load_exceptions() == set()


def test_a_record_twice_in_the_snapshot_is_one_candidate():
    index = index_candidates([MORITZ, dict(MORITZ), cand(None, "Moritz, Edvard", "1891")])
    assert decide("Edvard Moritz", 1941, True, index).gnd == "1024128849"
