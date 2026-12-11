# Works on the website: design

Issue: #69. Builds on the work level v1 (PR #44, spec
`docs/superpowers/specs/2026-12-02-work-level-design.md`, section "Website and API").

## Intent

The work level exists in the database (708,353 works, 1.3 M side-to-work links) but the
website does not show it. The point of the work level is that a researcher looking for a
piece finds **all** its recordings, including those under a translated title. This change
makes works visible: a work page, the work on the recording page, the works on a
composer's person page, and search by work title.

## Facts that shape the design (local DB, 2026-12-11)

- Every link in `mention_work` has status `candidate`; `work_link_decision` is empty. A
  candidate link is fully in effect: only `rejected` (from a hand decision) removes a link.
  The owner will not review links one by one; quality is raised by better build rules and
  measured on the test list (#67).
- Strength of a link is in `method`: `composer_exact` 190k (0.90), `composer_fuzzy` 47k
  (0.74), `parent_only` 9k (0.50), `title_only` 62k (0.40), `local` 1.02 M (local work).
- `title_kind`: original 1.31 M, translation 17k, contained_in 3k (no `arrangement` yet).
- Works: 347,802 GND (`authority`), 360,551 local (`candidate`). `composer_person_id` set
  on 104k works, `composer_text` on 327k. `work_person` is empty. `work_relation` holds only
  `part_of` (48,747 rows).
- Large works: Carmen 1,458 sides on 915 public discs, plus 23 parts with 653 more sides.
- Timings (cold cache): public discs of Carmen 0.46 s; parts with counts 15 ms; works of
  Verdi with counts 0.16 s; work-title substring "liebe" matches 9,497 titles / 15,334 sides.

## Goals

1. **Work page** `/<lang>/work/<id>` (plus neutral `/work/<id>` redirecting to the visitor's
   language, like recording/disc/person). Shows:
   - kicker "Work" with the anchor: GND (link to `https://d-nb.info/gnd/<id>`) or "found
     locally, no authority record" for local works;
   - title, composer (person link if `composer_person_id`, else `composer_text`), work type,
     catalogue number;
   - "Also known as": the work's other `work_title` titles (all kinds), distinct, without
     the shown title, capped with a fold like "Credited as". For local works this is mostly
     empty or the translations: a local work has one `as_recorded` row (its own title).
     Spellings the sides were recorded under are not collected for this line;
   - "Part of": the `part_of` chain upwards (Gianni Schicchi › Il trittico), linked;
   - "Parts" (owner's choice A): the child works (`part_of` pointing here) with their
     direct record counts, most first, linked. A child is listed when it or any work below
     it has a public record (616 works have parts but no link of their own, e.g. an opera
     only reached through its arias); such a child shows "parts only" instead of a count.
     The check is a recursive query over `work_relation`, depth-capped (e.g. 5);
   - "Records": the discs carrying a public side linked to this work, in the existing
     `row_list` with the `pager` (50 per page), sorted like the person page (year, then
     matrix). The heading count is the number of discs. Only direct links: records of the
     parts are reached through the parts list, not merged into this list.
   - Grouping of the records by how the title matched: sections "Original title",
     "Translated title", "In potpourris and medleys" (from `title_kind`; a disc goes into
     its best kind: original > translation > contained_in). A section only appears when it
     has rows; with only originals there is no sub-heading. Paging covers the whole list in
     this order (sections may continue across pages).
   - A note: links between records and works are made automatically and may contain errors.
   - A disc row is marked as a weak match (icon plus text, e.g. "matched by title only")
     when every link of its sides to this work has method `title_only` or `parent_only`.
2. **Redirects:** a merged work (`work_redirect`) answers 301 to the surviving work;
   `resolve_id` gets `work_redirect` as an allowed table. Unknown id: 404. A work with no
   public record still renders (title, anchor, parts) with "No published record is linked
   to this work yet."
3. **Recording page:** a line under the title, "Work: O mio babbino caro (Puccini) · from
   Gianni Schicchi", linked. Works are collected over the recording's public statements'
   mentions (not rejected), distinct; several works (potpourri) are listed comma-separated.
   The direct parent (`part_of`) is shown after "from". Weak-only links carry the same weak
   marker as on the work page.
   Links with `side_uncertain` (26 % of all links: the title names both sides, the side is
   unknown) are not in this line. They go into a second, quieter line: "On this record
   (side unknown): Habanera, Seguidilla", linked (owner's choice). A work that has both a
   certain and an uncertain link appears only in the first line.
4. **Person page:** a section "Works" when the person is `composer_person_id` of works with
   public records: title linked, record count, sorted by count desc then title. First 20
   shown, the rest in a `<details>` fold. Only person-linked works (works with the composer
   only as text do not appear; this gap shrinks with person normalisation).
5. **Search:**
   - A "Works" block above "Records", like "Persons": works whose titles match the input,
     with composer and record count, at most 20, ordered by whole-word match first, then
     anchor works before local, then record count.
   - The record list also finds discs whose side is linked to a work whose title matches
     (a new hit branch, rank after title matches and before names: `RANK_WORK`), limited by
     `MAX_HITS` like the other fuzzy branches and counted into `truncated`.
   - Matching, works block: like the Persons block, substring and trigram similarity on
     `work_title.normalized` (index `work_title_trgm`), input normalised the same way as
     the stored titles; candidates limited, then whole-word matches first. A typo or a
     partial word ("habaner") still finds the work here.
   - Matching, record-list branch: whole words only (all typed words in one work title),
     so a common word does not flood the list; limited by `MAX_HITS`.
   - The exact SQL is the builder's, within the timing constraint below.
6. **Languages:** all new strings in English with German translations (babel catalogue
   `catalogue/web/translations/de`), as for the other pages.

## Non-goals

- Editing, confirming or rejecting links on the website (waits for login).
- The JSON API.
- BnF/CCE anchors (v2/v3), `work_person` (empty), arrangements (no data yet).
- Merging records of parts into the parent's list (option B, rejected by the owner).
- A "works" entry in navigation or the start page.

## Anti-goals

- Marking every row "candidate": all links are candidates, so this would be noise.
- Hiding weak links: recall over precision; weak links stay visible, marked.
- A slow search: the new branch must not make a typical search noticeably slower.

## Constraints

- Pages are server-rendered Flask + Jinja, queries in `catalogue/web/queries/`, data
  objects in `catalogue/web/model.py`, reuse `row_list`, `pager`, `kicker`, `type_icon`.
- Public data only: every list filters with `PUBLIC_SQL`; links with status `rejected`
  are never shown.
- Timing: work page and person page under 1 s on the local full DB for the largest cases
  (Carmen, Verdi); search with a common word (e.g. "liebe") not more than ~0.5 s slower
  than today. `catalogue/web/perfcheck.py` gets the new pages.
- No migration expected. If an index is needed, it comes as a schema-only migration.
- Tests: unit/integration tests in the existing style (`tests/works_helpers.py`,
  `tests/catalogue_web_data.py`), browser test for the work page; full suite before PR.

## Approaches

1. **Chosen: extend the existing pages and the search union.** New route + query module
   `queries/works.py`, a work hit branch inside `_hit_branches`, a works block like the
   persons block. Reuses ranking, filters, paging and the disc row.
2. A separate work search (own results page): duplicates filters and paging, and splits
   results the user expects in one list. Dropped.
3. Client-side loading of large lists (JS): the site has no such pattern, and lists must
   work without JS and be crawlable. Dropped.

Choice of the how was handed to Claude by the owner.

## Decided with the owner

- Option A for parent works: direct records only, parts listed with counts.
- Candidate links are shown; a page note says links are automatic; only `title_only` and
  `parent_only` are marked individually.
- Local works get full pages, labelled as found locally.
- Side-uncertain links on the recording page: separate quieter line "On this record (side unknown)".
- Person page works list, search works block plus work-title hit branch, as above.

## Calls made by Claude
- "Also known as" from `work_title` only; recorded spellings are not collected.
- Parts: a child with no direct link but with linked descendants is listed ("parts only").
- Works block fuzzy like Persons; record-list branch whole words only.

- Disc counts (not recording counts) on the work page, to match the disc rows shown.
- Grouping by best `title_kind` per disc.
- Weak marker per disc only when all its links to the work are weak.
- 20 works on the person page before the fold; 20 works in the search block.
- `RANK_WORK` between title and name matches.

## Left to the builder

- The exact SQL for the work page, works list and search branch, within the timing limits.
- Wording of the notes and markers (short, plain, in the site's voice).
