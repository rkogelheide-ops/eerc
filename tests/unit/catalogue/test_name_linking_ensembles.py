# The ensemble path of catalogue.name_linking._decide, over an index built in memory (#266).

from catalogue.ensemble_names import build_index
from catalogue.name_linking import NAME_METHODS, _AUTHORED, _Index, _decide

KAPELLE, JAHN_2 = 1, 2


def _index(*entries):
    return _Index({}, {}, {}, set(), build_index(entries))


def _row(name, category="ensemble", own_ok=True):
    return {"name": name, "category": category, "own_ok": own_ok}


def test_ensemble_methods_are_name_methods():
    assert "ensemble_members" in NAME_METHODS
    assert "ensemble_members" in _AUTHORED


def test_ensemble_credit_links_to_the_one_entry():
    index = _index((KAPELLE, "Kapelle Eugen Jahn"))
    assert _decide(_row("Kapelle Eugen Jahn"), {}, index) == (KAPELLE, "unique_name", "ensemble")


def test_two_entries_need_the_recording():
    index = _index((KAPELLE, "Kapelle Eugen Jahn"), (JAHN_2, "Kapelle Eugen Jahn"))
    assert _decide(_row("Kapelle Eugen Jahn"), {}, index) is None
    assert _decide(_row("Kapelle Eugen Jahn"), {JAHN_2: {"ensemble"}}, index) == (
        JAHN_2, "recording_context", "ensemble")
    # a mention that is no confirmed or candidate context gives no recording context
    assert _decide(_row("Kapelle Eugen Jahn", own_ok=False), {JAHN_2: {"ensemble"}}, index) is None


def test_members_credit_has_its_own_method():
    index = _index((KAPELLE, "Kapelle Eugen Jahn"))
    assert _decide(_row("Mitglieder der Kapelle Eugen Jahn"), {}, index) == (KAPELLE, "ensemble_members", "ensemble")


def test_ensemble_credit_never_links_to_a_person():
    # persons are not in the ensemble index; "Michailow" is a person only
    index = _index()
    assert _decide(_row("Orchester Michailow"), {}, index) is None


def test_person_credit_with_ensemble_name_stays_out():
    index = _index((KAPELLE, "Paul Weston And His Orchestra"))
    assert _decide(_row("Paul Weston And His Orchestra", category="performer"), {}, index) is None
