# Performers and works across the entries of one recording (#129, step 2)

## Intent

A recording is a matrix (#79). Every confirmed entry of the same recording describes the same
performance, so facts that belong to the performance hold for all of them. Step 1 (B7, PR #246)
carries the recording year this way. This step carries **performers** and the **work**, so that a
disc whose own record names its performers only as unlinked text (mostly the DNB), or whose record
has no work link (mostly Discogs), still shows up on the person's and the work's page. The yardstick
is the reference questions in #100 (gate A-G), above all the performer questions (D3, F, G).

The owner set the rules in the briefing for #129:

1. Only facts of the recording, never facts of the disc.
2. Carried-over facts are marked as derived, with their origin.
3. They disappear when the recording is split.
4. They never count as evidence for merging recordings, discs or persons.
5. Measure the gain on the gate first, then show the owner a sample.

## Counts (local live, 2026-12-22)

Confirmed public entries: 483,738 on 307,289 recordings, 98,742 recordings with more than one.

| Fact | Entries that would receive it | Main source |
|---|---|---|
| Performers (linked person, performing role) | 25,867 on 23,077 recordings; 22,405 of them name performers as unlinked text, 3,462 name none | DNB 24,168 |
| Work (non-rejected link) | 5,305 | Discogs 4,302 |
| Recording place | 3,325 | not done, see below |

Performers: 24,309 new (disc, person) pairs on 10,204 discs for 8,018 persons. Of 37,930 discs
without any linked performer, about 10,000 gain one.

All `mention_work` rows have status `candidate` today; no `confirmed` link exists.

## Decisions (owner)

- **Scope: performers and work; no recording place.** The place is shown only on the recording
  page, which already gathers every entry of the recording, so carrying it changes nothing visible
  today (owner, 2026-12-22).
- **Approach A: own tables for derived facts** (owner, 2026-12-22). See Approaches.
- **Performers also go to entries that name performers as unlinked text** (owner, 2026-12-22,
  option A). The entry's own text stays as it is; the carried-over persons stand next to it, marked.
  Two spellings of one name in a list (own "Ted Heath", derived "Ted Heath & His Music") are
  accepted.

## Approaches

- **A. Own tables, written by a build step after B7, read only by the website and the gate (chosen).**
  No step that merges recordings, discs or persons reads them, so rule 4 holds by construction.
- B. Rows in `mention_person`/`mention_work` with a "derived from" column. Fewer web changes, but
  every existing reader (recording and disc merges, person duplicates #62, person kinds #64, figures,
  role counts) would have to filter them out; one forgotten filter breaks rule 4. Rejected.
- C. Compute at page time over the recording's entries. No build step, splits automatically right,
  but heavier person and search pages and the gain cannot be measured or sampled as rows. Rejected.

## Design

### Tables (migration 029, schema only)

`mention_derived_person`: `mention_id` (receiving entry), `person_id`, `role_category`,
`origin_mention_id` (the entry the person is linked on); primary key
(`mention_id`, `person_id`, `role_category`). `mention_derived_work`: `mention_id`, `work_id`,
`origin_mention_id`, `title_kind`, `method` (the origin link's method); primary key (`mention_id`, `work_id`). Foreign keys to `mention`,
`person` and `work` with `on delete cascade`.

### Build step B8 "recording facts" (`rebuild/stage_b_facts.py`)

Runs after B7, before `ids`. Givers and receivers are confirmed public entries (`link_status =
'confirmed'`, public source, record not withdrawn) of the same recording; candidate links neither
give nor receive (as in B7).

- **Performers.** A receiver is an entry with no linked performing credit of its own (role category
  in `catalogue.roles.PERFORMING`, `person_id` not null, person not a placeholder). It receives every
  person linked in a performing role on the other entries of its recording, except placeholders.
  One row per (receiver, person, role category); the origin is the first giving entry in
  `ANCHOR_ORDER`.
- **Work.** A receiver is an entry without any non-rejected work link. It receives the non-rejected
  links of the other entries, except links with `side_uncertain` (title covers both sides). One row
  per (receiver, work); origin first in `ANCHOR_ORDER`; `title_kind` and `method` from the origin's
  link. Weak links (`title_only`, `parent_only`) are carried and stay weak (my call: the receiver
  is the same recording, so the guess is the same guess; hiding it on one entry and showing it on
  another would be inconsistent).
- Only rows that change are written (insert new, delete gone), so a rerun is cheap. The step returns
  counts (`derived_performers`, `derived_works`, receiving entries, discs) and logs them.

### Reading: the split rule at read time

Every reader joins a derived row only while the receiver and the origin are both confirmed public
entries of the same `recording_id`. A split or a link change between builds then hides the row at
once (rule 3); the next build deletes it. Readers do not re-check whether the receiver has since
  got its own credit or link (my call: that only changes in a build, which rewrites the rows; the
  fragment stays light for the person and search pages). One shared SQL fragment in `catalogue/web/queries/common.py`
does this for all readers.

### What the website shows

- **Person page:** a disc on which the person is only derived is listed, and its row carries a
  derived mark like the derived year: "*" with the text "Performer from another entry for this
  recording (<source>)". The disc count includes these discs. The role categories of the row and of
  the header include those of the derived rows; "credited as" lists only names the sources wrote. A
  person whose only public discs are derived gets a page (my call: the page lists real discs of
  theirs).
- **Disc lists (person, work, search):** when the anchor entry has no linked performer, the row's
  performers include the derived persons, marked.
- **Disc page:** an entry's credit list shows its derived performers after its own credits, marked.
- **Work page:** a disc linked to the work only through derived links is listed, marked, in the
  group of the origin's `title_kind`.
- **Recording page:** unchanged; it already gathers all entries.
- **Search text matching** stays on what the sources wrote (`name_as_credited`, titles); derived rows
  are not search text. The disc counts next to a person or work in the search results come from
  `person_figures`/`work_figures`, which stay without derived facts, so they can be lower than the
  count on the page (my call: keeps the figures step unchanged; the difference concerns at most the
  8,018 persons who gain discs).

### Gate

`catalogue.gate` reads derived performers and works wherever it reads own credits and work links,
because that is what the catalogue shows: "work found" and "performer linked" of the table rows (A,
D, F, G), the reception curves (B, `_SIDE_YEARS`), the composers a person recorded (C) and the
composer-performers (E) (my call). A flag `--no-derived` scores without any of them, so the gain is
the difference of two runs on the same build.

### Order of work and measurement (rule 5)

1. Code, tests, local runtime check of B8 on the local data (target well under 5 minutes; the counting
   queries above took about 1 minute).
2. With the owner's OK: a local build from the branch (about 3 hours), then the gate with and without
   `--no-derived`, results in #129.
3. A sample for the owner (`python -m catalogue.recording_facts sample OUT`, my call on the form):
   `performers.csv` with 50 random receiving entries (seed 129) and `works.csv` with 30, each row:
   source, matrix, the entry's own credits or work links, the derived persons or works, the origin's
   source. Shown to the owner as a table like the one in the #129 discussion (own text next to the
   linked persons from other entries).
4. Then the pull request.

## Non-goals

- Recording place (see Decisions).
- Changing own credits or work links, or linking the unlinked text names to persons (that is #62 and
  the name linking).
- Using derived facts in any merge, duplicate or kind decision, in `person_figures`/`work_figures`, or
  in search text.

## Left to the builder

- Exact names of the shared SQL fragment and of the count keys.
- How the derived mark text is worded for works ("Work from another entry for this recording").
- Placement of the B8 runtime line in `docs/pipeline.md`.
