from catalogue.web.queries.persons import _credited


def _rows(**counts):
    return [{"name": name, "role": None, "category": "vocal", "n": n} for name, n in counts.items()]


def test_rare_names_as_credited_are_hidden():
    credited_as, _ = _credited(_rows(Lehar=60, Lehár=30, Ravel=1, Déhar=1, Lehat=8))
    assert credited_as == ("Lehar", "Lehár", "Lehat")


def test_few_credits_show_every_name():
    credited_as, _ = _credited(_rows(B=1, A=1, C=2))
    assert credited_as == ("C", "A", "B")


def test_most_frequent_name_is_always_shown():
    credited_as, _ = _credited(_rows(**{f"N{i}": 1 for i in range(100)}))
    assert credited_as == ("N0",)


def test_names_as_credited_are_capped():
    credited_as, _ = _credited(_rows(**{f"N{i:02}": 10 for i in range(20)}))
    assert credited_as == tuple(f"N{i:02}" for i in range(8))


def test_most_frequent_name_per_other_script_is_always_shown():
    credited_as, _ = _credited(_rows(**{"Lehár": 900, "Lehar": 100, "Ф. Легар": 2, "Легаръ": 1, "Λεχάρ": 1}))
    assert credited_as == ("Lehár", "Lehar", "Ф. Легар", "Λεχάρ")


def test_frequent_other_script_name_is_listed_once():
    credited_as, _ = _credited(_rows(Легар=50, Lehár=50))
    assert credited_as == ("Lehár", "Легар")
