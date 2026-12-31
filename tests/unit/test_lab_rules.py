# The rule lab runs the build's person rules in build order (#366). No database.

import inspect

from catalogue.dominant_name_links import Evidence
from catalogue.name_linking import IndexRows, build_person_index
from catalogue.title_person_links import TitleEvidence
from catalogue.work_composer_links import WorkLink
from rebuild.build import STEPS
from rebuild.lab.persons import knowledge_key
from rebuild.lab.rules import NO_SIDE, RULES, Chain, Credit, Decision, Knowledge, Rule, Side

CREDIT = Credit(1, 1, "Berlin", "author", "dnb", True, None, False, "Always")


def _knowledge() -> Knowledge:
    index = build_person_index(IndexRows([dict(id=1, name="Berlin, Irving", kind="person", has_id=True)], [], []))
    titles = TitleEvidence([dict(id=1, name="Berlin, Irving", birth_text=None, kind="person", has_id=True)],
                           [dict(source="discogs", title="Always", name_as_credited="Irving Berlin", person_id=1, n=1)],
                           {("always", "berlin")})
    return Knowledge(index, Evidence([], []), titles)


def _rule(name, decision, calls, key=lambda credit, side: credit.name) -> Rule:
    def decide(credit, side, knowledge):
        calls.append(name)
        return decision
    return Rule(name, "B2", (name,), decide, key)


def test_rules_follow_the_build_order():
    positions = [STEPS.index(rule.step) for rule in RULES]
    assert positions == sorted(positions) and [r.step for r in RULES] == ["B2", "B2b", "B3b", "B3c", "B5c"]


def test_every_step_that_links_persons_by_name_has_a_rule():
    # A new link method in the build must not be forgotten here: they are the ones an unlinked credit
    # is set back from.
    from catalogue import name_linking
    known = {method for rule in RULES for method in rule.methods}
    assert all(f"'{method}'" in name_linking._AUTHORED for method in known)
    assert name_linking._AUTHORED.split(" and mp.role is null")[0].count("'") == 2 * len(known)


def test_first_rule_wins():
    calls = []
    first = Decision(1, "a", "composer")
    chain = Chain(_knowledge(), (_rule("a", first, calls), _rule("b", Decision(2, "b", None), calls)))
    assert chain.decide(CREDIT, NO_SIDE) == first
    assert calls == ["a"]


def test_cache_key_none_is_not_cached():
    cached, uncached = [], []
    chain = Chain(_knowledge(), (_rule("a", None, cached), _rule("b", None, uncached, key=lambda c, s: None)))
    assert chain.decide(CREDIT, NO_SIDE) is None
    assert chain.decide(CREDIT, NO_SIDE) is None
    assert cached == ["a"] and uncached == ["b", "b"]


def test_work_composer_scope():
    side = Side({}, [WorkLink(1, "composer_exact")])
    rule = next(r for r in RULES if r.name == "work_composer")
    assert rule.decide(CREDIT, side, _knowledge()) == Decision(1, "work_composer", "composer")
    assert rule.decide(CREDIT._replace(category=None), side, _knowledge()) is None     # not in the step's scope
    assert rule.decide(CREDIT._replace(holding=False), side, _knowledge()) is None     # Discogs is not either
    assert rule.key(CREDIT, side) is None


def test_title_rule_needs_a_library_author_credit():
    rule = next(r for r in RULES if r.name == "title_person")
    chain = Chain(_knowledge(), (rule,))
    assert chain.decide(CREDIT, NO_SIDE) == Decision(1, "title_person", "author")
    assert chain.decide(CREDIT._replace(holding=False), NO_SIDE) is None     # Discogs
    assert chain.decide(CREDIT._replace(category="vocal"), NO_SIDE) is None
    assert chain.decide(CREDIT._replace(title="Blue Skies"), NO_SIDE) is None


def test_side_rule_reads_the_copies():
    rule = next(r for r in RULES if r.name == "disc_side")
    assert rule is RULES[-1]
    copied = Side({}, [], {1: {"composer"}})
    assert rule.decide(CREDIT, copied, _knowledge()) == Decision(1, "disc_side", "author")
    assert rule.decide(CREDIT, NO_SIDE, _knowledge()) is None
    assert rule.decide(CREDIT._replace(category="ensemble"), copied, _knowledge()) is None
    assert rule.key(CREDIT, copied) is None and rule.key(CREDIT, NO_SIDE) == ()


def test_cache_depends_on_rule_code():
    assert knowledge_key(b"manifest", ["a", "b"]) == knowledge_key(b"manifest", ["a", "b"])
    assert len({knowledge_key(b"manifest", ["a", "b"]), knowledge_key(b"manifest", ["a", "c"]),
                knowledge_key(b"manifest", ["ab", ""]), knowledge_key(b"other", ["a", "b"])}) == 4


def test_cache_covers_the_code_the_index_is_built_from():
    from rebuild.lab.persons import INDEX_MODULES
    assert {inspect.getmodule(f) for f in (build_person_index, Evidence, TitleEvidence)} <= set(INDEX_MODULES)
