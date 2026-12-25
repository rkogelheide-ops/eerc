# GND Type Kinds Implementation Plan

**Goal:** A person row whose GND record is a `CorporateBody` gets kind `ensemble` (reason `gnd_type`); a `Family` stays a person.

**Spec:** `docs/superpowers/specs/2026-12-25-gnd-type-kinds-287.md` (decided 2026-12-25).

**Constraints:** branch `docs/gnd-type-kinds-design-287`, commits carry `Refs #287`. No build, no write to the local `catalogue` database, no migration. Locally only DB-free unit tests; the integration and rebuild tests run afterwards in the owner's session.

## Steps

- [x] Unit tests in `tests/unit/catalogue/test_person_kinds.py`: CorporateBody makes an ensemble (also with life dates); Family, Person and other types leave the kind alone; no types leaves the rule unchanged; a placeholder wins; `gnd_types` reads the store's `gnd-profiles`. Run them and see them fail.
- [x] `catalogue/person_kinds.py`: `ENSEMBLE_GND_TYPES = {"CorporateBody"}`, `gnd_types(store, person)`, `decide_kind(..., gnd_types=())` with the new step after the placeholder and before life dates; `write_report(..., store=None)` and `report --store DIR`.
- [x] `rebuild/stage_b_persons.py`: `set_kinds(conn, placeholders=None, store=None)` passes the types; `run_persons` passes its store.
- [x] `catalogue/person_profiles.py`: `write_report` passes the types to `decide_kind`.
- [x] Unit tests pass: `python -m pytest tests/unit/catalogue/test_person_kinds.py tests/unit/catalogue/test_person_profiles.py -q`.
- [x] Integration and rebuild tests written (not run here): `test_set_kinds_makes_a_gnd_corporate_body_an_ensemble` in `tests/rebuild/test_stage_b_persons.py`, `test_report_reads_the_gnd_type_from_the_store` in `tests/integration/catalogue/test_person_kinds_report.py`, the families case in `tests/integration/catalogue/test_person_profiles_report.py::test_report_files`.
- [ ] Owner's session: run those tests under its Compose project.
- [ ] After the next build: B2 log shows about 295 more ensembles than build 19; `python -m catalogue.person_profiles report` lists only the odd cases and the two families in `types.csv`.
