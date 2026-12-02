# EERC: work level (works, parts, versions, recording ↔ work links)

Status: design approved by the owner on 2026-12-02, not implemented. Planning may
proceed; implementation waits until the person normalisation is merged. Branch:
`feature/eerc-works` (worktree `.claude/worktrees/eerc-works`, from `main` at
4723a96). Depends on the person normalisation (`feature/eerc-person-normalization`,
design `docs/superpowers/specs/2026-12-01-person-normalization-design.md` on that
branch), see "Dependencies".

## Why

The normalised work list exists to **find recordings of the same piece, as
completely as possible**. A researcher looking for "O mio babbino caro" should get
every side that carries it, whatever the disc calls it ("Oh! My Beloved Daddy",
"O du mein lieber Vater", "Gianni Schicchi : O mio babbino caro"), plus clearly
marked recordings of related pieces (translations, arrangements, potpourris that
contain it).

This is requirement 1 of data model v2 ("work level: works with parts, recording ↔
work links"). It also serves requirement 2 (composer searchable on equal footing
with the performer): a work carries its composer, so composer search reaches
sides whose own credits do not name the composer.

The owner's long-term picture: person and work normalisation reinforce each
other. A known composer narrows the candidate works for a title; a known work
tells which name in "Forzano - Puccini" is the librettist. More passes and more
external sources should give better results over time.

## Current state (local full import, 2026-12-02)

- No work tables exist. Per side there is only `mention.title`, as on the disc.
- The same piece appears in many spellings across sources. "O mio babbino caro":
  33 mentions, 21 distinct title strings in DNB, Discogs and BnF; patterns: "Opera :
  aria", translation in brackets ("O Mio Babbino Caro (O My Beloved Daddy)"),
  "Aria = Translation", "aus \"Gianni Schicchi\"".
- No source carries work authority data: 1 of 327,766 DNB records has a uniform
  title (MARC 130/240/730), none has 700/710 $t; Discogs has no works.
- Titles that cover both sides: Discogs falls back to the release title when the
  side is unknown (218,722 of 839,804 mentions contain " / "); BnF 200 $a joins
  both sides (28,131 of 109,070). SLUB uses " / " before the statement of
  responsibility, not between sides.
- The composer is often only in free text (DNB 245 $c "Forzano - Puccini"); the
  person normalisation branch parses it into credits with role category `author`
  / `composer` / `lyricist`.

## External sources (checked 2026-12-02)

Measured with throwaway scripts (scratchpad, not committed):

| Source | What it gives | Measured coverage | Licence |
|---|---|---|---|
| **GND works** (via lobid-gnd / DNB dumps) | 347,607 musical works; hierarchy in the name ("Il trittico. Gianni Schicchi. O mio babbino caro"), `broaderTermPartitive`, `firstComposer`, variant names incl. translations ("Oh, dear daddy", "O mein teures Väterchen", "O mon cher petit papa!") | 1,000 sides of 10 composers (Puccini, Verdi, Wagner, Bizet, Leoncavallo, Mozart, Schubert, Lehár, Gounod, Mascagni): **81 %** reach the right GND work (opera/cycle/symphony), incl. across languages ("Bajazzo" → Pagliacci). Only **24 %** hit the part (aria) directly. | CC0 (to be verified, see "Constraints") |
| **Catalog of Copyright Entries, Part 3: Musical compositions** (Library of Congress, OCR on archive.org) | One entry per registration: title; words/music by; country of a foreign author; publisher; "from *Show*"; "[pseud. of …]"; arrangements as separate entries | Discogs titles with composer credit, 1925/1929, against two annual volumes each, counted only when the composer surname matches: **US 33–34 %, Europe 14–21 %, other 21–36 %** (lower bound: crude parser, only two volumes, OCR errors such as "kiisse" for "küsse") | US government work, public domain |
| **BnF works** (data.bnf.fr) | Works with authority IDs, strong for French repertoire | not measured | Licence Ouverte (already used for BnF records) |
| MusicBrainz | Work tree with typed work–work relations (parts, arrangement, other version/translated, medley) | not used as data | – |

MusicBrainz is **not** used as a data source: the owner doubts its standing in the
research community. Its relation types are used as the model for ours (below),
which also match the library model (work / expression) behind GND and BnF.
IMSLP (CC BY-SA, would clash with EERC's CC BY 4.0) and DAHR (no normalised work
entity, refuses automated access, licence unclear) are not used either.

## Goals

1. Works exist as their own entity with a stable public ID, a preferred title, the
   composer (person link where known, else the name as given), a type and variant
   titles in several languages.
2. Works are linked to each other with typed relations: `part_of` (opera > act >
   aria), `translation_of`, `arrangement_of`, `contained_in` (piece in a
   potpourri/medley), `other_version`.
3. Every side (mention) is linked to the work(s) it carries, with status
   (`candidate` / `confirmed` / `rejected`), method, confidence and source. A side
   may carry several works (potpourri, both sides in one title).
4. Works come from three anchors, all in this phase: GND works, BnF works, CCE
   registrations; what matches none becomes a **local work** (status candidate).
5. A work page lists every recording of the work, grouped by relation, so nothing
   is lost and the kind of link stays visible:

   ```
   O mio babbino caro (Puccini)              24 recordings
     part of: Gianni Schicchi > Il trittico
     + translations                           7  (O du mein lieber Vater, Oh My Beloved Daddy …)
     + arrangements                           3
     + in potpourris                          2
   ```

   The recording page shows its work(s); the composer's person page lists works.
6. The build is a **repeatable pass** over the stored data (no re-harvest, no
   re-import of sources): it can run any number of times, interleaved with the
   person normalisation passes, and results improve as either side improves.
7. Recall is measured against an owner-made test list (see "Measuring success").

## Non-goals

- MusicBrainz, IMSLP, DAHR as data sources.
- Recording sets (album/set level), timelines.
- Creating new persons. Composers that exist only as names stay names on the work
  (`composer_text`); pseudonym pairs from the CCE are stored as claims and handed
  to the person workstream (see "Feedback to persons").
- Recording attributes from DNB notes (sung language, accompaniment). The work
  link makes "German title, sung in Italian" visible, but storing the sung
  language is a separate topic.
- Editing works through the website (review UI waits for Keycloak, as for links).

## Anti-goals (failure even if it works)

- **Losing recordings.** A strict matcher that leaves most sides unlinked defeats
  the purpose. Unsure links are kept as candidates and shown marked, not dropped.
  (Note the contrast with the person work, which chooses precision: a wrong person
  link misattributes a performance, a candidate work link only widens a list.)
- **Showing guesses as facts.** Candidate links and local works are always marked
  as such in the UI and API.
- **Oscillating results.** Re-running the passes must not flip links back and
  forth or change public work IDs without a redirect. Hand decisions always win.
- **Licence contamination.** No data from sources whose licence is incompatible
  with CC BY 4.0 publication.

## Approaches considered

1. **MusicBrainz as the skeleton.** Import MB works and relations, attach our sides.
   Rejected by the owner (standing of MB in the research community); its relation
   model is kept.
2. **Our data only.** Parse and cluster titles, derive hierarchy from
   co-occurrence. Rejected as the main road: translations are only found when they
   sit in brackets on the same disc; "O du mein lieber Vater" alone would not join
   "O mio babbino caro". Kept as the fallback for everything no anchor covers.
3. **Authority anchors + CCE + own clustering (chosen).** GND and BnF works anchor
   art music (measured 81 % at work level), the CCE anchors popular and
   entertainment music (composer, lyricist, show, pseudonym), own clustering fills
   parts below an anchored work and the rest. The owner chose to build all anchors
   in this phase instead of GND first and CCE later.

## Design

### Data model (new migrations, after the person normalisation migrations)

- `work`: `id` (public, permanent), `title` (preferred form), `work_type`
  (`opera`, `operetta`, `act`, `aria`, `song`, `march`, `dance`, `potpourri`,
  `symphony`, `movement`, `other`, …), `composer_person_id` (nullable),
  `composer_text` (as given, when no person), `language`, `catalogue_no` (opus,
  KV, BWV, D …, as text), `origin` (`gnd`, `bnf`, `cce`, `local`), `status`
  (`authority` for GND/BnF, `candidate` / `confirmed` for CCE-derived and local),
  external IDs (`gnd`, `bnf`, `cce_ids text[]` for registration numbers),
  `work_key` (deterministic key for local works, see "Stable IDs").
- `work_title`: variant titles per work: `title`, `normalized`, `language`
  (nullable), `kind` (`preferred`, `variant`, `translation`, `as_recorded`),
  `source`. Feeds matching and search.
- `work_relation`: `from_work_id`, `to_work_id`, `type` (`part_of`,
  `translation_of`, `arrangement_of`, `contained_in`, `other_version`),
  `position` (order within the parent, e.g. no. 11), `status`, `method`,
  `source`.
- `work_person`: further persons of a work (lyricist, librettist, arranger), with
  `person_id` or `name_text`, `role`, `source`.
- `mention_work`: `mention_id`, `work_id`, `status`, `method`, `confidence`,
  `segment` (the part of the title that matched), `side_uncertain` (true when the
  title covers both sides and the side could not be determined), `version` of the
  build. Recording-level work lists are derived from it, like persons.
- `work_link_decision`: hand decisions keyed by the source's identifiers
  (`source_id`, `external_id`, `matrix_raw`) plus the work, like `link_decision`,
  so they survive re-imports and rebuilds.
- `work_redirect`: old → new work ID when works are merged.
- `cce_entry`: parsed CCE registrations (volume, year, registration number, title,
  words/music names, foreign country, publisher, "from" show, pseudonym note, raw
  paragraph), the raw material for CCE-derived works.

Exact columns, indexes and types are left to the builder within this shape.

### Decisions on identity (builder questions, settled by Claude, owner to check)

- **One piece, one row.** When GND, BnF and the CCE describe the same work, it is
  one `work` row carrying all their IDs (separate rows would split one piece's
  recordings across pages, the "losing recordings" failure). Loading therefore
  includes a cross-anchor merge: GND↔BnF via the links data.bnf.fr / Wikidata
  give, else composer + title. Precedence for preferred title, type and status:
  GND, then BnF, then CCE. `origin` records the first anchor; the ID columns show
  all.
- **A translated title is a variant title of the same work**, as GND models it
  ("O mein teures Väterchen" is a `work_title` of "O mio babbino caro", kind
  `translation`). A side titled "O du mein lieber Vater" links straight to the
  aria. The work page groups recordings by the kind of title that matched (original
  / translation), which gives the "+ translations" group of Goal 5. `translation_of`
  is kept only for a translation that is its own work in an anchor (e.g. a separate
  GND or CCE record for an English version with its own lyricist).
- **Composer gate uses names, not only person links.** A composer named only in
  free text counts (recall goal; the person work leaves many DNB authors
  unlinked). Matching compares a normalised composer key (surname plus initials
  where available) from the side's credits with the anchor work's composer name
  (GND/BnF person name, CCE "music by"), not only person IDs. The 81 % measurement
  used exactly this: a surname found in the side's credit text.
- **Local only in this phase.** Passes are CLI commands run on the local full
  import. Mentions are recreated when a source payload changes
  (`catalogue/importers/flow.py`), so the work build must run after every import;
  the import command calls it at the end, like `resolve_credits`. Hand decisions
  survive because they are keyed by source IDs. Azure (blob storage for downloads,
  staging runs) is a later step and needs the owner's OK.

### Decisions by the owner (2026-12-02)

- **When a local work is created:** only with at least 2 sides or a known composer
  (name or person). Non-musical recordings (speech, recitation, sound effects) get
  an explicit "no work" outcome. Everything else stays without a work for now and
  is re-checked on every rebuild.
- **This branch may change the person logic**, after the person normalisation is
  merged, and only for role resolution from works (credit role `author` → composer
  or lyricist/librettist). CCE pseudonym pairs need new persons, which the person
  work deferred; they are stored as claims only.
- **Done criterion:** at least 90 % of the expected sides on the owner's test list
  are linked (confirmed or candidate), and the owner's precision sample shows no
  gross errors. The test list is needed before threshold tuning.

### Passes

Each pass is an idempotent, versioned CLI command.

1. **Load anchors.**
   - GND: all `MusicalWork` records (bulk dump preferred over 350k API calls),
     with preferred and variant names, composer GND, `broaderTermPartitive` →
     `part_of`.
   - BnF: work records from data.bnf.fr (dump or SPARQL), same shape.
   - CCE: download the OCR text of the Part 3 volumes (shellac period, about
     1909–1960) from archive.org, parse paragraphs into `cce_entry`; group entries
     of the same title + composer into one CCE work; "from *Show*" → `part_of`;
     "arr. by" → `arrangement_of`.
   - Anchor works link to persons via GND/BnF IDs where the person exists.
2. **Parse titles.** Per mention: split both-side titles at " / " (BnF, Discogs
   release-title fallback); split "Work : Part", "Part : aus \"Work\"", "Part
   (Translation)", "Part = Translation"; extract catalogue numbers (Op., KV, BWV,
   D, Hob., …); separate form words ("fox trot", "Marsch", "Potpourri", "Fantasie
   aus") and recording-part markers ("II. Teil", "Part 2", "1. Fortsetzung"),
   which describe the side, not the work.
3. **Match.** Composer-gated first: when a side has a composer (credit with role
   composer/author, after person normalisation), compare its title segments with
   that composer's anchor works (all variant titles). Without a composer, match
   against CCE and anchor titles with a stricter rule. Result: `mention_work`
   candidates with method and confidence. Thresholds are set from owner-judged
   pairs, as done for the recording title threshold (0.15 from 70 pairs).
4. **Cluster the rest.** Sides that match no anchor are grouped into local works by
   composer key + normalised title; parts are grouped under their anchored or
   local parent ("Le ciel luisait d'étoiles" under Tosca). Co-occurrence on the
   same side ("A (B)", "A = B") gives `translation_of` candidates between works or
   adds variant titles.
5. **Feedback to persons.** Output for the person workstream: (a) for credits with
   role `author`, the role from the work (composer vs. lyricist/librettist); (b)
   CCE pseudonym claims ("Ripp [pseud. of H. Boero]"); (c) composers named on a
   work but missing on the side. How the person side consumes these is decided in
   that workstream; this work writes them in a documented place and, after the
   person branch is merged, applies (a) itself (see "Decisions by the owner").
6. **Iterate.** One command runs persons → works → persons until nothing changes
   or a maximum number of rounds is reached, and reports what changed per round.

### Stable IDs

Anchor works are keyed by their external ID (GND, BnF, CCE registration group).
Local works get a deterministic `work_key` (normalised composer key + normalised
title) so a rebuild finds the same row. When clustering merges two works, the
loser gets a `work_redirect`. Public work URLs never break.

### Website and API

- Work page `/work/<id>` as sketched in Goal 5, with the anchor (GND / BnF / CCE /
  local candidate) and variant titles.
- Recording page: work(s) per side, candidates marked.
- Person page: works by the person.
- Search: titles search also `work_title`, so a search for "babbino" finds sides
  titled "O du mein lieber Vater".
- The planned read-only JSON API (requirement 4) gets the same work data; it is
  not built here.

UI work follows the owner's rule: written plan first, fresh reviewer at the end.

## Measuring success

- **Recall test list:** the owner names 20–30 pieces (opera arias, Lieder, a
  march, a Schlager, a pseudonym case), ideally ones whose recordings they know,
  and collects the expected sides. The build reports, per piece, how many expected
  sides it links (confirmed + candidate) and which it misses.
- **Precision review:** samples of links per method shown with real data rows
  (side title, credits, the matched work, its variant titles) for the owner to
  judge; thresholds are tuned from those judgements.
- Coverage numbers per source and per pass are logged in `maintenance_runs`.

## Dependencies

- Person normalisation (`feature/eerc-person-normalization`) provides
  `role_category` / `role_term` on credits and parsed DNB credits. Composer-gated
  matching needs it. The works branch is built on `main` once that branch is
  merged, or rebased onto it; until then the schema and anchor loading can
  proceed.

## Constraints

- Licences: GND CC0 and data.bnf.fr Licence Ouverte to be confirmed from the
  providers' own pages before import; CCE public domain (US government work). The
  sources page lists the new sources.
- The local database holds a full import; the work build must run on it without a
  re-import and fit the 8 GB RAM machine (stream, batch, no all-in-memory joins).
- Downloads (GND dump, BnF data, CCE OCR texts) live in the data folder outside
  Git, like the existing harvests; harvest scripts are resumable.
- No Azure runs or other costs without the owner's OK.
- Project language English; configuration from environment variables.

## Left to the builder

- Exact table columns, indexes, migration split.
- Choice of GND/BnF bulk format (lobid dump, DNB RDF/MARC dump, data.bnf.fr dump
  or SPARQL), within the licence constraint.
- CCE parsing details (paragraph splitting, OCR fixes), the exact year range, and
  how CCE entries are grouped into works.
- Title normalisation and similarity measure; initial thresholds before owner
  tuning.
- Work type vocabulary beyond the examples.
