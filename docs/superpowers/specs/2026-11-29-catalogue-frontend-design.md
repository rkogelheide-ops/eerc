# EERC: frontend design

Date: 2026-11-29. Status: draft for approval.
Context: `docs/BRIEFING_catalogue.md` (goal, principles, draft data model),
`docs/catalogue-phase0-report.md` (sources, coverage), `docs/HANDOFF_catalogue.md`.

## 1. Intent

The platform is the tool that would have helped the owner write their dissertation
on composers and sound recording 1900–1930 (Universität Hamburg, 2017). For that
work, recording data had to be assembled by hand from CHARM (Kelly, Gray, WERM),
the GHT label discographies, Johannesson's 78opera discographies and printed
discographies such as Flury. The dissertation's appendix tables are the model for
what the platform should produce automatically. Table 8, for example, lists all
recordings of "La donna è mobile" 1900–1914 by year, with title as on the disc
("O wie so trügerisch", "Comme la plume au vent"), performer, year (often
uncertain: "1902?", "1902-09?"), matrix number, catalogue number and label.

Leading question for visitors: *Which recording is this, who performs on it, and
where can I listen to it?* Primary audience: musicologists and others with an
interest in classical music and its history. The repertoire of the period is
mostly opera arias and other short pieces, because a side plays for a few minutes.

## 2. Goals, non-goals, anti-goals

Goals (first public version):
- Three central views: **work view**, **performer view**, **recording detail page**.
- Search that works by matrix number, catalogue number, person, work and title.
- Matrix numbers prominent everywhere, as written on the disc.
- Every page citable: stable URLs and a citation suggestion.
- German and English UI from the start.
- Mobile first; works well on a phone.
Non-goals for the first version:
- Review view. It waits for Keycloak (owner's decision, see 5.3). Until then,
  links not confirmed by an exact method stay candidates and are shown as such.
- Chatbot. Planned as a second layer on top of the three views: it answers from
  the catalogue only and every statement links to a detail page (briefing
  principle 6). The architecture must leave room for it; it is not built now.
- Automated audio analysis.
- User accounts for the public, comments, user contributions.
- Bulk data export (briefing phase 5). Only schema.org markup per page in v1.

Anti-goals (failure even if it technically works):
- Presenting unconfirmed links as facts.
- Counts or timelines that suggest completeness. The open sources show what
  *survives in library holdings*, not what was *recorded* (Kelly does the latter).
  Every count says what it is based on.
- Breaking a URL that someone has cited.
- Tracking visitors or loading third-party resources that send their IP addresses
  elsewhere.
- Copying or hosting audio (briefing principle 3).

## 3. Constraints

- Briefing principles 1–6 (no publication without licence, provenance per field,
  precision before completeness, LLM never a source of facts).
- Stack of this repo: Flask, psycopg (no ORM), PostgreSQL, plain HTML/CSS/JS,
  Azure Container Apps with staging and prod, configuration via environment variables.
- Legal (owner's assessment, not legal advice; to be checked before going live):
  - Imprint (§ 5 DDG) with the owner as a private person.
  - Privacy policy (GDPR). Data minimisation makes it short: no analytics, no
    consent banner (the language cookie is strictly necessary), self-hosted fonts,
    audio only linked (no embedded third-party players), short log retention, Azure
    EU region as processor.
  - Accessibility: WCAG 2.2 AA as the target, although probably not legally
    required for a private, non-commercial site.
  - Licence of the platform's own data: **CC BY 4.0**, with attribution to the
    platform name (not the owner's name). Source attributions are carried through
    (BnF Licence Ouverte requires attribution; SLUB, DNB, Discogs are CC0).

## 4. Approaches

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | Server-rendered pages with Flask + Jinja, a little JavaScript as enhancement | Indexable and citable by default, fast on phones, accessible, same stack as the repo. Rich interactive charts are more work. |
| B | Flask JSON API + separate JavaScript app (React/Vue) | Very interactive, but needs server-side rendering anyway for indexing and citations, which means a second runtime (Node), build and deployment. Too much for a read-mostly catalogue. |
| C | Pre-render all pages as static files | Cheap hosting and very stable URLs, but search, review view and the later chatbot still need a server, and every data change regenerates hundreds of thousands of pages. Two systems instead of one. |

The owner chose A.

## 5. Decisions

### 5.1 Concepts the views are built on

- **Matrix (recording):** one disc side. Central key, as in the briefing.
- **Einspielung / recording set:** several matrices that belong together: the same
  performers, the same recording series, usually the same album. It can be one
  aria on one side or an act on 18 sides. Each side says what it contains (for
  example "Act 2, continued"). The set may be partial (only act 2 recorded or
  surviving). Two kinds of gap are different statements and are shown differently:
  "side known from a source, no copy known" and "not recorded / unknown". Gaps
  inferred only from consecutive matrix numbers are shown at most as a hint.
- **Work with parts:** a tree, for example *Tannhäuser* → Overture, "Dich, teure
  Halle", "O du mein holder Abendstern". A recording links to the smallest
  matching part. Works come from GND work records and Wikidata, not from own
  cataloguing.
- **Arrangements:** a separate relation from a recording to a work, of type
  potpourri, arrangement or fantasia. Shown in their own section on the work page
  so they do not distort the counts of the original numbers.
- **Link status:** every link (recording ↔ recording across sources, recording ↔
  work, recording ↔ person) is *candidate*, *confirmed* or *rejected*, with method
  and confidence.

### 5.2 Candidates are shown, marked (owner's decision: option B)

Candidates appear in lists with the label "Zuordnung ungeprüft / unconfirmed
link". Counts and timelines show both numbers ("confirmed 31 / incl. candidates
44"). A filter hides candidates. Rejected links are never shown publicly.

### 5.3 Pages

**Start page.** One search field that recognises what was entered. Below it: a
short statement of what is in the catalogue (sources, counts, coverage), reusing the
source strip of the preview page. No marketing content.

**Search.** One field for everything:
- Input that looks like a matrix or catalogue number (`xPh 1855`, `2181h`,
  `G&T 52034`) is normalised with `catalogue.matrix.normalize_matrix` and matched
  on the key, the raw value and catalogue numbers; spelling variants are found via
  trigram similarity. If exactly one recording matches exactly, go straight to its
  detail page.
- Other input searches persons, works and titles (full text).
- Results grouped by kind (recordings, persons, works). Filters: label, period,
  "listenable".

**Work view** (for a work and for each part). The automated version of the
dissertation's table 8.
- Header: composer, work title in the UI language plus original, date, GND and
  Wikidata IDs.
- For a work with parts: list of parts, each with its number of recordings
  (confirmed / incl. candidates), expandable; then the arrangements section.
- For a part: list of recordings sorted by year (uncertain dates sorted by the
  earliest possible year, shown as written). Columns: year, title as on the disc,
  performer(s), Mx. no., cat. no., label, listen link, status. Recording sets
  appear as one row with the number of sides.
- Timeline: recordings per year, stacked by part on a work page. Uncertain dates
  are shown as a range (not as a point in one year). Always with the same data as
  a table next to or below it.
- Note on coverage under every count (library holdings, not total output).
- Unit of counting (owner's decision): a recording set counts as **one**
  recording, however many sides it has, as in the dissertation's tables. A set
  that covers several parts counts once for each part it covers. It counts as
  confirmed when its link to the work is confirmed.

**Performer view.** The classic discography, for example Caruso.
- Header: name, life dates, role(s), authority IDs (GND, Wikidata, VIAF, ISNI,
  MusicBrainz), pseudonyms ("appeared as …").
- Recordings in chronological order of recording date; without a date, in matrix
  order per label. Recordings of one session (same date and place) grouped.
- Same row layout as the work view, with a work column instead of a performer column.
- Pages for all roles: singers, instrumentalists, conductors, accompanists,
  orchestras and ensembles. Composers get a page that leads to their works.

**Recording detail page.** As much metadata as possible, each item with its source.
Reuses the dossier layout of the preview page (see 5.6).
- Header: matrix as written, large ("Mx. xxB 8238 · Odeon"), take, label, catalogue
  number(s), title as on the disc, work link with status, performers with roles,
  recording date and place with source, coupling (other side).
- Set context, if any: "side 3 of 8" with links to the previous and next side and
  to the set page.
- Sources table: source · label · matrix as recorded · what it contributes · link
  (listen or catalogue).
- Copies: holding institution with RISM siglum (D-LEdm, D-Dl, F-Pn, …), shelfmark,
  link to the digitised copy.
- Authority IDs of persons and work.
- Citation suggestion with copy button, in the format of the dissertation, for example:
  "Caruso, Enrico, Mattinata (Leoncavallo), G&T 52034, Mx. Nr. 2181h. In:
  ‹platform name›, ‹citable URL› (accessed 29.11.2026)." English variant
  accordingly.
- The normalised key (`gramophone|A|12942`) only as a small technical detail.
- schema.org `MusicRecording` as JSON-LD.

**Recording set page.** Header like a recording (performers, date, label, catalogue
number range, number of sides, complete or partial), then one row per side: side
number, matrix, content, listen link, copy.

**Review view (owner only, later).** List of candidates with the evidence side by
side (as in the "rejected" card of the preview page), confirm or reject with a
reason. Owner's decision: it is protected by Keycloak and is built only once
Keycloak is in place. Not part of the first version; the templates and status
pills are designed so it can reuse them.

**Legal pages.** Imprint, privacy policy, licence and attribution page (sources and
their licences, how to cite the platform), accessibility statement.

### 5.4 URLs and citation

- Platform name: not decided yet (owner). It is a configuration value
  (`PLATFORM_NAME`) with a placeholder, used in page titles, the citation
  suggestion, the CC BY attribution and the JSON-LD. It must be fixed before
  going live, because citations carry it.

- Every recording, set, person and work has a permanent numeric ID that is never
  reused.
- Paths are in English and have a language prefix: `/de/recording/12345`,
  `/en/recording/12345`, likewise `/set/…`, `/person/…`, `/work/…`. Both
  languages are indexable and linked via `hreflang`.
- Language-neutral form for citations: `/recording/12345` redirects to the
  language of the browser (or the language cookie). The citation suggestion uses
  this form.
- Readable shortcut: `/matrix/<label>/<matrix>` (for example `/matrix/gt/2181h`)
  redirects to the permanent ID.
- When two records are merged, the old ID redirects permanently (301) to the
  surviving one. Nothing is deleted.

### 5.5 Languages

Flask-Babel with gettext: strings marked in templates, `pybabel extract`, `.po`
files for `de` and `en`; dates and numbers formatted per language. Labels for roles,
work titles and parts come from Wikidata/GND in both languages where available.
Titles as on the disc are never translated.

### 5.6 Look and layout

- Reuse the design system of the preview page (copy in the repo:
  `docs/catalogue-preview.html`; it loads Google Fonts, which the real site must
  not do): colour variables with light
  and dark mode, Archivo (headings), Source Serif 4 (text), IBM Plex Mono (matrices),
  the matrix chip, the status pills (confirmed / candidate / rejected), the sources
  table, facts with their source, "listen" emphasised and "catalogue" plain,
  explanatory notes under a card.
- Fonts self-hosted (all three are under the SIL Open Font License).
- Mobile first: wide tables become compact blocks per row on small screens (matrix
  and year on top, then title and performer, then label, catalogue number and
  listen link). The timeline becomes a vertical list of years with bars. Search
  field always reachable at the top. Touch targets at least 44 px.
- Accessibility: semantic HTML, keyboard operation, sufficient contrast in both
  themes, a table alternative for every chart.

## 6. Requirements for the data model

The database model is designed in a separate session. To be handed over by the
owner. Compared with the draft in briefing section 6, the frontend needs:

1. **Work with parts:** `work` as a tree (parent work → part), with GND and
   Wikidata IDs and titles in German and English (plus original title).
2. **Recording ↔ work link with type and status:** type part-of / arrangement /
   potpourri / fantasia; status candidate / confirmed / rejected; method and
   confidence; who confirmed it and when.
3. **Recording set (Einspielung):** groups matrices; per member the side order and
   what the side contains ("Act 2, continued"); complete or partial; a way to
   record a side that is known from a source but has no known copy.
4. **Copies:** holding institution with RISM siglum, shelfmark, link to the
   digitised copy, source of the statement. Separate from the recording.
5. **Fuzzy dates:** date as written ("1902-09?") plus earliest and latest year
   (or date) for sorting and the timeline. Same for release dates.
6. **Persons:** roles per recording (singer, instrument, conductor, accompanist,
   orchestra/ensemble, composer, lyricist); corporate bodies for ensembles; names
   as credited on the disc and pseudonyms linked to one person; authority IDs.
7. **Stable public IDs and redirects:** permanent IDs for recording, set, person,
   work; a redirect table (old ID → surviving ID) for merges; no hard deletes.
8. **Provenance per statement and licence per source:** for the "contributes"
   column, the source annotation of each fact, and the attribution page.
9. **Search support:** a full-text column for titles and names (German and other
   languages; consider the `simple` configuration plus `unaccent`) and a trigram
   index (`pg_trgm`) on normalised matrix, raw matrix and catalogue number.
10. **Status on cross-source recording links** too (same matrix in SLUB and DNB),
    with the same candidate / confirmed / rejected logic, because the review view
    handles both kinds.
11. **Publishable flag per source:** public pages show only data from sources
    whose licence is cleared (briefing principle 1). Every public query filters on it.
12. **Counting unit:** work-page counts count recording sets as one recording
    (see 5.3), so the model must make it cheap to count "sets or single
    recordings not in a set" per work part.

## 7. Delivery

- Code location (builder's call, approved with this design): the catalogue is
  its own Flask app in `catalogue/web/` with its own entry point, its own
  PostgreSQL database and its own compose service and test service. The
  favourites app stays untouched. This keeps a later move to an own repository
  cheap.
- Data access through a small query layer (functions returning plain dicts or
  dataclasses). Until the database session delivers the schema, the layer is
  backed by in-memory fixtures; the SQL implementation follows the delivered
  schema and its migration style. The frontend does not write its own schema.
- Fixtures: a small set of real records from the harvested data in
  `D:\catalogue-data\` (JSON/JSONL), only from CC0 sources (SLUB, DNB, Discogs),
  so they may be committed. Examples: Tauber "Vier Worte", Caruso "Agnus Dei",
  Schorr "Meistersinger", one multi-side set such as Atterberg/Beecham Columbia
  L2160–L2163 if it is in SLUB or DNB, and enough recordings of one aria to fill
  a work page and its timeline.
- Separate git worktree and branch `feature/catalogue-frontend`, branched from
  `feature/catalogue` after the current catalogue files are committed there.
  The database work continues on `feature/catalogue`; the frontend branch
  merges it in regularly.
- Tests as in the repo: unit tests (URL scheme, citation format, search input
  detection), integration tests against PostgreSQL, browser tests for the three
  views, including a narrow mobile viewport.
- Before going live (not part of this design): data import (step B), linking and
  review (step C), decision on an own repository, observability, documentation,
  deployment to staging/prod, legal review of the legal pages.

## 8. Left to the builder

- Template and macro structure, CSS organisation, how JavaScript enhancements are
  loaded.
- How the timeline is drawn (server-rendered SVG preferred; a small client library
  is acceptable if it works without a build step and degrades to the table).
- Search ranking details and the exact patterns that detect a matrix or catalogue
  number.
- Pagination of long lists (Caruso has several hundred recordings).

## 9. Reconciliation with the delivered schema (2026-11-30)

The database session delivered migrations 001–003 (`catalogue/db/migrations/`) and
the full import (`docs/catalogue-import-report.md`). This section records what
the first frontend version can build on that schema and how it deviates from
sections 5 and 6. The frontend does not add tables or migrations; missing
indexes are handed to the database session (section 9.4).

### 9.1 What the schema provides (requirements in section 6)

| # | Requirement | Delivered as | Frontend v1 |
|---|---|---|---|
| 1 | Work with parts | – (data model non-goal) | **No work view.** See 9.2. |
| 2 | Recording ↔ work link | – | No work links, no arrangements section. |
| 3 | Recording set | – | **No set page**, no "side 3 of 8". |
| 4 | Copies with RISM siglum | `copy` per `mention` (institution, siglum, shelfmark, digitised, listen_url, access_note) | Copies section on the recording page. |
| 5 | Fuzzy dates | per mention: `date_text`, `year_from`, `year_to` | Dates shown per source as written. A recording's sort year is the earliest `year_from` of its public statements ("earliest year given by a source"). Discogs dates are often release years; they are labelled with their source like every date. |
| 6 | Persons, roles, IDs | `person` (GND, Wikidata, VIAF, MusicBrainz, Discogs, BnF, ISNI[]), `mention_person` (name as credited, role as given, `person_id`) | Roles are raw source text (SLUB German words, BnF UNIMARC relator codes, Discogs credits, DNB none). The frontend maps them to role categories (`catalogue/web/roles.py`). No pseudonym table: the person page lists the distinct names as credited ("credited as …"). No corporate-body type: ensembles are persons like everyone else. |
| 7 | Stable IDs, redirects | `recording_redirect`, `person_redirect`, `recording_split` | 301 for merges, "see also" for splits. |
| 8 | Provenance, licence | one `mention` per source statement; `source.licence`, `source.attribution`, `import_run` | Sources table per recording; licence and attribution page with the retrieval date of the latest run (BnF requirement). |
| 9 | Search support | trigram on `matrix_raw`, variants, `catalog_no`, `matrix_key`, `person.name`, `name_as_credited`; full text on `mention.title` | As designed in 5.3, see 9.3. |
| 10 | Status on cross-source links | `mention.link_status/method/confidence`, `link_decision` | Status pills per statement; a recording is "confirmed" if at least one public statement is confirmed. |
| 11 | Publishable flag | `source.publishable`, `source_record.withdrawn_at` | Every public query filters on both. |
| 12 | Counting unit | – | Not applicable (no sets). Counts are recordings (matrix keys) and single entries. |

### 9.2 Scope of the first version

Built: start page, search, **recording detail page**, **person page**, a new
**source entry page**, matrix shortcut, licence/attribution page, legal pages,
German and English, mobile layout. Deferred until the database session adds
works and recording sets: work view (incl. timeline and arrangements), set
page, set context on the recording page. The URL prefixes `/set/` and `/work/`
stay reserved.

### 9.3 Deviations and additions

- **Source entry page** (new): 465,310 mentions have no recording (no matrix, or
  no parsed key); for Caruso this is 1,605 of 3,342 credited mentions. They
  need a citable page. One page per source record, keyed by the source's own
  identifier, which is stable and never deleted:
  `/de/entry/<source code>/<external id>` (e.g. `/en/entry/dnb/380749696`), and
  the neutral form `/entry/dnb/380749696`. It shows every statement of that
  record, linked to recordings where a link exists.
- **Recording header:** a recording has several statements, each with its own
  matrix spelling, label, title and catalogue number. The header shows the
  *anchor* statement (hand-confirmed first, then holding sources, then lowest
  source record id, matching `catalogue.linking.choose_anchor`); the other
  spellings are listed under it.
- **Recording date and place:** no place in the schema; date per source only.
- **Session grouping** on the person page (same date and place): not possible
  without place; rows are sorted by year, then matrix key.
- **Coupling (other side):** derived from other statements of the same source
  record that link to a different recording.
- **Withdrawn records:** a cited entry page of a withdrawn record answers
  HTTP 410 with a short notice and no data. A recording without any public
  statement (orphan after re-normalisation, or only withdrawn sources) answers
  200 with a notice and its "see also" links, so citations keep resolving.
- **Rejected links:** a rejected mention has `recording_id` null; it appears
  only as an unlinked statement on its entry page and in search, never linked.
- **Language without prefix** defaults to German when neither cookie nor
  `Accept-Language` decide.
- **Composer pages:** without works, a composer's person page lists the
  recordings credited to them as composer.

### 9.4 Handed to the database session

- Query timings of the frontend query layer on the full data are measured in
  the frontend plan's last task; indexes it needs (first measurement: person
  page for Caruso 465 ms, target 100 ms) are requested from the database
  session, which owns the migrations, to avoid two branches numbering files.
- Works, recording sets, pseudonyms and corporate bodies (section 6, items 1–3,
  6) remain open for the next data model version.

### 9.5 Owner requirements for the next data model version (2026-11-30)

Recorded after reviewing the first frontend version; for the database session.

- **Work level** (section 6, items 1–2): works with parts and recording ↔ work
  links remain required.
- **Composer as a first-class search entry:** a visitor must be able to search
  by composer exactly as by performer ("all recordings of works by Leoncavallo").
  This needs composers resolved to persons (or via the work's composer) and a
  query path from composer to recordings, not only free-text credits.
- **Role normalisation in the data layer:** the mapping from raw source roles
  (SLUB German terms, BnF UNIMARC relator codes, Discogs credits) to role
  categories moves out of the website (`catalogue/web/roles.py`) into the import:
  a normalised role category stored per credit (e.g. a column on
  `mention_person`), so every consumer (website, API, chatbot) uses the same
  values. The website then only translates category labels.
- **JSON endpoint for the chatbot:** a read-only JSON API over the same queries
  as the website (recording, person, entry, search), with the same public
  filter, so the chatbot can answer from the catalogue and link every statement
  to a page (briefing principle 6).
