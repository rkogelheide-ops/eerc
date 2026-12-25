# #266: ensemble name links are no merge or disc-candidate evidence; authority links stay.

from catalogue import disc_candidates, recording_evidence

CONDITION = "not (mp.role_category = 'ensemble' and mp.link_method is distinct from 'authority')"


def test_recording_evidence_excludes_ensemble_name_links():
    assert CONDITION in recording_evidence._PAIR_EVIDENCE


def test_disc_candidates_exclude_ensemble_name_links():
    assert CONDITION in disc_candidates._PERSON_SQL


def test_merge_report_query_uses_the_shared_condition():
    import inspect
    from catalogue import merge_recordings_report
    assert "ENSEMBLE_NAME_LINK_EXCLUDED" in inspect.getsource(merge_recordings_report)
    assert recording_evidence.ENSEMBLE_NAME_LINK_EXCLUDED == CONDITION
