# Composer Credits Filed as Performer: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Role-less credits whose person is the composer of the side's work become `composer` credits, marked as inferred, so performer queries no longer count composers.

**Architecture:** A schema-only migration adds `mention_person.role_basis`. A new module `catalogue/credit_roles.py` applies the rule in batches by mention id, writes only changed rows and undoes its own marks when they no longer apply. It runs as the job `classify-composer-credits` after `build-works`. `build-works` ignores inferred credits, so the rule cannot feed back into work linking.

**Tech Stack:** Python 3, psycopg 3, PostgreSQL 17, pytest; Docker Compose for tests.

**Spec:** `docs/superpowers/specs/2026-12-11-composer-credit-roles-design.md` (issue #102)

## Global Constraints

- Every commit message ends with `Refs #102` and the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- The migration changes the schema only: no `update`/backfill in it.
- The step writes only changed rows, commits per batch and logs progress via `catalogue.progress.Progress`.
- No full run on the local `catalogue` database without the owner's OK. Before any heavy query, check `pg_stat_activity` for other long-running queries (another session may be loading the DB) and set `statement_timeout`.
- Tests: `docker compose run --rm test pytest <path>`; in a worktree or parallel session, use `docker compose -p eerc-<worktree> run --rm test ...`.
- Values from the spec: `role_basis` allows only `'work_composer'`. The rule sets `role_category = 'composer'` and `role_term = 'composer'`. A reset sets `role_category = roles.role_category(None)` (`'performer'`), `role_term = roles.role_term(None)` (`None`) and `role_basis = null`.

## Review Focus

1. **A rejected work link** (`mention_work.status = 'rejected'`) must not make its composer an inferred composer credit. Test in Task 1.
2. **Two inferred credits** must not support each other under case (b). Only a credit with `role_basis is null` and `role_category = 'composer'` counts as "credited as composer on the same side". Test in Task 1.
3. **Composer as performer with a stated role** (Leoncavallo, `role = 'Piano'`, and also composer of the work) stays `instrumental`. Test in Task 1.
4. **After `rederive-credits`** rebuilt a side's credits (`role_basis` gone), a repeat run marks the same rows again and touches nothing else. Test in Task 1 (idempotence plus re-mark).
5. **`build-works` after classification** must see the same inputs as before: digest unchanged, side skipped, links unchanged. Test in Task 2.

---

### Task 1: Migration and the classification rule

**Files:**
- Create: `catalogue/db/migrations/016_credit_role_basis.sql`
- Create: `catalogue/credit_roles.py`
- Test: `tests/integration/catalogue/test_credit_roles.py`

**Interfaces:**
- Produces:
  - Column `mention_person.role_basis text check (role_basis in ('work_composer'))`, null by default.
  - `catalogue.credit_roles.RULE_BASIS = "work_composer"`
  - `catalogue.credit_roles.BATCH = 10_000`
  - `@dataclass ClassifyStats: mentions: int, marked: int, reset: int`
  - `classify_composer_credits(conn, *, mention_ids: Sequence[int] | None = None, dry_run: bool = False) -> ClassifyStats`

- [ ] **Step 1: Write the migration** `016_credit_role_basis.sql`. It adds only the column, with a header comment in the style of `015_*.sql` naming the spec and saying "Schema only; filled by catalogue.credit_roles". Add no index: the step reads by `mention_id`, which the primary key covers.

- [ ] **Step 2: Write the failing tests** in `tests/integration/catalogue/test_credit_roles.py`. Use the fixture `gnd_loaded` and the helpers `record`, `import_sides`, `mention_id` and `gnd_work` from `tests/works_helpers.py`. Move the `gnd_loaded` fixture from `tests/integration/catalogue/works/conftest.py` to `tests/integration/catalogue/conftest.py` so this file can use it. Where the helpers do not set `person_id`, `work.composer_person_id` or `mention_work`, set them with plain SQL in a local helper `side(conn, credits, work_id=None, status="candidate")`. That helper inserts a person per name, sets `person_id` on the credits and inserts a `mention_work` row. A credit given as `("Puccini, Giacomo", None)` is role-less.

```python
def cats(conn, mid):  # position -> (role_category, role_term, role_basis)
    return {r["position"]: (r["role_category"], r["role_term"], r["role_basis"]) for r in conn.execute(
        "select position, role_category, role_term, role_basis from mention_person where mention_id = %s", (mid,))}

def test_roleless_work_composer_becomes_composer(...):
    # Caruso (None), Puccini (None); work composer = Puccini
    stats = classify_composer_credits(conn)
    assert cats(conn, mid) == {0: ("performer", None, None), 1: ("composer", "composer", "work_composer")}
    assert (stats.marked, stats.reset) == (1, 0)

def test_same_side_stated_composer_case_b(...):
    # Puccini (None) and Puccini ("Komponist"), no work link
    assert cats(conn, mid)[0] == ("composer", "composer", "work_composer")

def test_stated_role_untouched_leoncavallo(...):
    # Leoncavallo ("Piano") and composer of the linked work
    assert cats(conn, mid)[0] == ("instrumental", "piano", None)

def test_no_person_untouched(...):           # role-less, person_id null -> stays performer
def test_composer_of_other_work_untouched(...):  # Puccini (None) on a side linked to a Verdi work
def test_rejected_link_does_not_count(...):  # work link status 'rejected' -> stays performer
def test_inferred_credits_do_not_support_each_other(...):
    # Puccini (None) twice on one side, no work link, no stated composer -> both stay performer

def test_reset_when_work_link_goes(...):
    classify_composer_credits(conn)
    conn.execute("delete from mention_work where mention_id = %s", (mid,)); conn.commit()
    stats = classify_composer_credits(conn)
    assert cats(conn, mid)[1] == ("performer", None, None) and stats.reset == 1

def test_repeat_run_writes_nothing_and_remarks_after_rederive(...):
    classify_composer_credits(conn)
    assert classify_composer_credits(conn) == ClassifyStats(mentions=1, marked=0, reset=0)
    conn.execute("update mention_person set role_category = 'performer', role_term = null, role_basis = null"
                 " where mention_id = %s", (mid,)); conn.commit()   # what rederive leaves behind
    assert classify_composer_credits(conn).marked == 1

def test_dry_run_writes_nothing(...):
    stats = classify_composer_credits(conn, dry_run=True)
    assert stats.marked == 1 and cats(conn, mid)[1] == ("performer", None, None)

def test_mention_ids_limits_scope(...):      # two sides, mention_ids=[first] -> only first marked
```

- [ ] **Step 3: Run the tests and make sure they fail**

Run: `docker compose run --rm test pytest tests/integration/catalogue/test_credit_roles.py -v`
Expected: FAIL (`ModuleNotFoundError: catalogue.credit_roles`).

- [ ] **Step 4: Implement `catalogue/credit_roles.py`**

The module docstring names the spec, the rule and the run order: after `build-works`, and again after `rederive-credits`. Walk all mentions by id in batches of `BATCH` (`m.id > last order by m.id limit BATCH`), or only `mention_ids` when given. Each batch runs two statements. The first marks credits that meet the condition and are not marked yet (`role is null and role_basis is null and role_category = 'performer' and person_id is not null`). The second resets credits marked with `RULE_BASIS` that no longer meet the condition. Count the rows each statement changed. Call `conn.commit()` per batch, or once `conn.rollback()` at the end when `dry_run`. Call `Progress("classify-composer-credits", total).advance(len(batch))` per batch. One condition, used for both statements:

```sql
exists (select 1 from mention_work mw join work w on w.id = mw.work_id
        where mw.mention_id = mp.mention_id and mw.status <> 'rejected'
          and w.composer_person_id = mp.person_id)
or exists (select 1 from mention_person c
           where c.mention_id = mp.mention_id and c.position <> mp.position
             and c.person_id = mp.person_id and c.role_category = 'composer' and c.role_basis is null)
```

Take the reset values from `roles.role_category(None)` and `roles.role_term(None)`, and pass them as parameters.

- [ ] **Step 5: Run the tests and make sure they pass**

Run: `docker compose run --rm test pytest tests/integration/catalogue/test_credit_roles.py tests/integration/catalogue/test_migrations.py tests/integration/catalogue/works -v`
Expected: PASS (the works tests pass too after the fixture move).

- [ ] **Step 6: Commit**

```bash
git add catalogue/db/migrations/016_credit_role_basis.sql catalogue/credit_roles.py tests/integration/catalogue/
git commit -m "Classify role-less work composer credits as composer" -m "Refs #102" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 2: build-works ignores inferred credits

**Files:**
- Modify: `catalogue/works/build.py:82-99` (`_credits`)
- Test: `tests/integration/catalogue/works/test_work_build.py`

**Interfaces:**
- Consumes: `classify_composer_credits` and `RULE_BASIS` from Task 1.

- [ ] **Step 1: Write the failing test** `test_inferred_composer_credit_does_not_change_build`. Use a side with a role-less Puccini credit whose linked work has `composer_person_id` = Puccini. Build, classify, then build again:

```python
first = build.build_works(conn)
before = links(conn, mid)
classify_composer_credits(conn)
again = build.build_works(conn)
assert links(conn, mid) == before
assert again.skipped_unchanged == again.mentions and again.rows_written == 0
```

- [ ] **Step 2: Run it and make sure it fails**

Run: `docker compose run --rm test pytest tests/integration/catalogue/works/test_work_build.py -k inferred -v`
Expected: FAIL (the side is rebuilt, because the new composer credit changed its digest).

- [ ] **Step 3: Implement.** In `_credits`, add `and mp.role_basis is null` to the where clause. That way inferred credits never count as authoring input. Add a one-line comment that names the feedback loop it prevents.

- [ ] **Step 4: Run the works tests**

Run: `docker compose run --rm test pytest tests/integration/catalogue/works -v`
Expected: PASS.

- [ ] **Step 5: Commit** (message `Keep inferred composer credits out of the work build`, plus the Refs and Co-Authored-By lines).

### Task 3: Job command, workflow and docs

**Files:**
- Modify: `catalogue/credit_roles.py` (add `main`)
- Modify: `catalogue/jobs.py` (docstring list, `_classify_composer_credits`, parser)
- Modify: `.github/workflows/catalogue-job.yml` (comment list line ~32, `options` line ~59)
- Modify: `docs/operations.md` (works order, around lines 132-142), `README.md` (works paragraph, line ~129)
- Test: `tests/integration/catalogue/test_jobs.py`

**Interfaces:**
- Consumes: `classify_composer_credits` from Task 1.
- Produces: `catalogue.credit_roles.main(argv: list[str] | None = None) -> ClassifyStats` with `--sample N` and `--dry-run`, plus the job command `classify-composer-credits [--sample N] [--dry-run]`.

- [ ] **Step 1: Write the failing test** in `test_jobs.py`, in the style of the existing `build-works` job test there. Running `classify-composer-credits --dry-run` through the jobs entry point exits 0 and writes nothing. Running it without flags marks the fixture credit.

- [ ] **Step 2: Run it and make sure it fails**

Run: `docker compose run --rm test pytest tests/integration/catalogue/test_jobs.py -k classify -v`
Expected: FAIL (`invalid choice: 'classify-composer-credits'`).

- [ ] **Step 3: Implement.** `main` mirrors `catalogue.works.build.main`: it draws the sample with `order by random() limit N` over `mention`, holds `pipeline_lock(conn)` (also for a dry run) and prints the stats. The jobs wrapper mirrors `_build_works`. Add the command to the workflow's `options` and comment list. In `docs/operations.md`, put the step into the order after `build-works` and into the list "after every import / `rederive-credits` / `person-names`". In `README.md`, give it one sentence in the works paragraph.

- [ ] **Step 4: Run the tests**

Run: `docker compose run --rm test pytest tests/integration/catalogue/test_jobs.py tests/unit/test_workflows.py -v`
Expected: PASS.

- [ ] **Step 5: Commit** (message `Add classify-composer-credits job`, plus the Refs and Co-Authored-By lines).

### Task 4: Runtime estimate and owner review on the local database

Runs only after the owner's OK, with no other load on the local `catalogue` database.

- [ ] **Step 1: Check the load.** Run `select pid, now()-query_start, left(query,60) from pg_stat_activity where state='active' and pid<>pg_backend_pid()`. If anything runs longer than a few seconds, stop and ask the owner.

- [ ] **Step 2: Apply the migration locally** with `docker compose run --rm catalogue python -m catalogue.db.migrate` (or the project's usual migrate command from the README). Expected: `applied 016_credit_role_basis.sql`.

- [ ] **Step 3: Measure on a sample.** Run `python -m catalogue.credit_roles --sample 10000 --dry-run` and note the time and the stats. Extrapolate to the number of mentions and put the estimate in a comment on #102. The job must stay below 3 hours on staging; if it does not, split it by id range before going on.

- [ ] **Step 4: Prepare the owner review.** Run the sample without `--dry-run` (it writes only those ~10,000 sides). Collect the before/after counts per `role_category` for the sample. Pick 20 random marked credits and show each with source, record title, `name_as_credited`, the work (title, composer) and which case, (a) or (b), applied. Present the rows to the owner, following the memory rule "review cases with context".

- [ ] **Step 5: Check the reference cases** from #100 on the sample's sides, or with `mention_ids` limited to them. Puccini drops out of the performers of "E lucevan le stelle". The credits of Caruso and Leo Blech are unchanged.

- [ ] **Step 6: Post the numbers and the owner's verdict** as a comment on #102. A full local run and the staging rollout happen only after the owner says so.
