from catalogue.recording_evidence import PairEvidence, classify, hold_reason, plan_groups


def pe(a, b, sa="gramophone", sb="label:14", title=0.5, performer=False, work=False):
    return PairEvidence(a, b, sa, sb, title, performer, work)


def test_strong_needs_title_and_performer_or_work():
    assert classify(pe(1, 2, title=0.5, performer=True)) == "strong"
    assert classify(pe(1, 2, title=0.5, work=True)) == "strong"


def test_title_alone_is_weak():
    assert classify(pe(1, 2, title=0.5)) == "weak"


def test_performer_and_work_without_title_is_weak():
    assert classify(pe(1, 2, title=0.05, performer=True, work=True)) == "weak"


def test_performer_alone_is_nothing():
    assert classify(pe(1, 2, title=0.05, performer=True)) is None


def test_chain_joins_into_one_group():
    merged, held = plan_groups([pe(1, 2), pe(2, 3, "label:14", "decca")], {})
    assert [g.members for g in merged] == [(1, 2, 3)]
    assert held == []


def test_target_has_most_mentions_then_lowest_id():
    merged, _ = plan_groups([pe(1, 2), pe(2, 3, "label:14", "decca")], {1: 2, 2: 5, 3: 5})
    assert merged[0].target == 2


def test_group_over_scope_limit_is_held_back():
    pairs = [pe(1, 2, "s1", "s2"), pe(2, 3, "s2", "s3"), pe(3, 4, "s3", "s4"), pe(4, 5, "s4", "s5")]
    merged, held = plan_groups(pairs, {})
    assert merged == []
    assert [g.members for g in held] == [(1, 2, 3, 4, 5)]


def test_group_joining_subscopes_of_one_family_is_held_back():
    # A split rule of part 1 is never undone by evidence: 'gramophone' and
    # 'gramophone/zonophone' must not end up in one group through Decca.
    pairs = [pe(1, 3, "gramophone", "decca"), pe(2, 3, "gramophone/zonophone", "decca")]
    merged, held = plan_groups(pairs, {})
    assert merged == []
    assert [g.members for g in held] == [(1, 2, 3)]
    assert hold_reason(held[0]) == "strong group of 3 keys with two keys of one family"


def test_group_with_one_member_per_family_is_merged():
    pairs = [pe(1, 3, "gramophone/zonophone", "decca"), pe(2, 3, "label:14", "decca")]
    merged, held = plan_groups(pairs, {})
    assert [g.members for g in merged] == [(1, 2, 3)]
    assert held == []
