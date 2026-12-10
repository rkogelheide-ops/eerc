from catalogue.web.queries.persons import _credited


def _rows(**counts):
    return [{"name": name, "role": None, "category": "vocal", "n": n} for name, n in counts.items()]


def test_other_forms_of_the_own_name_are_no_variants():
    # Inverted, given name shortened or left out, accents left out: all one name.
    credited_as, _ = _credited(_rows(**{"Liszt": 500, "Franz Liszt": 300, "Liszt, Franz": 200, "F. Liszt": 50,
                                        "Fr. Liszt": 20, "LISZT": 5}), "Liszt, Franz")
    assert credited_as == ()
    credited_as, _ = _credited(_rows(Lehar=60, Lehár=30, **{"F. Lehar": 10}), "Lehár, Franz")
    assert credited_as == ()


def test_real_variants_are_shown():
    credited_as, _ = _credited(_rows(**{"Schostakowitsch": 40, "Dmitri Schostakowitsch": 20, "Šostakovič, D. D.": 30,
                                        "Shostakovich": 100, "Шостакович": 2}), "Shostakovich, Dmitri")
    assert credited_as == ("Schostakowitsch", "Šostakovič, D. D.", "Шостакович")


def test_variant_forms_count_together():
    # "Schostakowitsch" alone is under the share; with its other forms it passes.
    credited_as, _ = _credited(_rows(**{"Shostakovich": 1000, "Schostakowitsch": 15, "D. Schostakowitsch": 10}),
                               "Shostakovich, Dmitri")
    assert credited_as == ("Schostakowitsch",)


def test_other_given_name_is_a_variant():
    credited_as, _ = _credited(_rows(**{"Franz Liszt": 50, "Ferenc Liszt": 20}), "Liszt, Franz")
    assert credited_as == ("Ferenc Liszt",)


def test_rare_variants_are_hidden():
    credited_as, _ = _credited(_rows(Lehar=60, Lehár=30, Ravel=1, Déhar=1, Lehat=8), "Lehár, Franz")
    assert credited_as == ("Lehat",)


def test_few_credits_show_every_variant():
    credited_as, _ = _credited(_rows(B=1, A=1, C=2), "D")
    assert credited_as == ("C", "A", "B")


def test_variants_are_capped():
    credited_as, _ = _credited(_rows(**{f"N{i:02}": 10 for i in range(20)}), "Own")
    assert credited_as == tuple(f"N{i:02}" for i in range(8))


def test_most_frequent_variant_per_other_script_is_always_shown():
    credited_as, _ = _credited(_rows(**{"Lehár": 900, "Lehar": 100, "Ф. Легар": 2, "Легаръ": 1, "Λεχάρ": 1}),
                               "Lehár, Franz")
    assert credited_as == ("Ф. Легар", "Λεχάρ")


def test_frequent_other_script_variant_is_listed_once():
    credited_as, _ = _credited(_rows(Легар=50, Lehár=50), "Lehár, Franz")
    assert credited_as == ("Легар",)


def test_without_person_name_the_most_frequent_name_stands_in():
    credited_as, _ = _credited(_rows(**{"Liszt": 10, "F. Liszt": 5, "Лист": 1}))
    assert credited_as == ("Лист",)
