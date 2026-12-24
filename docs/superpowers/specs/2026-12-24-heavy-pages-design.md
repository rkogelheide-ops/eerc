# Heavy person and work pages without the page cache (#161)

## Intent

The heaviest person and work pages take seconds and some hit the website's 10 s statement
timeout (#161: "unbekannter Urheber" 500, Čajkovskij 10.3 s on every call, the work with the
most links 10.7 s on a cold call). Today the page cache hides this for page 1 of about 2,500
pages; page 2 onwards, every other page and every cache miss still run the full queries.

This is step 2 of the way forward in #284 (comment "Way forward", 2026-12-24): make the
heaviest pages fast enough without a cache, so that step 3 can remove the page cache and the
`prerender` job. The owner sees pre-rendering as fighting a symptom.

**Owner decisions (2026-12-24):**

- Optimise the existing queries with proportionate effort; decide **afterwards**, from the
  measured result, whether the build has to prepare finished lists per person and work
  (#284 option A). Ideally it does not.
- Approach: profile first, then fix the largest costs one at a time, with a time box (below).

## Goals

- The cases below answer with 200 under the 10 s statement timeout on a cold cache locally,
  with headroom (stop rule below).
- `perfcheck` (`catalogue/web/perfcheck.py`) gets cases for the person with the most public
  credits, Čajkovskij and the work with the most links, page 1 and the last page.
- A before/after table in #161 that lets the owner decide on #284 option A.

## Non-goals

- Read tables prepared by the build (#284 option A): decided after this work.
- Removing the page cache or the `prerender` job (#284 step 3).
- Search speed (#150) and disc and recording pages.
- Placeholder persons: done in #162 (no page, 410 without the page query).

## Anti-goals (a failure even if it gets faster)

- **A page shows something different.** Rows, their order, counts, credited-as names, role
  categories, the derived-performer and derived-work marks (#129), the works list and its
  disc counts must stay exactly as they are. Speed bought by changing what is shown is not
  this issue; if a fix would change output, it is brought to the owner first.
- A migration that backfills data, or a step that calls external services (AGENTS.md).
- Long writes or heavy queries on the local `catalogue` database while other sessions load
  the laptop (AGENTS.md, "One heavy database user at a time").

## Current state

- `get_person` (`catalogue/web/queries/persons.py`): `PERSON_PAGE_SQL` materialises **all** public
  mentions of the person (`pm`) to compute the disc count, credited names, the year to sort by
  and then the 50 rows of the page. Then `credits_by_mention` and `disc_rows` for the 50 rows,
  and `person_works` for the works list.
- The person's mentions come from `person_links_sql()` (`catalogue/recording_facts.py`): own
  credits `union all` derived performers (#129). The derived branch checks validity per row
  with four joins (`_VALID`: both mentions confirmed, same recording, origin source
  publishable, origin record not withdrawn). The slowdown of the prerender after #129
  (56 → 97 min on staging) points here, but is not measured yet.
- `person_works` counts public discs per work **live** for every composed work, including
  derived links (`work_links_sql()`). `work_figures` stores public discs per work but counts
  **own links only** (`catalogue/figures.py`, `WORK_FIGURES_SQL`), so it cannot replace the
  live count without changing the numbers shown.
- `get_work` (`catalogue/web/queries/works.py`): `WORK_PAGE_SQL` materialises all links of the
  work (own and derived), then the page; `_parts` counts discs of all parts below the work
  with `DISC_COUNTS_SQL`, also live.
- Indexes on the link tables exist for the person and work lookups (`mention_person_person`,
  `mention_derived_person_person`, `mention_work_work`, `mention_derived_work_work`).
- Measured so far (#161, 2026-12-13, before #129; prerender of build 17, 2026-12-22: 2,482
  pages, p50 1,053 ms, p90 4,312 ms, max 88,937 ms, 2 failed). No profile with buffers exists.

## Approach

**Approaches considered** (owner picked the first):

1. **Profile, then fix the largest costs in order, time-boxed (chosen).** Work only where the
   profile shows the cost; bounded effort; the result is the input for the option A decision.
2. A fixed list of rewrites without profiling: starts faster, but may optimise the wrong part,
   especially after #129, where it is unknown which part is expensive.
3. Indexes and planner settings only: the smallest change, but the page still reads every
   mention of the person to show 50 rows; likely not enough for Čajkovskij.

### 1. Fix the case list

At the start, pick the cases by query and write their IDs into #161, so before and after use
the same pages. `person_figures` and `work_figures` count own links only, so they would miss
pages whose cost comes from derived links (#129); the ranking therefore counts **own and
derived** public links, as the pages read them (`person_links_sql()`, `work_links_sql()`),
in one query per kind with `statement_timeout` (builder's call):

- persons (placeholders excluded): ranks 1-5, Čajkovskij (person 48 in #161; check the ID
  still holds), ranks 50, 200, 1000, and the 3 persons with the most derived links;
- works: ranks 1-5, 50, 200, 1000, the 3 works with the most derived links, work 591520 from
  #161 (check) and the work `perfcheck` already picks as "most links";
- for each: page 1 and the last page.

Which pages were the 89 s maximum and the 2 failures of the build-17 prerender is not
recorded (the step kept only totals); the ranking above is meant to catch them.

### 2. Profile (measure work done, not time)

The laptop is often loaded by other sessions, so wall times are noise. The profile measures
what a query does, which hardly depends on load:

- `EXPLAIN (ANALYZE, BUFFERS)` of each statement a page runs (`PERSON_PAGE_SQL`,
  `credits_by_mention`, `disc_rows`' statements, `person_works`; `WORK_PAGE_SQL`, `_parts`,
  `_part_of`), with `set statement_timeout = '60s'`.
- The figures kept per case and statement: shared buffers (hit + read), rows of the largest
  nodes, and which node holds most of them.
- Before a profiling run: check `pg_stat_activity` on `catalogue`; if another long query runs,
  ask the owner. Only one profiling run at a time; cancel it when no longer needed.

### 3. Fix, largest cost first

One change at a time, each followed by the same profile of the case list. Candidates seen in
the code (the profile decides the order and whether each is needed):

- **Derived links:** filter by the person or work before the validity check, or make the
  check cheaper (e.g. avoid the per-row joins the planner cannot push down).
- **The works list of a person:** count only what is shown, or read counts from a stored
  figure **only if** that figure counts exactly what is shown today (own and derived links).
  Extending `work_figures` to derived links changes the search's work order too, so that is
  brought to the owner before it is done.
- **The page query:** read fewer columns and joins for all mentions (only what counting and
  sorting need) and join the rest (record, estimate, matrix) for the page's rows only.
- **Parts of a work:** the same as the works list.
- Indexes where the profile shows a sequential scan or a large sort that an index serves.

Rules for every change:

- **Same output.** Before the first change, the builder stores the page output of every case
  (the `PersonPage` / `WorkPage` objects as JSON, page 1 and last page) and compares after each
  change; any difference stops the change. The existing tests stay green.
- **Schema changes** go into a migration that only changes the schema (an index, no backfill).
  Build schemas are created by running the migrations (`rebuild/db.py`, `create_schema`), and
  stage A restores the b-tree indexes of its tables itself (`rebuild/stage_a.py`); only GIN
  indexes are deferred (`create_deferred_indexes`). So a migration index reaches every build
  with nothing added, but it is maintained during the B steps' mass updates and slows the
  build. Migrations run in one transaction (`catalogue/db/migrate.py`), so no
  `CREATE INDEX CONCURRENTLY`: the index is built during the deploy and blocks writes to live
  meanwhile. Each new index therefore gets an estimate (build time on a sample, size) in the
  #161 table. **New indexes are allowed when their measured cost is small** (owner decision,
  2026-12-24): an index that adds more than about 5 min to a full build (extrapolated from
  a sample) is brought to the owner first.
- No change to the build or the figures refresh unless the owner agreed (see works list).

### 4. Stop rule and time box

Stop when **every case loads under 5 s on a cold cache** locally (half the statement timeout;
builder's call, so a busy server still stays under 10 s), or after **six change-and-profile
rounds** (about 2 working days; builder's call, as an agent cannot count days), whichever
comes first. If the time box ends first, the table says which cases are
still slow and why; that is the input for #284 option A.

### 5. Timing for the record

Wall times (cold: first call after `docker compose restart db`; warm: median of five calls)
are measured once at the start and once at the end, in a quiet moment the owner agrees to
(no other session's tests or builds running): the builder asks the owner in the session and
waits for the OK; profiling (buffers) needs no quiet moment and goes on meanwhile.
Staging times follow with the next deploy.

## Results

A comment in #161 with one table: per case, buffers and cold/warm time before and after, and
per change which cases it helped. It ends with the builder's recommendation on #284 option A;
the owner decides there.

**Local figures decide option A** (owner decision, 2026-12-24): buffers and rows carry over
to other machines; only absolute times depend on the server. Before #284 step 3 removes the
cache, the same cases are timed on staging (B1ms); if they are too slow there, that is first
a question of the database tier (#175), not of option A.

## Done when

- The #161 cases (person with the most credits, Čajkovskij, work 591520 or its successor)
  answer with 200 under 10 s on a cold cache locally; the warm times are in a comment in #161.
- `perfcheck` has cases for the person with the most credits, Čajkovskij and the work with the
  most links.
- The before/after table and the recommendation on #284 option A are in #161.
- The page output of every case is unchanged.

## Left to the builder

- Which fixes, in which order, as long as the rules above hold.
- How the profiling and comparison scripts look; they need not be committed unless they become
  `perfcheck` cases.
- `perfcheck` targets for the new cases (from the measured end state, with headroom for
  laptop noise, as its other cases do).

**perfcheck's existing "most links" work** (`catalogue/web/perfcheck.py`, `_cases`) picks the
work by `count(*)` over `mention_work` and has a 1000 ms target that #161's figures suggest it
misses today. It stays as it is (builder's call): the new cases are added next to it. If the
end state still misses its 1000 ms, the #161 table says so; its target is changed only with
the owner's OK.
