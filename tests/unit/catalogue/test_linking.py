# Linking rules: anchor choice and link status per recording (pure functions).

from decimal import Decimal

from catalogue.linking import (LinkInput, LinkResult, choose_anchor, evaluate_recording,
                               normalise_title, title_similarity)


def mk(mention_id, src=None, source=None, holding=True, title="Titel", uncertain=False, withdrawn=False,
       hand_confirmed=False):
    """A mention; by default each mention has its own source record and its own source."""
    return LinkInput(mention_id, src if src is not None else mention_id,
                     source if source is not None else mention_id, holding, title,
                     uncertain, withdrawn, hand_confirmed)


UNC_TITLE = LinkResult("confirmed", "matrix_uncertain+title", Decimal("0.80"))
UNC = LinkResult("candidate", "matrix_uncertain", Decimal("0.40"))


def test_normalise_title():
    assert normalise_title("  Pathé — Frères!  ") == "pathe freres"
    assert normalise_title(None) == ""


def test_similarity_splits_release_titles():
    assert title_similarity("Flamingo / Sleep", "Flamingo") == 1.0
    assert title_similarity("Pathé", "PATHE") == 1.0
    assert title_similarity("Flamingo", "Ave Maria") < 0.2
    assert title_similarity(None, "Flamingo") == 0.0 and title_similarity("", "") == 0.0


def test_anchor_prefers_holding_then_lowest_record():
    d = mk(1, src=5, holding=False); h1 = mk(2, src=9); h2 = mk(3, src=7)
    assert choose_anchor([d, h1, h2]).mention_id == 3


def test_hand_confirmed_beats_holding():
    d = mk(1, src=9, holding=False, hand_confirmed=True); h = mk(2, src=1)
    assert choose_anchor([h, d]).mention_id == 1


def test_withdrawn_is_never_anchor():
    assert choose_anchor([mk(1, withdrawn=True), mk(2, src=50, holding=False)]).mention_id == 2
    assert choose_anchor([mk(1, withdrawn=True)]) is None


def test_status_independent_of_order():
    ms = [mk(1, title="Vier Worte"), mk(2, holding=False, title="Vier Worte"), mk(3, title="Ave Maria")]
    assert evaluate_recording(ms) == evaluate_recording(list(reversed(ms)))
    r = evaluate_recording(ms)
    assert r[1].status == r[2].status == "confirmed" and r[3] == LinkResult("candidate", "matrix_exact", Decimal("0.70"))
    assert r[1] == LinkResult("confirmed", "matrix_exact+title", Decimal("0.95"))


def test_hand_confirmed_mention_is_manual():
    r = evaluate_recording([mk(1), mk(2, title="Anders", hand_confirmed=True)])
    assert r[2] == LinkResult("confirmed", "manual", Decimal("1.00"))


def test_uncertain_key_confirmed_by_other_source_with_matching_title():
    r = evaluate_recording([mk(1, source=1, uncertain=True), mk(2, source=2, holding=False, uncertain=True)])
    assert r == {1: UNC_TITLE, 2: UNC_TITLE}


def test_uncertain_key_from_same_source_stays_candidate():          # Review Focus 1
    r = evaluate_recording([mk(1, source=7, uncertain=True), mk(2, source=7, uncertain=True)])
    assert r == {1: UNC, 2: UNC}


def test_lone_uncertain_mention_stays_candidate():
    assert evaluate_recording([mk(1, uncertain=True)]) == {1: UNC}


def test_uncertain_key_with_different_title_stays_candidate():
    r = evaluate_recording([mk(1, uncertain=True, title="La mer m'a chanté"),
                            mk(2, holding=False, uncertain=True, title="Le Temps D'aimer")])
    assert r == {1: UNC, 2: UNC}


def test_uncertain_mention_against_certain_anchor():
    r = evaluate_recording([mk(1), mk(2, holding=False, uncertain=True),
                            mk(3, holding=False, uncertain=True, title="Ave Maria")])
    assert r[1].method == "matrix_exact+title" and r[2] == UNC_TITLE and r[3] == UNC


def test_withdrawn_mention_does_not_support_uncertain_anchor():     # Review Focus 2
    r = evaluate_recording([mk(1, uncertain=True), mk(2, holding=False, uncertain=True, withdrawn=True)])
    assert r[1] == UNC


def test_hand_decision_beats_uncertain_rule():
    r = evaluate_recording([mk(1, uncertain=True), mk(2, holding=False, uncertain=True, hand_confirmed=True)])
    assert r[2].method == "manual"


def test_missing_titles_give_candidates():           # Review Focus 5
    r = evaluate_recording([mk(1, title=None), mk(2, title="")])
    assert r[2].status == "candidate"
    r = evaluate_recording([mk(1, title="Vier Worte"), mk(2, title=None)])
    assert r[2].status == "candidate"


def test_threshold_from_owner_judged_pairs():
    # Owner-judged pairs (D:/catalogue-data/title_pairs*.md, 70 pairs): every
    # "different" pair scored <= 0.133, every pair from 0.142 up was "same".
    same = [mk(1, title="Auf einem persischen Markt : In a Persian market. Intermezzo-Szene"),
            mk(2, holding=False, title="Sur Un Marché Persan")]
    different = [mk(1, title="La mer m'a chanté"), mk(2, holding=False, title="Le Temps D'aimer")]
    assert evaluate_recording(same)[2].status == "confirmed"
    assert evaluate_recording(different)[2].status == "candidate"


def test_normalise_title_drops_invisible_characters():
    assert normalise_title("Ai͏̈da") == "aida"
