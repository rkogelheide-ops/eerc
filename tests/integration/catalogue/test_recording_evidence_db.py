# Evidence for recordings with the same matrix in different label scopes (issue #104 part a):
# candidate pairs and per-pair evidence read from the stored mentions of each key.

import pytest

from tests.rebuild_helpers import load_records
from catalogue.importers.model import MentionData, SourceRecord
from catalogue.recording_evidence import candidate_pairs, pair_evidence


class Holding:
    SOURCE_CODE = "dnb"

    @staticmethod
    def derive(payload):
        return [MentionData(**m) for m in payload["mentions"]]


def rec(external_id, label, raw, title):
    return SourceRecord(external_id, {"mentions": [{
        "matrix_raw": raw, "label": label, "catalog_no": None, "title": title, "date_text": None,
        "year_from": None, "year_to": None, "catalog_url": None}]})


def recording_of(conn, external_id):
    return conn.execute("select m.recording_id from mention m join source_record r on r.id = m.source_record_id"
                        " where r.external_id = %s", (external_id,)).fetchone()["recording_id"]


def mention_of(conn, external_id):
    return conn.execute("select m.id from mention m join source_record r on r.id = m.source_record_id"
                        " where r.external_id = %s", (external_id,)).fetchone()["id"]


def scope_of(conn, recording_id):
    return conn.execute("select split_part(matrix_key, '|', 1) s from recording where id = %s",
                        (recording_id,)).fetchone()["s"]


def tosca(conn, *extra):
    """Victor and HMV 'A 8346', plus further records; returns the recording ids of v and h."""
    load_records(conn, {"dnb": [rec("v", "Victor", "A 8346", "E lucevan le stelle"),
                               rec("h", "HMV", "A 8346", "Tosca: E lucevan le stelle"), *extra]}, importers={"dnb": Holding})
    return recording_of(conn, "v"), recording_of(conn, "h")


def credit(conn, external_id, person_id, method, role="performer", position=1, name="Caruso"):
    conn.execute("insert into mention_person (mention_id, position, name_as_credited, person_id, role_category,"
                 " link_method) values (%s, %s, %s, %s, %s, %s)",
                 (mention_of(conn, external_id), position, name, person_id, role, method))


def work_link(conn, external_id, work_id, status="candidate"):
    conn.execute("insert into mention_work (mention_id, work_id, status, method, build_version)"
                 " values (%s, %s, %s, 'test', 't')", (mention_of(conn, external_id), work_id, status))


def test_same_matrix_on_two_labels_is_a_pair_with_title_evidence(catalogue_db):
    v, h = tosca(catalogue_db)
    assert (scope_of(catalogue_db, v), scope_of(catalogue_db, h)) == ("label:14", "gramophone")
    a, b = sorted((v, h))
    assert candidate_pairs(catalogue_db) == [(a, b)]

    [e] = pair_evidence(catalogue_db, [(a, b)])
    assert (e.a, e.b) == (a, b)
    assert (e.scope_a, e.scope_b) == (scope_of(catalogue_db, a), scope_of(catalogue_db, b))
    assert e.title >= 0.15
    assert e.performer is False and e.work is False


def test_pair_evidence_of_no_pairs_is_empty(catalogue_db):
    assert pair_evidence(catalogue_db, []) == []


def test_same_family_subscopes_never_pair(catalogue_db):
    # 'gramophone' and 'gramophone/zonophone' are one family: never a pair. Decca is another.
    v, h = tosca(catalogue_db, rec("z", "HMV", "A 8346", "E lucevan le stelle"),
                 rec("d", "Decca", "A 8346", "E lucevan le stelle"))
    z = catalogue_db.execute("insert into recording (matrix_key, family, prefix, number, suffix)"
                             " values ('gramophone/zonophone|A|8346|', 'gramophone', 'A', '8346', '')"
                             " returning id").fetchone()["id"]
    catalogue_db.execute("update mention set recording_id = %s where id = %s", (z, mention_of(catalogue_db, "z")))
    d = recording_of(catalogue_db, "d")

    pairs = candidate_pairs(catalogue_db)
    assert tuple(sorted((h, z))) not in pairs
    assert set(pairs) == {tuple(sorted(p)) for p in [(v, h), (v, z), (v, d), (h, d), (z, d)]}


def test_label_scopes_of_different_labels_pair(catalogue_db):
    # 'label:<id>' scopes of two different labels are different families.
    v, h = tosca(catalogue_db)
    catalogue_db.execute("update recording set matrix_key = 'label:59|A|8346|' where id = %s", (h,))
    assert candidate_pairs(catalogue_db) == [tuple(sorted((v, h)))]


def test_raw_keys_never_pair(catalogue_db):
    load_records(catalogue_db, {"dnb": [rec("v", "Victor", "T. M 52462", "E lucevan le stelle"),
                                       rec("h", "HMV", "T. M 52462", "E lucevan le stelle")]}, importers={"dnb": Holding})
    keys = [r["matrix_key"] for r in catalogue_db.execute("select matrix_key from recording")]
    assert len(keys) == 2 and all("|raw:" in k for k in keys)
    assert candidate_pairs(catalogue_db) == []


def test_empty_prefix_never_pairs(catalogue_db):
    load_records(catalogue_db, {"dnb": [rec("v", "Victor", "8346", "E lucevan le stelle"),
                                       rec("h", "HMV", "8346", "E lucevan le stelle")]}, importers={"dnb": Holding})
    assert recording_of(catalogue_db, "v") != recording_of(catalogue_db, "h")
    assert candidate_pairs(catalogue_db) == []


def test_key_without_mentions_never_pairs(catalogue_db):
    v, _ = tosca(catalogue_db)
    catalogue_db.execute("insert into recording (matrix_key, family, prefix, number, suffix)"
                         " values ('decca|A|8346|', 'decca', 'A', '8346', '')")
    assert candidate_pairs(catalogue_db) == [tuple(sorted((v, recording_of(catalogue_db, "h"))))]


def test_paging_keeps_all_pairs_of_one_recording_together(catalogue_db):
    v, h = tosca(catalogue_db, rec("d", "Decca", "A 8346", "E lucevan le stelle"))
    ids = sorted((v, h, recording_of(catalogue_db, "d")))
    all_pairs = [(ids[0], ids[1]), (ids[0], ids[2]), (ids[1], ids[2])]
    assert candidate_pairs(catalogue_db) == all_pairs

    first = candidate_pairs(catalogue_db, limit=1)
    assert first == all_pairs[:2]                       # both pairs of the lowest a
    assert candidate_pairs(catalogue_db, after=first[-1][0], limit=1) == all_pairs[2:]
    assert candidate_pairs(catalogue_db, after=ids[1]) == []


def test_shared_performer_and_work_are_evidence(catalogue_db):
    v, h = tosca(catalogue_db)
    caruso = catalogue_db.execute("insert into person (name) values ('Caruso, Enrico') returning id").fetchone()["id"]
    credit(catalogue_db, "v", caruso, "authority", role="vocal")
    credit(catalogue_db, "h", caruso, "unique_name")
    work = catalogue_db.execute("insert into work (title, origin, status) values ('Tosca', 'local', 'candidate')"
                                " returning id").fetchone()["id"]
    work_link(catalogue_db, "v", work)
    work_link(catalogue_db, "h", work, status="confirmed")

    [e] = pair_evidence(catalogue_db, [tuple(sorted((v, h)))])
    assert e.performer is True and e.work is True


@pytest.mark.parametrize("method", ["recording_context", "dominant_name", "title_person", "disc_side"])
def test_derived_person_link_is_not_evidence(catalogue_db, method):
    v, h = tosca(catalogue_db)
    caruso = catalogue_db.execute("insert into person (name) values ('Caruso, Enrico') returning id").fetchone()["id"]
    credit(catalogue_db, "v", caruso, "authority")
    credit(catalogue_db, "h", caruso, method)

    [e] = pair_evidence(catalogue_db, [tuple(sorted((v, h)))])
    assert e.performer is False


def test_non_performer_role_and_rejected_work_are_not_evidence(catalogue_db):
    v, h = tosca(catalogue_db)
    puccini = catalogue_db.execute("insert into person (name) values ('Puccini') returning id").fetchone()["id"]
    credit(catalogue_db, "v", puccini, "authority", role="composer")
    credit(catalogue_db, "h", puccini, "authority", role="composer")
    work = catalogue_db.execute("insert into work (title, origin, status) values ('Tosca', 'local', 'candidate')"
                                " returning id").fetchone()["id"]
    work_link(catalogue_db, "v", work)
    work_link(catalogue_db, "h", work, status="rejected")

    [e] = pair_evidence(catalogue_db, [tuple(sorted((v, h)))])
    assert e.performer is False and e.work is False


def test_evidence_uses_own_recording(catalogue_db):
    v, h = tosca(catalogue_db)
    pair = tuple(sorted((v, h)))
    [before] = pair_evidence(catalogue_db, [pair])
    # h's mentions are merged into v; they still belong to h's key.
    catalogue_db.execute("update mention set recording_id = %s, own_recording_id = %s where recording_id = %s",
                         (v, h, h))

    assert candidate_pairs(catalogue_db) == [pair]
    [after] = pair_evidence(catalogue_db, [pair])
    assert after == before
    assert after.title < 1.0                            # not v's title compared with itself


def test_title_compares_release_title_parts_without_accents(catalogue_db):
    # Like catalogue.linking.title_similarity: "A-side / B-side" part by part, accents ignored.
    load_records(catalogue_db, {"dnb": [rec("v", "Victor", "A 8346", "Recondita armonia / E lucevan le stelle"),
                                       rec("h", "HMV", "A 8346", "E lucévan le stelle")]}, importers={"dnb": Holding})
    [e] = pair_evidence(catalogue_db, candidate_pairs(catalogue_db))
    assert e.title == 1.0


def test_ensemble_name_link_is_no_evidence(catalogue_db):
    # #266: two recordings sharing only an ensemble linked by name get no performer evidence.
    v, h = tosca(catalogue_db)
    choir = catalogue_db.execute("insert into person (name, kind) values ('Chor X', 'ensemble') returning id"
                                 ).fetchone()["id"]
    credit(catalogue_db, "v", choir, "unique_name", role="ensemble", name="Chor X")
    credit(catalogue_db, "h", choir, "unique_name", role="ensemble", name="Chor X")

    [e] = pair_evidence(catalogue_db, [tuple(sorted((v, h)))])
    assert e.performer is False


def test_ensemble_authority_link_is_evidence(catalogue_db):
    v, h = tosca(catalogue_db)
    choir = catalogue_db.execute("insert into person (name, kind) values ('Chor X', 'ensemble') returning id"
                                 ).fetchone()["id"]
    credit(catalogue_db, "v", choir, "authority", role="ensemble", name="Chor X")
    credit(catalogue_db, "h", choir, "authority", role="ensemble", name="Chor X")

    [e] = pair_evidence(catalogue_db, [tuple(sorted((v, h)))])
    assert e.performer is True
