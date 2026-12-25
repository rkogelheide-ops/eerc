# Test data through the rebuild stages (#234)

## Intent

Production builds the catalogue with `rebuild` (stage A, then the B stages). The tests still load
their data with the old incremental import `run_import` (`catalogue/importers/flow.py`), which no
production path runs any more. Tests should load data the way production does, so they check the
code that actually runs, and so #236 can delete the old import path.

## Goals

- No test calls `run_import` or `import_sides`/`load_fixtures` built on it.
- Tests load source records through stage A (and B1, B2 where the old flow did that work) on the
  test schema.
- Rule tests that today live in the import tests (one mention per parsed key, issue rows, side
  mentions, ...) keep running, now against stage A.
- The full suite (`docker compose run --rm test`) passes.

## Non-goals

- Deleting `run_import`, `_import_batch`, the works `load`/`build` commands, hand-made link
  decisions or unused modules: that is #236.
- Moving tests that exercise old-only functions (`catalogue.works.build.build_works`,
  `catalogue.merge_recordings.merge_recordings`, `merge_recordings_report`) onto the stage
  functions. Here they only get the new loader; #236 removes those functions and decides per test
  whether it moves to the stage tests or goes.
- A full build per test or one shared fixture build for all tests (see Approaches).

## Anti-goals

- Tests that pass only because the loader differs from production (e.g. a test-only shortcut that
  writes rows stage A would not write).
- A noticeably slower suite without saying so: the loader's cost is measured (see Constraints).

## Approaches

1. **Swap only the load step (chosen by the owner).** A test helper runs stage A, then B1, on the
   test database's `public` schema. Tests keep their structure (truncate, load, call the function
   under test, assert).
2. A full build per test with `build_through`/`build` into `build_<n>`: closest to production, but
   about 350 tests would each run every stage, and tests that insert hand-made rows between
   loading and asserting do not fit.
3. One shared fixture build for all tests: fast, but tests lose their hand-made single cases; a
   rewrite of most tests.

## Design

### Loader helper

In `tests/rebuild_helpers.py`:

```python
def load_records(url, sources, *, importers=None, stages=("b1",)) -> None:
    """Load sources ({code: [SourceRecord]}) into the test database's public schema as a build
    does: stage A, then the given B stages."""
```

- Stage A runs with `run_stage_a(url, "public", sources, workers=1)`. The test's own connection
  must have committed before; stage A uses its own connection and commits.
- `stages` lists the B stages to run after A, in build order, on a fresh connection to `public`.
  Default `("b1",)`: the old flow linked recordings, which is B1's job now.
- Repeated calls in one test add records: stage A starts record and mention ids at 1 today
  (`_Writer.next`). The builder changes the start to the table's sequence, as it already is for
  discs and recordings, so a second call does not collide. A fresh build schema starts at 1 either
  way, so production is unchanged.

### Custom importers

The works tests use a minimal importer (`tests/works_helpers.Sides`, source code `discogs`).
`run_stage_a` gets an optional `importers: dict[str, module] | None` that overrides the importer
per source code (default `IMPORTERS`). With `workers=1` no pickling is needed; with a pool the
default stays. `import_sides` becomes `load_records(url, {"discogs": records}, importers={"discogs":
Sides})`.

### Web test data

`load_fixtures(conn)` in `tests/catalogue_web_data.py` becomes stage A on the fixtures, then B1
and B2 (persons). B2 starts with today's `create_persons_from_hints` + `resolve_credits` and then
adds Wikidata IDs, dates, names and name links. It runs with an empty authority store in a
temporary folder, so no made-up GND names enter the web data (`make_fixture_store` would add
them). Hand-made rows (`add_statement`,
`add_person`, ...) stay as they are: they write rows directly and do not use `run_import`. Web
tests whose expectations change because B2 does more than the two old calls are adjusted to what
B2 writes; each such change is listed in the PR.

### Tests per module

- **Removed (incremental behaviour only):**
  - `test_import_runs.py`: partial/complete run withdraws, reappearing record, decision for a
    vanished matrix, failed run, batches before a failure.
  - `test_import_flow.py`: second identical run, confirmed/rejected decision survives, run stats,
    changed payload keeps disc, re-import replaces issue rows.
  - `test_sbn_import.py`: repeat import changes nothing.
- **Moved to `tests/rebuild/test_stage_a.py`** (rules of the derivation, now checked through stage
  A): the remaining tests of `test_import_flow.py`, plus from `test_import_runs.py` duplicate
  external id counts once and same unparseable value twice in one record, plus
  `test_sbn_import_runs`. A test already covered by an existing stage A test is dropped instead of
  duplicated.
- **Moved to `tests/rebuild/test_stage_b_recordings.py`:** withdrawn mention is not an anchor
  (withdrawal set with an update, as production data would have it).
- **Loader swapped, test unchanged otherwise:** all other modules that call `run_import`,
  `import_sides` or `load_fixtures` (persons, recording/catalog evidence, quality sample, label
  propose, pipeline, jobs, person duplicates report, cce measure, merge recordings and its report,
  the works tests, the web and e2e tests). Tests in these modules that call the old link decisions
  (`record_decision`) are left for #236, which removes that code.

### Constraints

- Stage A drops and restores indexes and constraints on every call. On the test database that is
  cheap, but it is measured: the suite's time before and after goes into the PR. If the suite gets
  more than about 20 % slower, the builder adds a parameter that skips the drop/restore for small
  loads and says so in the PR.
- No migration, no new dependency. The only production changes are the `importers` parameter and
  the id start in stage A.
- Tests run in parallel sessions under their own Compose project (`docker compose -p eerc-<name>`).

## Left to the builder

- The order of the module moves (one module per commit).
- Exact names of moved tests.
- Whether a moved rule test is already covered by an existing stage A test.
