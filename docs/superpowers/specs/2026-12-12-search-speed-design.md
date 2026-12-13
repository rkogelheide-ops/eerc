# Search in milliseconds (#98): design

Issue #98. Follow-ups in the same branch, each with its own design: #111 (cache read-only pages), #84 (slow phase after a staging start; to be solved on the B1ms tier, decided by the owner on 2026-12-12).

## Why

The owner's requirement: search times measured in seconds are not acceptable. The search must answer in milliseconds.

## What we measured (local full catalogue, 2026-12-12)

Warm cache, per part of `search()` (third run of each query):

| Query | hits | disc list | persons block | works block |
|---|---|---|---|---|
| liebe | 12,490 ms | 405 ms | 102 ms | 578 ms |
| Caruso | 61 ms | 72 ms | 372 ms | 400 ms |
| Tauber | 49 ms | 51 ms | 114 ms | 312 ms |
| babbino | 70 ms | 14 ms | 72 ms | 109 ms |
| La donna è mobile | 35 ms | 16 ms | 48 ms | 22 ms |
| Typic 1099 | 49 ms | 26 ms | 60 ms | 26 ms |

Two causes:

1. **Planner trap in the name branch** of `_hit_branches` (`m.id in (select mention_id from mention_person where name_as_credited ilike %s) limit %s`). Because of the `limit`, Postgres chooses a merge semi join that walks `mention_person_pkey` (4.08 million rows) and filters each row, instead of using `mention_person_credited_trgm`. For "liebe" (693 matching credits) that takes 14 s. With the subquery computed first (`with ... as materialized`) the same branch takes 64 ms.
2. **Live counts in the persons and works blocks.** `_persons` counts the public credits of up to 100 candidates (`count(distinct mp.mention_id)` per candidate); `search_works` counts the public discs of up to 100 candidate works. For popular persons and works that is thousands of rows per search. These numbers change only through data jobs.

The cold-cache case (first search after the database starts: "Tauber" about 10 s, "liebe" over a minute) is not part of this design; it belongs to #84.

## Goals

- Every search in `perfcheck` answers in under 100 ms (median, warm cache, local full data), including a common word ("liebe").
- Result content and order stay as they are, except that persons and works are ordered by counts from the last snapshot instead of live counts.

## Non-goals

- Cold cache, Azure tier, cache warming: #84.
- Page caching (HTTP headers, Cloudflare, data version): #111.
- New search features or a changed ranking.

## Anti-goals

- No full-text rebuild of the search (no precomputed search table per disc): more data competes for the 256 MB cache on B1ms and makes #84 worse.
- No capped or estimated counts ("1,000+"): the exact numbers are part of the catalogue's transparency.

## Approaches (owner picked A on 2026-12-12)

- **A. Targeted fixes plus precomputed counts (picked).** Fix the planner trap; store public credits per person and public discs per work in a snapshot that the pipeline writes; the search reads the snapshot instead of counting. Small change, largest effect, and the snapshot step is a natural place for the data version #111 needs.
- B. Precomputed search table per disc (one query instead of five branches): large rebuild after every data job, several hundred MB more data, worse cold start on B1ms.
- C. Fix the planner trap only and cap the counts: no new step, but a coarser person and work order and less exact numbers.

## Design

**1. Name branch.** Compute the matching credits first, so the trigram index is used whatever the `limit`: the subquery on `mention_person` becomes a materialized CTE (or an equivalent form the planner cannot flatten). Check the other branches with the same pattern (`m.id in (select ...) limit`, e.g. the work branch from `work_hit_condition`) with `EXPLAIN ANALYZE` on common words and fix them the same way if they show the same plan.

**2. Count snapshot.** Two new tables, written like `public_figures`:

- `person_figures (person_id primary key, public_credits)`: per person, the number of distinct public mentions credited to them (same rule as `_persons` today: `PUBLIC_SQL`).
- `work_figures (work_id primary key, public_discs)`: per work, the number of distinct public discs (`r.disc_id is not null`) with a side linked and not rejected (same rule as `search_works` today).

Separate tables instead of columns on `person`/`work`, so a refresh does not rewrite rows of the big, indexed tables. Only rows with a value of 0 are left out.

**3. Refresh.** `catalogue.figures.refresh_figures` also refreshes both tables. It writes only rows that changed (insert new, update changed, delete persons/works that no longer have public credits/discs), so a repeat run writes little. Runtime of the two counts on the full local data: persons 43 s, works 21 s (staging probably 2-5 min). The refresh logs progress per table.

`refresh_figures` already runs at the end of `import`, `renormalize`, `merge-recordings`, `merge-discs`, `link-unparsed`, `rederive-credits` and `backfill-discs`. The jobs that change person or work links without calling it yet also call it at the end: `persons`, `person-names`, `build-works`. A job command `figures` (refresh only) fills the snapshot the first time on staging and repairs it by hand.

**4. Website.** `_persons` and `search_works` join the snapshot instead of counting (`n_credits`/`discs` from the snapshot; a person or work missing from it counts as 0 and is left out, as today). While both snapshot tables are empty (fresh database, tests), they count live as today, like `public_figures`.

**5. Migration.** Migration 018 creates the two tables only (schema, no backfill). The first fill is the `figures` job.

**6. Perfcheck.** Search targets become 100 ms; new cases "liebe" (common word) and "Caruso" stays. The works-search target (`babbino`, 700 ms) becomes 100 ms too.

## Decided during implementation (2026-12-13)

- **Name branch order.** Over the cap of 1,000 name matches, the branch keeps the matching mentions with the lowest ids (`order by m.id`), so the same set shows on every request. Before, the set depended on the query plan (Caruso 913 discs on `main`, now 750; both flagged as truncated).
- **Typo fallback of the works block (owner, 2026-12-13).** Similar titles (pg_trgm `%`) are searched only when no work title contains the input. On the full data the fallback, which ran whenever fewer than 100 titles matched, added mostly noise ("La paloma", "Der Zauberer", "Die Räuber" for "Tauber"; "Baby", "Bambino" for "babbino") and cost 70-300 ms.
- **Common words stay above 100 ms.** After A, "liebe" takes about 1.2 s (was 13 s): title and work branch 130-250 ms each, ordering about 2,000 discs 270 ms. Getting there needs precomputed sort data per disc or the page cache (#111); #150 carries it, together with the unstable disc list of the title branch for common words (pre-existing on `main`).
- **Perfcheck targets.** On a laptop the same query varies by up to 3x, so 100 ms targets fail at random. The targets are regression guards: 300 ms for every search, 2 s for "liebe". #150 tightens them to 100 ms.

## Done when

- `python -m catalogue.web.perfcheck` passes every search case under 100 ms on the local full catalogue (warm), "liebe" included; numbers go into a comment on #98.
- The search results for the perfcheck queries are the same before and after (persons, works, discs; persons and works in the same order once the snapshot is fresh).
- Tests cover: the snapshot refresh (new, changed, removed rows), the live fallback while the snapshot is empty, and the name branch for a common word.
- `docs/pipeline.md` lists the `figures` job and the new refresh at the end of `persons`, `person-names`, `build-works`.

## Left to the builder

- The exact SQL form of the materialization, and the order in which the refresh writes.
- If a block still misses 100 ms after these changes: profile it, fix it if it is a plan problem, otherwise report the numbers on #98 before going further.
