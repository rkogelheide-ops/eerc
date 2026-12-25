# #266: ensemble name links are no merge or disc-candidate evidence; authority links stay.

import inspect

from catalogue import disc_candidates, merge_recordings_report, recording_evidence

CONDITION = "(mp.role_category is distinct from 'ensemble' or mp.link_method is not distinct from 'authority')"


def test_recording_evidence_excludes_ensemble_name_links():
    assert CONDITION in recording_evidence._PAIR_EVIDENCE


def test_disc_candidates_exclude_ensemble_name_links():
    assert CONDITION in disc_candidates._PERSON_SQL


def test_condition_is_null_safe():
    # role_category is nullable: a NULL role must stay evidence (not (NULL and ...) would drop it).
    assert "is distinct from 'ensemble'" in CONDITION and "not (mp.role_category =" not in CONDITION


def test_merge_report_query_uses_the_shared_condition():
    assert "ENSEMBLE_NAME_LINK_EXCLUDED" in inspect.getsource(merge_recordings_report)
    assert recording_evidence.ENSEMBLE_NAME_LINK_EXCLUDED == CONDITION
