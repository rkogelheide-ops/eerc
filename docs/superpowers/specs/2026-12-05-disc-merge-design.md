# Disc merge v1: put the sides of one disc together

Status: draft, 2026-12-05. Branch `feature/disc-merge`.

## Intent

A visitor who opens a record page for a two-sided shellac disc often sees only one side,
and the other side is a second record page with no link between them. Disc level v1
(`2026-12-02-disc-level-design.md`) gave every source record its own disc and deferred
merging; `disc_redirect` was created for it.

The raw data shows why: two sources catalogue **one record per side**, and both say
which records belong to one disc. This design uses those statements to put the sides of
one disc together, within each source. Matching discs across sources and copies is the
next pass (v2, below).

Single-sided discs are rare in the holdings (owner, 2026-12-05).

## Findings in the raw data (local full DB, 2026-12-05)

| Source | One record is | Link between the sides |
|---|---|---|
| DNB | one side | MARC 777 "Erscheint mit" `$w (DE-101)<id>` names the other side's record. 313,053 of 327,766 public records carry it; 312,755 targets exist; 99.4 % are reciprocal. 157,311 record pairs. |
| SLUB | one side | The shelfmark (`Fon-SNP-A 6472`, in `payload.view`) names the physical copy. Records with the same shelfmark are sides of the same physical disc. 9,103 shelfmarks have exactly two records, 1,961 one record, 27 more than two. |
| BnF | one disc | Both titles (200 `$a`/`$c`) and both matrices (071 ind1=1) in one record. |
| Discogs | one disc (release) | Tracklist with positions. |

Side numbers are not disc numbers. Many labels give each side its own catalogue number
(DNB pairs with different numbers: 25,898 of 157,311, e.g. Odeon Rxx 76591/76592,
Favorite 1-23085/1-23086, Grammophon 042483/042484). In SLUB, "Katalognummer" is often
the side number and "Bestellnummer" the disc number (Electrola 32-4827 is a side; DB 3158
and DB 2304 are two different discs that both carry it).

Edge cases counted:
- DNB: 82 records are linked to more than one other record; 16 pairs have different
  labels; 298 links point to a record that is not in the data; 1,885 pairs have no
  catalogue number on either side.
- SLUB: shelfmark groups of more than two records are album boxes under one shelfmark or
  a shelfmark range (e.g. `Fon-SNP-A 246 - Fon-SNP-A 261`, 32 records, Electrola EJ 225 …
  EJ 421; `Fon-SNP-A 13109`, 31 records, Bestellnummer 7625 … 7640). Of the pairs that
  share a shelfmark, 532 have different "Bestellnummer" values; samples show side numbers
  in that field (042312/042313, Lxx 80939/80940), so the shelfmark wins.

## Goals

1. The records that are sides of one physical disc in DNB and SLUB become one disc.
2. Merged disc IDs keep working: the old ID answers with a 301 to the surviving disc.
3. A hand decision can undo any merge; the next run restores the record's own disc ID.
4. A re-run is cheap: it writes only records whose disc changes.

## Non-goals (later passes)

- **v2: the same disc across copies and sources.** Rule to design then: same label and
  both sides agree (matrices or side numbers), or the same disc number. One matching side
  is a different coupling and stays separate (Electrola DB 3158 vs DB 2304, both with
  32-4827; Battistini SLUB 2609, 052306 on Bestellnummer 76084). Input: the discs of v1,
  `record_issue`, `disc_candidate`.
- Album sets (several discs in one Discogs release or one SLUB album shelfmark) as a
  level of their own.
- Reading the SLUB "Bestellnummer" into `record_issue` as the disc number (useful for v2).
- A review UI; v1 uses the existing decision table and function.
- Naming a side that no source catalogues.

## Anti-goals

- Two different discs shown as one. A wrong merge is worse than a duplicate.
- Any disc URL breaking, also after an undo.
- Lost provenance: the merged page still shows every source record, its copies and its
  catalogue link.

## Constraints

- AGENTS.md data rules: migration schema only, no backfill in it; the job is batched,
  resumable, logs progress with `catalogue.progress.Progress`, writes only changes, gets a
  runtime estimate on a 10,000-record sample before a full run, and stays well below half
  of the 6-hour pipeline limit. Full runs happen in the pipeline (staging); the local
  full run only with the owner's OK.
- Runs under `pipeline_lock`, like the other data jobs.
- The rule reads the stored payloads; no importer change and no re-import is needed.
  (Reading all DNB 777 fields took 18 s locally.)
- New records get their own disc from the insert trigger; changed payloads may change a
  link. Both are picked up by the next run.

## Approaches

1. **Own job `merge-discs`, reversible (picked by the owner).** Build groups from side
   links, keep the lowest disc ID, redirect the others; each record remembers its own
   disc ID so an undo restores it.
2. Merge inside `disc-candidates`. That job and table are built for cross-source pairs
   and would get a second purpose.
3. Group only at display time. Cited URLs and person lists would still show two discs.
   Rejected.

The first draft of this design merged records with the same catalogue number and a
shared recording. The raw data check showed that this would join different couplings
(DB 3158 / DB 2304), so the cut moved to explicit side links (owner, 2026-12-05).

## Design

### Side links (the rule)

A **side link** joins two records of the same source (public or not, see "Survivor
stability"):

- **DNB:** record A has a 777 field with `$w (DE-101)<external_id of B>` (any
  indicator; the relation text is always "Erscheint mit"). The link counts in both
  directions, also when B has no 777 back.
- **SLUB:** A and B share a shelfmark. A record's shelfmarks are the `view` entry that
  starts with `Fon-SNP-`, split on ` & `, trimmed; a range string such as
  `Fon-SNP-A 246 - Fon-SNP-A 261` is one shelfmark value as written.

No side link is made from a record to itself.

### Groups

Side links form groups by connectivity. A group is **merged** if:

1. it has exactly two records (one disc, two sides); and
2. for DNB, both records have a registered label and it is the same label, or at least
   one of them has no registered label (16 cross-label pairs stay apart; claude's call);
3. no hand decision `rejected` exists for the pair.

Larger groups (claude's calls):
- **SLUB:** split the group by equal "Bestellnummer". Each part with exactly two records
  is merged as above; the rest stays unmerged. (Album shelfmarks: 31 records with
  Bestellnummer 7625 … 7640 become 15 or 16 two-sided discs.)
- **DNB:** groups of three or more records (82 records) stay unmerged.
- Every unmerged group is counted in the report, with examples.

A hand decision `confirmed` in `disc_match_decision` merges a pair of the same source
that the rule leaves apart, if neither record is in another merged group. A `rejected`
decision means the two records never share a disc. `disc_match_decision` is keyed by
source and external ID and holds same-source pairs without a schema change. It is empty
locally on 2026-12-05.

### Expected results (reference cases, local data)

- **Battistini, Leoncavallo "Prolog" (`/en/person/154`)**, all SLUB:
  - 7233 (052305, matrix 260 aj) + 8017 (052306, 261 aj), shelfmarks Fon-SNP-A 1527 and
    7911, Bestellnummer 85063 → one disc.
  - 9755 (052305) + 9809 (052306), shelfmark Fon-SNP-A 6472 → one disc.
  - 1409 (052305, shelfmark 6961) and 2609 (052306, shelfmark 19632, Bestellnummer
    76084) have no partner on their shelfmark and stay single.
  - Person page: four rows instead of six. Merging the two 052305/052306 discs into one
    is v2.
- **Gigli, Electrola 32-4827:**
  - `/en/disc/12366` (record 11366) + record 685 (32-4830, Serenade) → DB 3158.
  - `/en/disc/13216` (record 12216) + record 12824 (32-4828, Intermezzo) → DB 2304.
  - The two stay **separate** discs (different couplings).
- **DNB Decca F 2052:** 381245691 (Pt. 1, GB 2162) + 381245705 (Pt. 2, GB 2163) → one disc.
- **DNB Odeon Rxx 76591/76592:** one disc with two side numbers.

### Survivor stability and non-public records

- **Survivor:** a group whose records already share a `disc_id` keeps it; a new group
  takes the lowest own disc ID. If a record joins a different group later, the survivor
  is the lower of the current disc IDs, the other one redirects.
- **Non-public records** (withdrawn, or source not publishable): side links are read from
  **all** records, public or not, and group membership does not depend on being public
  (claude's call). A merged pair therefore stays merged when one side is withdrawn: the
  public side stays on the shared disc, the page shows only public statements, and no
  URL changes. A record that comes back is already on its disc. A survivor never moves
  because a record went away for a while.
- A survivor disc whose records are all withdrawn shows the existing "withdrawn" note;
  its redirects keep pointing to it.

### Data model (migration `013_disc_merge.sql`, schema only)

```sql
-- The disc a record had before it was merged; null = disc_id is its own disc.
alter table source_record add column own_disc_id bigint references disc(id);
```

No backfill: every record's current `disc_id` is its own disc until the job merges it.
`disc` rows are never deleted.

### Job `python -m catalogue.jobs merge-discs`

Per run, under `pipeline_lock`:

1. Read the side links (DNB 777, SLUB shelfmarks) and hand decisions; build groups.
2. Desired state per record: in a merged group, `disc_id` = the survivor;
   otherwise its own disc ID (`coalesce(own_disc_id, disc_id)`).
3. Write only records whose `disc_id` differs: set `disc_id`; set `own_disc_id` when the
   record leaves its own disc, clear it when it returns. Batched by record id, one commit
   per batch, `Progress` logging.
4. Redirects: every own disc ID that is no longer any record's `disc_id` gets
   `disc_redirect(old_id → survivor)`; existing rows are updated to the current survivor
   so redirects stay one hop; rows whose old ID is in use again (after an undo) are
   deleted.
5. Refresh the public figures (`refresh_figures`), as the discs backfill does.
6. `--dry-run`: compute and report, write nothing (holds the lock, like `build-works`).
   `--limit N` for the sample runtime estimate.

Report (markdown, like `disc-candidates`): merged pairs per source; unmerged groups by
reason (size, cross-label, decision); links to missing records; about 20 example discs
per source with real rows (external ID, label/number, title, matrix, shelfmark) for the
owner's review.

### Pages

The disc page, search and person lists already read all records of a `disc_id`; sides
come from all records of the disc. One change is needed:

- **Disc title** (claude's call): today the disc title is the anchor record's title. For
  DNB and SLUB that is one side's title, so a merged disc would show only side A in its
  heading and in lists. When a disc has several records of the same source and that
  source catalogues per side (DNB, SLUB), the title is the side titles joined by " · " (owner, 2026-12-05: " / " clashed with the slash in the titles)
  in side order (order: catalogue number, then matrix, then record id). BnF and Discogs
  titles stay as they are.
- The kicker's catalogue number shows both side numbers when they differ
  ("Odeon Rxx 76591 / Rxx 76592").
- **Listen per side** (claude's call; a wrong audio file on a side is a false statement):
  today `DiscPage.listen` offers the disc's first listenable copy on the page, and SLUB
  digitises per side (`…_fon_snp_a_001556_01.mp3` belongs to one side record). On the
  disc page each side row gets the listen link of a copy of **its own record**; a side
  without one shows none. Search and person list rows keep one listen link per disc
  (it plays a side of that disc, which is true).

Both reference records 7233 and 8017 carry the full shelfmark string
`Fon-SNP-A 1527 & Fon-SNP-A 7911` (checked in the payload), so the shelfmark rule covers
them.

The builder checks both reference cases in the browser and fixes small display issues in
the same branch; anything bigger goes back to the owner.

### Review before rollout

From the dry run the owner checks the reference cases plus about 30 random merged discs
(DNB and SLUB) and a few unmerged groups. Wrong merges become `rejected` decisions and,
if they show a pattern, a rule change.

### Rollout

Migration 013 runs with the deploy. Then on staging: `merge-discs --dry-run`, owner
review, `merge-discs`. Documented in `docs/operations.md` ("One-time rollout: disc merge
v1"). After later imports, `merge-discs` runs again (listed with the other follow-up
steps until the data-step registry exists).

## Left to the builder

- SQL shape of the link extraction and batching; whether links are computed in SQL or
  Python.
- Index on `source_record.own_disc_id` if the redirect step needs it.
- Tests: unit tests for links, groups (size rule, SLUB split by Bestellnummer,
  cross-label, decisions, undo, survivor stability); an integration test with the
  reference cases as fixtures; a browser test for the 301 and the joined title.
