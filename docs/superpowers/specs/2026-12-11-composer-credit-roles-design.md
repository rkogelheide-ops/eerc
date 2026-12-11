# Composer credits filed as performer: design

Issue #102 (refs #100). Status: approved approach A (owner, 2026-12-11).

## Why

Queries such as "who sang / played / conducted X" must not count the composer. The probe
in #100 found Puccini as a performer of "E lucevan le stelle". Needed by R4 (popularity vs.
house artists), R7 (women composers) and R8 (composer as performer).

## Findings (local full import, 2026-12-11)

- The fine categories already exist (`catalogue/roles.py`: vocal, instrumental,
  conductor, ensemble, accompanist). Where a source states a role, it is mapped.
- `role_category = 'performer'` has 1,486,469 credits; 1,473,289 of them have **no raw
  role at all** (Discogs 1,232,483, DNB 240,806). `roles._base_category(None)` returns
  `performer`.
- On classical Discogs releases the role-less artist field often holds the composer:
  all 462 role-less "performer" credits of Puccini come from Discogs (e.g. "Mi chiamano
  Mimì", "Vissi d'arte"); Verdi has 705.
- Role-less credits with a linked person: 653,335 belong to persons with only explicit
  performing roles elsewhere, 55,479 to persons with only composer roles, 314,861 to
  persons with both, 323,783 to persons with no other role.

## Decisions (owner, 2026-12-11)

- **Approach A:** a per-credit rule reclassifies only composer credits. Everything else
  without a stated role stays `performer` (meaning "performer, role not stated").
- **R8 uses stated roles only.** A composer counts as performer of a side only where a
  source states a performing role (Piano, Conductor, ...). Role-less composer credits are
  not kept as "possible" performer cases.

## Approaches considered

- **A. Per-credit composer rule (chosen).** Coarse, checkable, removes the main error;
  leaves Leo Blech's 446 role-less credits as `performer`.
- B. A plus inference from the person's profile (e.g. ≥ 90 % explicit conductor credits ->
  conductor). More coverage for R4, but an estimate needing review sets per threshold.
  Deferred to its own issue after A is measured.
- C. Filter at query time only. Cheap, but website, API and analyses would each repeat
  the rule and drift apart. Rejected.

## Rule

A credit is reclassified to `role_category = 'composer'`, `role_term = 'composer'` when

1. its raw `role` is null and its rule-derived category is `performer`, and
2. its `person_id` is set, and
3. either (a) the person is `work.composer_person_id` of a work linked to the same
   mention (`mention_work`), or (b) the same person is credited on the same mention in
   another position with `role_category = 'composer'`.

Case (b) is then a duplicate credit of the composer; it keeps its row and gets the
composer category like (a).

## Data model

New column, added by a schema-only migration:

```sql
alter table mention_person add column role_basis text
  check (role_basis in ('work_composer'));
```

`null` means "category derived from the raw role" (today's state). `'work_composer'`
marks a category set by this rule, so the website and analyses can tell stated from
inferred roles, and the rule can undo its own changes. No backfill in the migration.

## Step

A new data step `classify-composer-credits` (`python -m catalogue.jobs …`, module e.g.
`catalogue/credit_roles.py`):

- Runs after `build-works` (needs `mention_work`) and is safe to repeat.
- Sets rule hits that are not yet marked; resets marked rows that no longer qualify
  (a work link changed or was removed) back to `role_category(None)` / `role_term(None)`,
  `role_basis = null`. Writes only changed rows.
- Batched by `mention_id` range, one commit per batch, resumable; progress via
  `catalogue.progress.Progress`.
- Under the pipeline lock like the other writing jobs.
- `backfill_roles` and `rederive_credits` must not overwrite rows with
  `role_basis = 'work_composer'`; rederive on a mention drops and rebuilds credits, so the
  step must be run again afterwards (note in the step's docstring and `docs/operations.md`).

`build-works` reads composer credits to find works (`catalogue/works/build.py`, `_credits`).
It must ignore rows with `role_basis` set, otherwise the rule would change the build's
input and the build the rule's (feedback loop). Inferred credits are output only.

## Website

Uses `role_category` as today, so composers drop out of performer lists without query
changes. No visible marker for inferred roles in v1 (the column allows one later).

## Runtime

Not yet measured: the full-table count was stopped (another session had load on the
database). The plan's first task measures the step on a sample of about 10,000 mentions
and extrapolates before any full run; the job must stay below 3 hours on staging.

## Checks

- Unit tests for the rule on hand-made rows: (a), (b), role stated (untouched), no person
  (untouched), composer of a different work (untouched), reset after the work link goes.
- Reference cases from #100: Puccini no longer among performers of "E lucevan le stelle";
  Caruso, Leo Blech unchanged.
- Before/after counts per category on the sample, plus 20 random reclassified credits
  shown with record, title and work for the owner's review.

## Out of scope (own issues)

- Approach B (profile inference, e.g. Blech -> conductor): #108.
- Release-level Discogs artists propagated to the wrong track ("Holde Aida" credited to
  Puccini): an import error, not a role question: #109.
- Splitting `author` / `other`.
