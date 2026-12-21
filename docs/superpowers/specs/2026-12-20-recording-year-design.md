# Recording year from all mentions of a recording (#129, step 1: dates)

Status: design, agreed with the owner on 2026-12-20. Issue #129, parent #100 (work order, package 4: dating).

## Intent

A source that describes a record without a recording year still describes the same performance as
every other mention of the same recording (same matrix, owner's model, #79). The year one source
gives belongs to the recording, so the other mentions may show it. This is the first step of #129:
dates only, coarse first (owner, 2026-12-20). Performers, place and work follow in their own designs.

The yardstick is gate group B (`python -m catalogue.gate`): reception curves need recordings dated to
one year. The website gains too: work and person lists show a year for rows whose own source gives none.

## Rules (decided)

- **Only recording facts.** The recording year is taken from the mentions' own years. Never from or to
  disc facts (catalogue number, label, issue, title spelling).
- **Earliest year wins (owner, 2026-12-20, option a).** Among the mentions of a recording with a precise
  year (`catalogue.clean.precise_years`: at most three calendar years, #221), the one with the smallest
  `year_from` gives the recording year (`year_from`, `year_to` of that mention). A recording is never
  younger than its earliest issue; later years are mostly reissues or deposits.
- **Only confirmed links give and get the year (my call, by the owner's evidence rule).** Stage B1
  (`catalogue.linking.evaluate_recording`) confirms a mention when its title agrees with the anchor's
  (or it is the anchor, or linked by hand); a mention on the same matrix key with a different title is
  only a `candidate` and may be a wrong key. Same matrix with the same title is enough evidence; a
  candidate neither gives nor receives the recording year.
- **Marked as derived, with its origin.** The recording stores which mention gave the year. Where a row
  shows the recording year instead of its own, it says so and names the source.
- **Never evidence for merging.** The recording year lives on `recording`, not in `mention.year_from`.
  Stage B4 (recording merges) and B5 (disc candidates, `catalogue/disc_candidates.py`, which reads
  `mention.year_from`) never read it, and the step runs after them.
- **Disappears on a split.** The build starts empty and computes the year from the final recordings, so a
  split recording gets its year from its own mentions only.

## Approaches considered

- **A. One year per recording (picked, owner 2026-12-20).** Columns on `recording`, one build step.
  The date is a recording fact, stored once; separate from `mention.year_from` by structure.
- B. Derived columns per mention (`mention.derived_year_from`, ...). Same value repeated on many rows,
  more writes, and the columns sit next to `year_from`, which B5 reads.
- C. A generic table of derived facts for dates, places, performers and works. Builds the general case
  before the coarse first step; generic values make the list queries harder and slower.

## Design

**Schema** (one schema-only migration, add first): on `recording`
- `year_from int`, `year_to int`: the recording year, null if no mention has a precise year;
- `year_mention_id bigint references mention(id) on delete set null`: the mention that gave it.

**Build step** `B7 recording years` in `rebuild/`, after B6 (year estimates, #227) and before `ids`/`indexes`
(`rebuild/build.py`, `docs/pipeline.md` table). One set-based statement: per `recording_id`, the
confirmed mention with a precise year and the smallest `year_from` (ties: the anchor order of
`catalogue.web.queries.recordings.ANCHOR_ORDER`, holding sources first, then the lowest record and
mention id); write only recordings that get a year. Withdrawn records do not count (same filter as the
website's `PUBLIC_SQL`). Logs counts (recordings with a year, of which dated only through another
mention). Runtime: measured on a sample build before the full build, extrapolated in the plan;
expected in the range of B1 (2 min on staging).

**Website** (work and person pages, `catalogue/web/queries/works.py`, `persons.py`, `macros.html`):
the year of a row is the earliest own year of its mentions as today; where none of its mentions has
one, the earliest recording year of its confirmed mentions' recordings, marked as derived. Display: the year in the year
column, followed by a marker with a text alternative, e.g. "1907*" where the marker reads
"Year from another entry for this recording (Discogs)" (English; German "Jahr aus einem anderen Eintrag
dieser Aufnahme (Discogs)"). The recording page is unchanged: it already lists the years of all its
mentions with their sources.

**Gate B** (`catalogue/gate/checks.py`, `year_counts`, `undated_count`): a recording reached through a
confirmed work-linked mention counts in its recording year when that is one year
(`year_to = year_from`); otherwise (candidate links, sides without a recording) the mention's own year
counts as today. The measured text adds how many recordings are dated only through another
mention, so the effect of this step stays visible.

## Non-goals of this step

- Search year filter and the disc page: they keep reading the mentions' own years (#225).
- Performers, place and work from other mentions (later steps of #129).
- Dates from outside the catalogue (matrix chronologies, discographies).
- Changing the recording page's year line (#65 handles it).

## Measure before building

Before the plan is executed: on the build 15 database (read-only, `statement_timeout`), for B1-B4 count
the recordings of each work that have no work-linked mention with one year but get one through another
mention of the same recording, and the year curves that result. The numbers go into #129.

## Done when

- Gate B rerun after the next build with the numbers in #100 and #129.
- Owner checked a sample of derived years (real rows: recording, own years per source, derived year).
- Rule documented in `docs/pipeline.md` (step B7) and on the work/person page marker.

## Addendum 2026-12-21: order of years, aligned with the year estimates (#227, PR #231)

This design predates #227. PR #231 already makes gate B and the work, person and search lists read
`record_year_estimate` (build step B6) for sides and discs without an own year. Both kinds of derived
year are used in one order, the first that exists wins:

1. **Own year.** Lists: the disc's earliest precise year of its public mentions (`dated_sql`, ranges of
   up to three calendar years included). Gate B: a one-year date on any work-linked side of the
   recording, as in #231.
2. **Recording year (#129).** Only through confirmed mentions. Lists show it with the "derived" marker
   and its source. Gate B counts it only when it is one year (`year_to = year_from`).
3. **Estimate (#227).** "ca. 1908", as in #231.

Consequences:

- An own year beats an earlier recording year (also in gate B). A recording whose linked sides carry
  different own one-year dates still counts in each of them, as before #129; the recording year only
  fills sides without one. This replaces the sentence in "Gate B" above that a confirmed mention always
  counts in its recording year.
- A recording year that is a range (1907–1909) shows as a range in the lists. In gate B it does not
  count, and the estimate is used if there is one, as #231 already does for an own range.
- `estimated_count` counts only recordings that have neither an own one-year date nor a one-year
  recording year; the new `derived_count` counts those dated through the recording year. Gate B's text
  names both.
- The disc page keeps #231's estimate until #225 brings the recording year there in the same order.
  Until then a disc without an own year can read "1907*" in a list and "ca. 1908" on its page.
- B7 runs after B6 and does not read the estimates; B6 does not read the recording year (estimates
  rest on own years only). Migration `026`, schema only.
- Runtime of B7 is measured on the full build 15 data in a transaction that is rolled back, instead of
  the 10,000-record sample (owner, 2026-12-21).

## Left to the builder

Names of functions and the step, the exact SQL, where the marker's CSS goes, the test data.
