"""What the works match reads about a side (a public mention): the composer keys of its authoring
credits and the persons it credits. Used by stage B3, the rematch report and the CCE measurement.
"""

from collections import defaultdict

from catalogue.disc_side_links import METHOD as DISC_SIDE
from catalogue.dominant_name_links import METHOD as DOMINANT_NAME
from catalogue.roles import AUTHORING
from catalogue.work_composer_links import METHOD as WORK_COMPOSER
from catalogue.works.index import PERSON
from catalogue.works.text import composer_key

BATCH = 10_000
# Person links that never feed the work links: a work_composer link was made from a work link (#299,
# as recording_composer), a dominant_name link was checked against the side's work links (#364),
# and a disc_side link was made from the copies whose works B5d compares (#381).
# A title_person link (#380) feeds them on purpose: it is made before B3, from other sources' authority credits.
NOT_FED = (WORK_COMPOSER, DOMINANT_NAME, DISC_SIDE)
PUBLIC = ("from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
          " where s.publishable and r.withdrawn_at is null")


def side_persons(conn, ids: list[int]) -> dict[int, tuple[frozenset[int], frozenset[int]]]:
    """mention -> (persons it credits in any role, those credited as accompanist), merged persons
    resolved, for the person match."""
    found: dict[int, tuple[set[int], set[int]]] = defaultdict(lambda: (set(), set()))
    for r in conn.execute(f"select mention_id, {PERSON.format('person_id')} person_id, role_category"
                          " from mention_person where mention_id = any(%s) and person_id is not null"
                          " and (link_method is null or link_method <> all(%s))", (ids, list(NOT_FED))):
        every, accompanists = found[r["mention_id"]]
        every.add(r["person_id"])
        if r["role_category"] == "accompanist":
            accompanists.add(r["person_id"])
    return {mid: (frozenset(e), frozenset(a)) for mid, (e, a) in found.items()}


# Work linking (B3) sees a credit with a NOT_FED link as it was before the link, without the person's
# name and with the category it had (an `author` credit shown as `composer` is `author` again, as
# catalogue.name_linking._AUTHORED restores it).
_BEFORE_LINK = (f"(case when mp.link_method in ('{WORK_COMPOSER}', '{DOMINANT_NAME}', '{DISC_SIDE}') and mp.role is null"
                " and mp.role_term is null and mp.role_category in ('composer', 'lyricist') then 'author'"
                " else mp.role_category end)")


def side_credits(conn, ids: list[int]) -> dict[int, tuple[set[str], str | None, set[str]]]:
    """mention -> (all composer keys, primary key, role categories) from its authoring credits."""
    found: dict[int, tuple[set, set, set]] = defaultdict(lambda: (set(), set(), set()))
    for r in conn.execute(
            f"select mp.mention_id, mp.name_as_credited, {_BEFORE_LINK} role_category, p.name person_name"
            " from mention_person mp left join person p on p.id = mp.person_id"
            " and (mp.link_method is null or mp.link_method <> all(%s))"
            f" where mp.mention_id = any(%s) and {_BEFORE_LINK} = any(%s)",
            (list(NOT_FED), ids, sorted(AUTHORING))):
        keys, composer_keys, categories = found[r["mention_id"]]
        categories.add(r["role_category"])
        for name in (r["person_name"], r["name_as_credited"]):
            key = composer_key(name or "")
            if key:
                keys.add(key)
                if r["role_category"] == "composer":
                    composer_keys.add(key)
    return {mid: (keys, min(composer_keys or keys) if keys else None, categories)
            for mid, (keys, composer_keys, categories) in found.items()}
