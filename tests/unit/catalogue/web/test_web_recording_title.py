# The title of a recording page (#139): catalogue.web.model.choose_title_statement.

from types import SimpleNamespace

from catalogue.web.model import RecordingPage, choose_title_statement

WORK = 7
TITLES = {WORK: "O soave fanciulla", 8: "Celeste Aida"}


def _s(mention_id, title):
    return SimpleNamespace(mention_id=mention_id, title=title)


# Anchor first, as load_statements orders them.
DUET = (_s(1, "O Du süßestes Mädchen : aus Die Bohème / Puccini"),
        _s(2, "O du süssestes Mädchen : aus \"Die Bohème\""),
        _s(3, "O soave fanciulla (Oh, lovely maiden) : \"La Boheme\" [act 1]"),
        _s(4, "O soave fanciulla : \"Bohème\""),
        _s(5, "Celeste Aida"))


def test_translated_anchor_gives_way_to_the_original_title():
    links = {1: {WORK}, 2: {WORK}, 3: {WORK}, 4: {WORK}, 5: {8}}
    assert choose_title_statement(DUET, links, TITLES) == 4


def test_anchor_stays_when_its_title_resembles_the_work():
    statements = (_s(1, "O soave fanciulla : La Bohème"), *DUET[1:])
    links = {1: {WORK}, 2: {WORK}, 4: {WORK}}
    assert choose_title_statement(statements, links, TITLES) is None


def test_anchor_stays_when_it_holds_the_work_title():
    statements = (_s(1, "You : fox-trot from \"The great Ziegfeld\""), _s(2, "You"))
    assert choose_title_statement(statements, {1: {9}, 2: {9}}, {9: "You"}) is None


def test_anchor_not_linked_to_the_work_stays():
    # Entries grouped wrongly: the majority work is not the anchor's.
    links = {2: {WORK}, 3: {WORK}, 4: {WORK}, 1: {8}}
    assert choose_title_statement(DUET, links, TITLES) is None


def test_no_majority_work_keeps_the_anchor():
    assert choose_title_statement(DUET, {1: {WORK}, 4: {8}}, TITLES) is None            # one link each
    assert choose_title_statement(DUET, {1: {WORK, 8}, 4: {WORK, 8}}, TITLES) is None   # a tie
    assert choose_title_statement(DUET, {}, TITLES) is None


def test_no_candidate_similar_enough_keeps_the_anchor():
    statements = DUET[:2]
    assert choose_title_statement(statements, {1: {WORK}, 2: {WORK}}, TITLES) is None


def test_page_title_follows_the_chosen_statement():
    page = RecordingPage(id=1, matrix_key="k", statements=DUET, see_also=(), title_mention_id=4)
    assert page.title == "O soave fanciulla : \"Bohème\""
    assert RecordingPage(id=1, matrix_key="k", statements=DUET, see_also=()).title == DUET[0].title
