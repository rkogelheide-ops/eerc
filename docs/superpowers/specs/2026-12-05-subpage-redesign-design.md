# Subpage redesign: record and recording pages

Date: 2026-12-05. Owner picked mockup A in chat (mockups were throwaway HTML, not in the repo).
Builds on the page-type markers spec (2026-12-04) and the disc-level spec (2026-12-02).

## Why

The start page is calm: one display font for headings, plenty of space, one accent. The record
and recording pages look busy next to it. Small-caps headings with coloured icons, dashed matrix
chips, siglum chips, a beige pill button, source codes after every name ("· slub") and raw entry
IDs all compete with each other. Worse, the content a visitor came for shows up late. On a record
page you see the performers first. Which sides the record holds, and whether you can listen,
come further down. Owner, on /en/disc/12366: "what you see late is whether the record has
subpages (recordings) and whether you can listen to them". Missing sides are not mentioned at all.

## Goals

- A record page leads with its sides: one row per side, each linking to its recording, with
  Listen in the row.
- A recording page leads with the records it was issued on, Listen in the row of the record that
  has a digitised copy, one row per record instead of one per source entry.
- Gaps are named: if the sources name no other side, the page says so.
- One visual system for subpages, close to the start page: sentence-case display headings,
  people as role → name, one Listen button style, technical IDs behind a disclosure.
- Person and search pages get the same headings and Listen button, nothing else.

## Non-goals

- **Merging duplicate records (follow-up C, owner wants this next).** Reference case:
  /en/disc/12366 and /en/disc/13216 are two SLUB records of the same Electrola 32-4827
  (matrix 2W 2598, recording /en/recording/11275), differing only in copies (Fon-SNP-A
  1556/11018/26134/26135 vs 17063/21947). Same label + cat. no. + matrix, so a safe merge
  candidate. Separate data project (own design, review set, pipeline run), see the
  disc-level spec's deferred merge and the disc candidates from the label/catalogue step.
- **Telling Discogs album credits from side credits in the data.** The importer merges release
  and track credits into one list (`catalogue/importers/discogs.py`, `derive`). Storing the
  scope needs a schema change and a Discogs re-derive in the pipeline. Possible later
  refinement; this redesign uses a display rule instead (below).
- Layout changes to the person, search, sources, legal and start pages.
- Medium data (disc vs cylinder); there is none.

## Anti-goals

- Provenance disappears. Every statement must stay reachable with its source; the per-source
  table on the recording page stays visible (normalisation transparency is the USP).
- A hidden person can't be found. Collapsed names stay on the page in a disclosure.
- The page claims something the sources don't say (e.g. "this record has two sides").

## Approaches

Credit hiding on the recording page (owner picked 1):
1. **Display rule (picked).** A credit stays visible if a non-discography source names the
   person or more than one source does; credits only one discography names go into a
   disclosure. If that would leave no visible credit, all are visible. Frontend only, no data
   run. Edge: a genuine side credit known only to Discogs lands in the disclosure.
2. Import flag "album / side" for Discogs credits. Exact, but schema change plus pipeline
   re-derive; deferred (non-goals).

Visual direction (owner picked A from three mockups):
- **A, sides first (picked):** title, one meta line, then the side list, then people, copies, cite.
- B, two columns with a facts box: more structure than the data needs, aside empty for sparse records.
- C, start-page hero (catalogue number as huge title, prose lede): strong but needs generated
  prose per record, and the hero fights the side list.

Delivery: one branch (`feature/subpage-redesign`), one PR.

## Design

### Shared system (catalogue.css, macros.html)

- **Kicker** above the h1 replaces the type label line and the large matrix chip:
  type symbol + type word (still linking to the glossary, as in the markers spec) + key facts,
  e.g. "Record · Electrola 32-4827", "Recording · Matrix 2W 2598, take 1 · Electrola".
  Display font, semibold, muted; the symbol keeps its type colour.
- **h1** larger and tighter, in the direction of the start page claim (about 2–3.25rem,
  negative letter spacing), no card around the head.
- **Meta line** under the h1: up to three main credits, "Name, role · Name, role · Composer".
- **Section headings (h2)**: display font, sentence case, about 1.25rem, `--fg`. Type symbols
  stay where the markers spec put them (list headings whose rows link to one type).
- **People list**: `dl`, role (muted) left, name right; merged roles per person as today
  (`credit_entries`). No source codes next to names; sources are in the per-source table.
- **Listen button**: one style everywhere, solid `--listen` background, `--surface` text,
  play triangle, 44px min height (contrast checked in light and dark). The access-note variant
  (restricted access) stays a text link with its note.
- **Track rows** (side list and issued-on list): white list box with row dividers; a leading
  marker, title link + sub-line, and the Listen button at the end.
- **Technical details** (entry IDs, sigla, matrix key) in a `details` element, closed.
- Matrix numbers in rows are plain mono text, not chips. The dashed "uncertain" chip becomes
  plain text with the existing note as `title` plus visually hidden text.

### Record page (disc.html)

Order: kicker, h1 (title), meta line, **On this record** (sides), **People**,
**Where to find it** (copies), **Cite**.

- Side rows: side label from the source if given ("A", "1"), otherwise the recording symbol.
  Title links to the recording; sub-line: matrix (mono), take, date as given.
  Without a recording: title as text, "Matrix not given" sub-line, as today.
- Listen in a side row when a copy of this record has a listen URL. The digitised copy holds
  the whole record, so every side row shows the same link.
- If exactly one side is known: muted line under the list, "The sources name no other side."
  (true for discs and cylinders alike).
- People: performers and composers in one list (roles say which is which).
- Where to find it: per institution a line with name, shelfmarks, links "Listen at <source>"
  and "Catalogue entry"; discography sources say "No copy known (discography)". Source name,
  entry ID and siglum in the closed disclosure "Sources and IDs".
- Withdrawn and anchorless states keep their current texts in the new heading style.

### Recording page (recording.html)

Order: kicker, h1, meta line, year line, **Issued on**, **People**, **What each source says**
(table stays open), See also, **Cite**, matrix key (tech line).

- Year line: one value if all sources agree; otherwise "Year: sources disagree." plus the
  distinct values with their source names.
- Issued on: rows grouped by normalised label + catalogue number (the catalog key from the
  label step, `record_issue.catalog_key`; `DiscRef` does not carry it yet, so the recording
  query gains it; exact label + number text where there is none). Row title links to the first record of the
  group; with more than one, the sub-line says "N entries" and links the others. Sub-line also
  names the other side(s) (`other_sides`, linked) and the sources. Listen in the row of a group
  that has a listen link (from `listen_links`); the separate Listen section goes away.
- People: display rule above; disclosure text "N more names from one discography only".
- "Also written as" moves into the What-each-source-says section as one sentence.

### Person and search pages

New h1/h2 styles, kicker instead of type label on the person page, no card around the person
head, Listen button in `row_list` in the new style. Layout unchanged.

### Languages

All new strings in English and German (`messages.po`), following the voice guide
(.agents/product-marketing.md).

## Constraints

- Server-rendered Jinja + one stylesheet; no JS needed (disclosures are native `details`).
- Mobile first; rows stack on narrow screens; 44px targets; WCAG AA contrast in both themes.
- Performance budgets of the frontend perf doc still hold; grouping happens in Python on data
  the page already loads.
- Public URLs unchanged.

## Left to the builder

- Exact sizes, spacing and the dark-mode values within the contrast rule.
- Which three credits make the meta line (suggestion: performers first, by role order, then composer).
- Test updates (integration page tests, browser tests) for the new structure.
- Whether the old `.card`/`.facts`/`.mx--large` rules can be deleted once no template uses them.

## Follow-ups

1. Disc merge (C), starting from the 12366/13216 reference case.
2. Optional: Discogs credit scope in the data (replaces the display rule).
