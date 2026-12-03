# EERC: disc level (v1)

Status: approved by the owner on 2026-12-02; implemented on `feature/eerc-discs` (2026-12-03),
backfill moved into the job `backfill-discs`. Rehearsed on the local full import on 2026-12-03 (see "Risks and checks").

## Why

Today a search hit leads either to a recording page (`/recording/<id>`) or to a
"single entry" page (`/entry/<source>/<external_id>`). Which one depends only on
whether the source names a matrix number the normaliser can parse. Two BnF holdings
of the same kind end up on different page types:

- BnF ARK cb… "MIGNON : Elle est là, près de lui", Odéon, matrix `XXP 6487` →
  recording 311304.
- BnF ARK cb45419521k "1. Canción ; 2. Polo / …", Pathé X 3460, no matrix,
  digitised and listenable → entry page, "not linked to a recording".

For a visitor the distinction is meaningless; the owner calls it theoretical. The
cause is the data model: a `recording` exists only for a normalised matrix key
(`catalogue/importers/flow.py`, `_get_recordings`), and everything else is shown as
raw source data.

The underlying fact: catalogues (BnF, DNB, Discogs, SLUB) describe **discs** — a
published issue, identified by label and catalogue number, with its sides. The only
unambiguous unit is the **recording**, one disc side, identified by matrix (and take).
The two levels are many-to-many: one matrix appears on several discs in different
couplings, and different takes of the "same" recording were issued. Today's
catalogues gloss over this; EERC wants to make it visible.

The raw data already has this shape: one `source_record` is (mostly) one disc, its
`mention` rows are its sides (one per matrix; one for the whole disc when no matrix
is given). EERC has so far only evaluated the lower level.

Unmatched mentions on the local full import (2026-12-02): BnF 69k (97 % without
matrix), DNB 64k, Discogs 330k, SLUB 1.5k; about 200k of them carry a matrix the
normaliser cannot parse (matrix backlog, not part of this design).

## Working principle

The owner's rule for the EERC data model: it gets better step by step. A coarse
first pass that delivers results quickly beats a precise one that takes long; later
passes and later levels (works) refine it. Every level therefore gets stable IDs,
redirects on merge, a status per link and re-runnable normalisers from the start,
even if v1 uses little of it.

## Goals (v1)

1. **Disc as a first-class level** with a stable, public ID: table `disc`, page
   `/<lang>/disc/<id>`.
2. **Every source record belongs to exactly one disc.** In v1 each source record is
   its own disc; nothing is merged across records.
3. **No "single entry" pages and lists any more.** Every search hit and every row on
   a person page is a disc (or, for an exact matrix search, a recording). Old
   `/entry/...` URLs redirect (301) to the disc of that record.
4. **Discs first, recordings below** (owner, 2026-12-02): search results and person
   pages list discs; a disc page lists its sides and links each side with a known
   matrix to its recording page.
5. **Gaps are shown, not hidden.** A side without a matrix says so on the disc page.

## Non-goals (v1, later iterations)

- Merging records of different sources (or several records of one source) into one
  disc. Iteration 2: normalise label + catalogue number into a `catalog_key`
  (same pattern as `matrix_key`), merge exact matches, with link status and hand
  decisions; `disc_redirect` keeps merged IDs working.
- Understanding per-side catalogue numbers (Odéon `171032/171034`), country issues,
  reissues under the same number.
- Album sets (e.g. Columbia Masterworks MM-551, a Discogs release with several discs).
- Splitting matrixless both-side titles ("A / B") into sides. The work level design
  (`feature/eerc-works`, step "Parse titles") already plans this split per mention;
  the disc page can use it once it exists.
- A takes view ("which takes of a matrix are documented where").
- Moving copies from `mention` to the disc (see Constraints).
- Parsing more matrix formats (matrix backlog).

## Anti-goals

- Two different discs shown as one (a wrong merge is worse than a duplicate).
- Any existing public URL breaking (`/recording/<id>`, `/entry/...`, `/person/<id>`).
- Losing provenance: every statement on a disc page still shows its source, record
  ID and catalogue link.

## Constraints

- The local database holds a full import (several GB); the migration must work in
  place, without re-import, on local, staging and later prod. Never drop the volume.
- `source_record` rows are never deleted (only `withdrawn_at`), so a disc per record
  is stable across re-imports. A changed payload deletes and re-derives the record's
  mentions; the record and therefore its disc stay.
- DNB, BnF and SLUB copy record-level data (title, persons, copies) onto every
  mention of a record. A record with two matrices therefore has its copies twice;
  the disc page must de-duplicate copies (by institution, shelfmark, listen URL).
- Public visibility follows `PUBLIC_SQL` (publishable source, record not withdrawn).
  A disc is public if at least one of its records is.
- Performance: search and person pages must stay within the budgets of
  `docs/catalogue-frontend-perf.md` / `catalogue/web/perfcheck.py`.
- Project rules: English code and docs, German and English UI (`messages.po`),
  configuration from environment variables.

## Approaches considered

- **A. Own `disc` table (chosen by the owner).** `disc` with stable ID, each
  `source_record` points to its disc, `disc_redirect` for later merges. New disc page,
  search and person pages list discs, `/entry/...` redirects. Biggest of the three,
  but later merges only change assignments; IDs and URLs stay stable, and the
  project already knows the pattern from recordings.
- **B. The source record is the disc.** `/disc/<source_record.id>`, no new table.
  Smaller v1, but as soon as two records merge the disc needs its own identity: then
  A has to be built anyway and early URLs move, against the citability promise.
- **C. UI only.** Rename and restyle the entry page, regroup search. No disc
  identity, no hook for normalisation: the piecemeal fix the owner rejected.

## Design

### Data model (migration `009_discs.sql`)

```sql
create table disc (
  id          bigserial primary key,
  created_at  timestamptz not null default now()
);

alter table source_record add column disc_id bigint references disc(id),
                          add column title text;
create index source_record_disc on source_record (disc_id);
-- trigger: a new source_record without disc_id gets a new disc (before insert)
-- no backfill here: the job `backfill-discs` fills existing rows (see below);
-- `disc_id set not null` follows in a later migration once every environment ran it

-- Merged discs keep resolving: old id -> surviving id (HTTP 301). Unused in v1.
create table disc_redirect (
  old_id    bigint primary key,
  new_id    bigint not null references disc(id),
  merged_at timestamptz not null default now()
);
```

- The disc row holds no descriptive data in v1. Label, catalogue number, dates and
  persons are read from its public statements, like the recording page does (anchor
  rule: holding sources first, then lowest record id). Iteration 2 adds
  `catalog_key` and normalisation columns.
- **Disc title** (builder check, decided by Claude): `mention.title` is the record
  title for DNB, BnF and SLUB, but for Discogs it is the first track of the side
  (`discogs.py`, `derive`); the release title is only in the payload. So the
  migration adds `source_record.title text` (the record-level title as the source
  gives it). Importers get an optional `record_title(payload) -> str | None` in
  their contract (Discogs: `payload["title"]`; the others: the title they already
  put on every mention); `run_import` stores it on insert and on payload change.
  Backfill by the `backfill-discs` job: Discogs from `payload->>'title'`, the other
  sources from the title of the record's first mention. The disc head, search rows and
  person rows show the anchor record's `title`; side lines on the disc page show
  the side's own mention or recording title.
- Disc IDs come from their own sequence; they are not source record IDs (that would
  invite exactly the coupling approach B has).
- Backfill (changed 2026-12-03 to follow the AGENTS.md rule "migrations change the
  schema only"): a separate job `python -m catalogue.jobs backfill-discs` creates one
  disc per source record without one and sets its title, in batches by record id
  (set-based SQL per batch, one commit per batch), resumable (only rows with
  `disc_id is null`), with `catalogue.progress.Progress`. Runtime is measured on a
  sample of about 10,000 records and extrapolated before any full run. Until it has
  run, records without a disc are left out of disc lists and their entry URL answers
  404; the rollout runs it right after the migration. A later migration sets
  `disc_id not null` once every environment has run the job.

### Import

`run_import` creates the disc together with a new `source_record` (same batch, same
transaction). Changed or revived records keep their disc. Nothing else in the import
changes; recordings, linking and hand decisions stay as they are.

### Disc page `/<lang>/disc/<id>` (and neutral `/disc/<id>` → language redirect)

Resolves `disc_redirect` (301), 404 if the disc does not exist. If no record of the
disc is public: a short "withdrawn" note, as the entry page shows today.

Sketch:

```
┌──────────────────────────────────────────────┐
│ [ Pathé · X 3460 ]                           │
│ 1. Canción ; 2. Polo / 1. El paño moruno …   │
│ Label Pathé   Cat. no. X 3460   Date 19xx    │
└──────────────────────────────────────────────┘
SIDES
  –  Matrix not given (no source names it)
     (for a disc with matrices: one line per side:
      side A/B if known · matrix chip → recording page · recording title)
PERFORMERS / COMPOSER / TEXT    (merged per person, as on the recording page)
DATES                           (per source)
PRESERVED IN                    (copies, de-duplicated; listen links)
SOURCES                         (source · record ID · catalogue link)
CITE THIS DISC
```

- Sides: one line per public mention of the disc's records. A mention with a
  recording links to it (matrix chip, as elsewhere). A mention without a parsed
  matrix shows its raw matrix if any, else "Matrix not given". With several records
  per disc (iteration 2) sides are grouped by recording; v1 has one record per disc.
- The title in the head is the anchor statement's title (record title).
- Credits, dates and copies reuse the recording page's helpers (`_credit_entries`,
  copy rendering) over the disc's statements.
- Citation: same style as the recording citation, with label + catalogue number
  instead of the matrix.

### Recording page

- "Sources" table: the source name links to the disc of that statement's record
  (today: entry page).
- New section "Issued on" (de: "Erschienen auf"): the discs carrying this recording,
  label + catalogue number, linking to the disc pages. It replaces "Other side",
  whose content (other sides of the same records) is visible on the disc pages.
  Builder's call whether to keep the other-side matrices inline per disc.

### Search

- One result list "Discs" (de: "Platten") instead of "Recordings" + "Single entries".
  Hits are still computed per mention (`_hits` unchanged); each hit maps to the disc
  of its source record; a disc keeps its best rank.
- Row: label + catalogue number chip, title, performers, year, matrix chips of its
  sides (not separately linked; the row links to the disc), listen link as today.
- Filters per disc: label family from the anchor's label (`matrix_family`), year
  range over the disc's mentions, "listenable" if any copy is.
- Direct jumps (builder check, decided by Claude, following "discs first"):
  `parse_query` sets both `matrix_keys` and `catalog_norm` for number-like input, so
  one input can match both ways (perfcheck case "G&T 52034" is a catalogue number).
  Rule, no filter set:
  1. If the input has exact catalogue-number hits: exactly one disc → disc page;
     several → list. The matrix rule is not consulted.
  2. Otherwise, exactly one recording by exact matrix key → recording page.
  3. Otherwise the list.
  In v1 a catalogue number held by several sources gives several discs and thus a
  list; some inputs that redirect to a recording today become a list. Accepted;
  iteration 2 (disc merging) turns many of them into one disc again. Tests and the
  perfcheck cases are updated accordingly.
- The person hits above the list stay as they are.

### Person page

Rows are the discs on which the person is credited (via the credited mentions),
one row per disc, same row layout as search. Counts: "discs" instead of
"recordings" + "entries".

### Entry URLs

`/entry/<source>/<external_id>` and `/<lang>/entry/...` answer 301 to the disc of
that record (following `disc_redirect`), 404 for unknown records. Entry template,
`EntryPage` and `get_entry` are removed.

### Figures and start page

`public_figures` gets a `discs` column (count of distinct discs with a public
record); the start page and sources page show discs next to recordings and
statements. Wording on the start page and in source notes ("Single entries are
source statements not linked to a recording") is updated; texts in English and
German.

### Terms

English "disc", German "Platte". Recording stays "recording" / "Aufnahme". Every
new UI string in both languages.

## Order with the work level

The owner decided on 2026-12-02: the disc level comes before the work level. The
disc migration takes number `009`.

Order agreed on 2026-12-02, because the goal is to identify identical discs across
catalogues and v1 only provides the structure for it:

1. Disc level v1 (this design).
2. ~~Disc merging by shared matrices~~ — dropped as its own step on 2026-12-03. The
   owner decided that the levels stay apart: the same matrices (even the same
   coupling) on a different label are the same recordings on a different disc. Shared
   matrices are evidence inside step 3, never a merge rule on their own.
3. Disc merging by normalised label + catalogue number
   (`2026-12-02-label-catalog-normalization-design.md`): the same label and catalogue
   key is required; shared matrices, title, performers and date support it. Equal key
   plus support and nothing against → confirmed, otherwise candidate.
4. Work level. The work-level plan on `feature/eerc-works`
(written against recordings) must be revised afterwards: its migration number, and
its search, person-page and recording-page tasks, which then build on disc rows.

## Rollout

1. Implement and test on the branch (`docker compose run --rm test`).
2. Migrate the local full import; measure backfill runtime and the perfcheck.
3. Staging: run the migration via the catalogue job workflow (owner's OK first, as
   for every Azure action). No re-import needed.

## Risks and checks before implementation

- **Records per side.** v1 assumes one source record ≈ one disc. If a source
  catalogues each side as its own record, v1 shows half-discs until iteration 2
  merges them. Builder checks per source on a small sample (e.g. records sharing
  label + catalogue number within one source) before starting, and reports.
  **Checked on the local full import (2026-12-03)**, all public records with a
  catalogue number, label and number compared as letters and digits only:

  | Source | Records with cat. no. | Share label + number with another record of the same source |
  |---|---|---|
  | DNB | 323,392 | 271,201 (83.9 %), mostly in pairs (125,697 groups of 2) |
  | Discogs | 481,014 | 128,584 (26.7 %) |
  | BnF | 86,857 | 15,192 (17.5 %) |
  | SLUB | 6,983 | 1,105 (15.8 %) |

  What the pairs are, with real rows:
  - **DNB catalogues each side as its own record.** Odeon O-11756 "Odeon-Parade":
    record 382109791 is part I (Be 10109), record 382109805 part II (Be 10110).
    146,458 of 183,848 DNB pairs link to disjoint recordings. v1 shows these as
    half-discs.
  - **BnF: the same disc catalogued twice** (two copies). Euro-cord C 14 "Rapsodie
    slave", matrices PART 6170/6171, in ark:/12148/cb37876439r and cb45660707s.
  - **Discogs: versions of one disc as separate releases.** Vogue V. 3137 "Flamingo /
    Sleep", matrices King 9007/9018, as releases 372679 (1952), 20305162 (1954) and
    31919992 (no year).

  All three are cases for merging by label + catalogue number within one source
  (step 3 of the order). **Owner's decision (2026-12-03): roll out v1 as it is**, with
  half-discs for DNB; step 3 merges them, and `disc_redirect` keeps every disc URL
  working.
- **Migration and backfill runtime (local full import, 909,772 records):** migration
  009 took 42 s (mostly the index). The first backfill version took 3 min per 10,000
  records (planner read all records without a disc per batch); batching by id range
  brought it to 7 s per 10,000.
  Full backfill of 899,772 records plus the figures refresh: about 10 min.
  Figures afterwards: 905,403 public discs, 684,824 recordings.
- **Perfcheck after the backfill (local, 2026-12-03):** `get_disc` 8 ms; searches 32-277 ms
  (Caruso and Tauber near the 300 ms budget, one run 419 ms); `get_person` Caruso 94-239 ms
  against a 100 ms budget. `main` on the same database measured 82-195 ms for the same
  case in alternating runs, so the person page misses on this machine anyway; the disc
  version is about 20-40 ms slower on page 1 (more rows: discs instead of recordings).
  Watch it on staging.
- **Discogs releases that are album sets** become one "disc" with many sides in v1.
  Acceptable for v1; named on the disc page only if cheap.
- **Search performance** with the extra join to `source_record.disc_id`; perfcheck
  covers it.

## Left to the builder

Template and CSS details within the existing design language, query structure,
JSON-LD for the disc page (schema.org `MusicRelease` if cheap), exact German
wording of new strings, test split between unit, integration and browser tests.
