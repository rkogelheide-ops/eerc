# EERC: clear page levels, copy pass and English-first language switch

Status: design, agreed with the owner in conversation on 2026-12-03.
Branch: `feature/eerc-page-levels`.

## Intent

The start page (PR #18) and the footer and sources pages (PR #22) have had their
copy and UX pass. The pages visitors use most have not: search, record (today
"disc"), recording, person and the error page.

The owner's problem with them: **the levels are not clear.** A visitor cannot
tell what a record page is versus a recording page, where there is a hierarchy
and where there is not, and much of the content appears twice. The label and
catalogue-number normalisation (next data step) will merge records, but it does
not change the structure of the pages. So the structure can be fixed now.

At the same time the owner wants to develop the site English-first and hide the
language switch behind a flag. German copy is still revised in this pass, so that
German works again as soon as the flag is switched on.

## How the levels relate (the model the pages must explain)

```
Person ──credited on──▶ Recording (matrix) ◀──side A/B── Record (label + cat. no.)
                          │  one recording can be issued on several records
                          │  one record carries (usually) two recordings
                          ▼
                        Work (coming later)
```

Record and recording cross; they are not parent and child. Credits belong to the
recording (and, for sides without a matrix, to the side of the record).

**Data constraint that decides the hub:** a recording exists only through a
parseable matrix. Counts from 2026-12-02: about 97 % of BnF entries (69k) have no
matrix; 30k DNB and 172k Discogs entries have a matrix that does not parse.
These entries exist only as records. Lists therefore show records, or they would
silently drop hundreds of thousands of entries.

## Terminology (decided)

| Concept | English (lead) | German |
|---|---|---|
| The physical object: label + catalogue number, disc or cylinder | **record** | **Tonträger** |
| The musical event, identified by matrix (and take) | **recording** | **Aufnahme** |
| One source's description of something | **catalogue entry** (short: entry) | **Katalogeintrag** (kurz: Eintrag) |
| Person | person | Person |

Consequences:

- "Disc"/"Platte" disappears from all visible copy. Early recordings were also
  issued on cylinders (Pathé).
- Because "record" now means the object, it must never mean "data record" in
  visible copy. Column "Record ID", "The source no longer provides this record",
  "shows the records behind every answer" (start page) and similar become
  "entry"/"Eintrag".
- URLs and code identifiers stay as they are (`/disc/<id>`, `DiscPage`,
  `views.disc`). URLs must never break, and code names are generic by
  convention; only visible labels change.
- The start page's "Statements" column counts public mentions, i.e. **sides**
  as the sources describe them (a two-sided BnF entry counts twice). It keeps its
  number and gets an honest label ("Sides described" / "Beschriebene Seiten";
  exact wording builder's call). No change to `compute_figures`. Other visible
  uses of "statement" are checked and replaced with "entry" only where they
  really mean a source's entry. *(Designer's call.)*

## Approaches considered

- **A: record as hub (chosen).** Search and person pages keep listing records,
  so every entry is reachable. Each page type owns its own content; the record
  page shows its sides with per-side credits instead of a merged list; the
  recording page is the cross-catalogue comparison for one matrix. No data
  model change, only templates, views and copy.
- **B: recording as hub.** Lists show recordings. Sides without a matrix would
  need stand-in recordings: a data model change, not a UX task, and it would
  collide with the label and catalogue-number normalisation. Rejected.
- **C: both side by side** (search tabs for records and recordings). More
  surface and more explaining; the duplication stays. Rejected.

## Goals

1. Every piece of information has one home page type. The other page types link
   to it instead of repeating it.
2. Every page says at the top, in one short line, which level the visitor is on
   and how it relates to the others (e.g. "A record: one disc or cylinder, as
   issued under one label and catalogue number. Each side holds one recording.").
3. Consistent terminology (table above) in all visible copy, English and German.
4. Copy pass on search, record, recording, person and error pages in the voice
   of `.agents/product-marketing.md` (read it first; German uses "du", no
   pathos, claims only what exists).
5. Language switch behind a flag, English by default.

## Non-goals

- No data model change, no migration, no backfill.
- No new levels (works come later; the design must leave room for a "Work" line
  on the recording page but must not add one).
- No change to URLs, redirects of merged ids, or citation URL format.
- No rework of start, sources and footer pages beyond the terminology fixes.
- Entry pages: already gone (redirect to the record page since PR #28).

## Anti-goals

- A page that hides entries: nothing visible today may become unreachable.
- Claims about features that do not exist yet.
- Breaking any existing link (`/de/...` included).

## Who owns what

### Record page (`/disc/<id>`, "record" / "Tonträger")

Owns: label, catalogue number(s), year, **the sides**, where copies are held
and where to listen, the catalogue entries of the sources, citation of the
record.

- Header: label · cat. no., title, the level line.
- **Credits shared by all sides** (owner's decision, option c): credits that
  appear on every side (same person or comparable name, same role) are shown
  once above the sides, under "Performers" / "Composer / text". Discogs copies
  release-level credits onto every side, so this is the common case.
- **Sides**: one block per side. Each shows side letter (if known), matrix (linked
  to its recording when there is one), title as on the record, and only the
  credits that differ from the shared ones (often the composer). A record with
  one side shows all its credits in the shared block.
- Considered and rejected: full credits on every side (keeps the duplication),
  and credits only on sides without a recording (forces a click to see who
  performs).
- **Copies / listen**: as today ("Preserved in").
- **Catalogue entries**: source, entry id, link to the source catalogue. One
  table.
- **Cite this record.**
- Removed: the "Dates" section over all sides (dates go into the header year or
  the side). The merged credit sections are replaced by the shared block plus
  per-side differences.
- After the label/catalogue-number normalisation a record can hold entries of
  several sources. Sides are then grouped by side (or matrix), not listed per
  entry. The builder should write the grouping so that it already works for
  several entries per record (today: one entry per record in v1). Grouping key:
  recording id first, then normalised matrix, then side letter. Within one side
  block, credits of several entries merge per person with source codes, as on
  the recording page (reuse `_credit_entries`). *(Designer's call.)*

### Recording page (`/recording/<id>`, "recording" / "Aufnahme")

Owns: matrix and take, performers, composer/text, recording dates, and the
**comparison of what each source says** about this matrix.

- Header: matrix chip (with label, as today: matrix + label identify a
  recording), title, take, year, the level line. The "Cat. no." facts leave the
  header; catalogue numbers live in "Issued on". Citation and JSON-LD inputs are
  unchanged (they come from the view, not the header). *(Designer's call.)*
- Performers, composer/text, dates: as today (merged over sources with source
  codes; this is where the merge belongs).
- **Issued on**: the records this recording appears on, each linking to its
  record page (label · cat. no.). This is the only place records appear here.
- **Source comparison**: the existing source table (source, label, matrix as
  recorded, contributes, catalogue, title check). Source links go to the record
  page for that entry, as today.
- "Preserved in": moves to the record page as its home. The recording page
  shows a short "Listen" line only if any copy has a listen URL, linking to the
  record(s) that hold it. Builder: check that nothing about copies is lost.
- See also, citation, matrix key: stay.

### Person page

Owns: name, life dates, roles, authority ids, credited-as spellings, and the
list of their records.

- Level line explaining that the list shows records the person is credited on.
- Records list: as today (record rows). Copy of the column headers follows the
  terminology.

### Search

- Results: persons, then records (as today). Headings and hints follow the
  terminology ("Records" / "Tonträger").
- Placeholder and hint texts say what can be searched: title, performer, matrix,
  catalogue number.
- Empty state and truncation notes: copy pass.

### Error page

Today only a heading. Add one helpful sentence and a link to search and to the
start page, per status (404, 410, 500).

### Shared row list (`macros.row_list`)

Column header "Title as on the disc" and fallback text "Disc" follow the
terminology. Rows still link to the record page.

## Language switch flag

- New setting from the environment, e.g. `CATALOGUE_LANGUAGES` (comma-separated
  list of enabled languages). Name is the builder's call; it must follow the
  existing config pattern in `catalogue/web/__init__.py` and be documented in
  README.
- **Unset means both languages, exactly as today.** English-only is opt-in by
  setting it to `en`. This keeps the existing `/de/` tests valid; new tests cover
  the English-only mode. Local `compose.yaml` and the staging app settings set
  `en`, because the owner develops English-first. *(Designer's call.)*
- The plan includes the Terraform/app-settings edit for staging, but applying it
  waits for the owner's OK.
- Only English enabled:
  - Language negotiation always returns `en` (cookie and Accept-Language
    ignored).
  - The switch in the header is not rendered; no `hreflang` alternates for
    disabled languages.
  - Any `/de/...` URL redirects (302, so it can come back) to the same path under
    `/en/...`, query string kept.
  - `/language/de` redirects to the English target.
- Both enabled: behaviour exactly as today.
- Default language when both are enabled stays as today (`de`); this design does
  not change it.

## Copy rules for this pass

- English is the lead language; German follows sentence by sentence in
  `messages.po` and is reviewed, not only translated. German uses "du".
- Use the copywriting / copy-editing skills and `.agents/product-marketing.md`.
- Every claim must be true today.
- Source names, matrix numbers and titles stay as the source records them.

## Constraints

- Tests: `docker compose run --rm test` (unit, integration, browser). In this
  worktree/session use an own project name if another session runs tests.
- Existing tests that assert visible copy will change with the copy; update them
  deliberately, not by loosening assertions.
- Accessibility as today: headings in order, `aria-labelledby`, lang attributes.
- Process (owner's standing rule): implementation plan first
  (superpowers:writing-plans), fresh reviewer at the end.

## Left to the builder

- Exact wording of level lines, headings and hints (within the voice guide).
- Layout of the side blocks on the record page (reuse existing CSS classes where
  possible).
- How the recording page links to listening copies held on its records.
- Name of the language setting.
