# Matrix keys: catalogue numbers, label scopes, combined run-outs (issue #104, part b)

Status: approach approved by the owner 2026-12-12 (rules in the key derivation, (b) before (a));
design approved 2026-12-12. Label family assignments
still need the owner's OK per label (see "labels.csv").

## Why

One recording should be one `recording` row. The probe in #100 found Caruso's "E lucevan
le stelle" on 30 matrix keys for essentially two matrices (Victor A 8346 and B 998), and
Caruso overall on 1,610 "recordings" from 4,182 mentions. Inflated recording counts make
every research question in #100 (takes, popularity, canon) answer wrongly. Progress is
measured against the dissertation tables (#100), not coverage percentages.

The owner chose (2026-12-12) the long-term target **(a): the key follows the matrix
series, i.e. who recorded** (Victor A 8346 is one recording on Victor, HMV, Gramola and
Opera Disc; Zonophone 416 and G&T 416 are two). This document covers only the groundwork
**(b)** that (a) builds on. (a) gets its own design later (follow-up issue).

## Findings (local DB, 2026-12-11/12)

- 871,498 recordings, 506,002 of them in a `generic:<label text>` scope.
- **Catalogue number read as matrix.** The chosen matrix value equals the record's own
  catalogue number (letters/digits only) or contains it: Discogs 4,059 equal + 77,410
  containing (51,844 of these on `raw:` keys), DNB 1,593 + 2,906, BnF 691 + 602,
  SLUB 68 + 106. Typical Discogs run-outs: `3196-B` (Brunswick 3196), `24755-A`
  (RCA Victor 24755), `D16358B` (Victor 16358).
- **Label text as scope.** Generic scopes come from the raw label text, so one registry
  label sits in up to 5 scopes (Victor: 5). Scoping by registry label instead of text
  alone reduces generic recordings from 506,002 to 487,963 (-18,039). Gramophone
  companies without a family in `labels.csv` ("Gramola" LC 0011, Disco "Grammofono"
  LC 0006, La Voz de su Amo LC 0004, La voce del padrone, ...) keep A 8346 apart from
  `gramophone|A|8346|`.
- **Combined Discogs run-outs.** Matrix, catalogue number and marks in one string:
  `7-52002 GT A8346`, `A8346 7-52002 ▽`, `48215B Mechan. Copt. 1938 7903 ½ GR 8 Made in
  Germany`, `Side A: 7-*52002P A8346 2S8`.

## Goals

1. A value that is the record's own catalogue number is not a matrix.
2. The scope of a key comes from the label registry (`labels.csv`), not from label text.
3. A combined value whose only matrix-like part is one parseable matrix is keyed by it.
4. All existing mentions get the new keys through a batched, resumable job; recordings
   merge and split accordingly.
5. Measured effect: fewer recordings per real recording on Tab. 8/9/10/13, no loss in
   found rows, no new false merges in a checked sample.

## Non-goals

- Matrix series across labels (part (a)): Victor matrices on HMV stay a different scope
  from Victor until (a).
- Gramophone/Columbia catalogue-number *shapes* (`2-52479`, `052063` as G&T catalogue
  numbers even when they are not the record's own number): this needs per-family research
  and belongs to (a).
- Sub-series against false merges (Zonophone vs G&T, Columbia eras): part (a).
- Re-import of sources; website changes.

## Anti-goals

- New false merges: a rule that joins different recordings is worse than a missed join
  (principle of `catalogue/matrix.py`). Every rule must be conservative: when in doubt,
  keep the value as it is today.
- A full run on the local `catalogue` database or staging without the owner's OK and a
  runtime estimate.

## Approaches

1. **Rules in the key derivation + re-key job (chosen).** `normalize_matrix` gets the
   record's catalogue number and the registry match; `NORMALIZER_VERSION` goes 5 -> 6;
   the existing `renormalize` merges/splits recordings with redirects. New imports produce
   the same keys as the backfill.
2. **Merge job on top of the existing keys, parser unchanged.** Rejected: every import
   would recreate the wrong keys, and (a) needs the rules in the parser anyway.
3. **Rebuild recordings from scratch.** Not needed: only `mention` and `link_decision`
   reference `recording.id`; works and discs hang on mentions. IDs need not stay stable
   before go-live (owner, 2026-12-12), so a rebuild is allowed if `renormalize` hits
   limits (runtime), but it is not the plan: `renormalize` already handles hand
   decisions and redirects.

## Design

### Key derivation

`normalize_matrix(label, raw)` keeps its signature for existing callers; a new entry point
(name left to the builder, e.g. `derive_key(raw, *, label, catalog_no, label_match,
variants=())`) applies the three rules and is what the importers, `renormalize` and
`link_unparsed` call.

**Rule 1: own catalogue number.** Compare on a compact form (case-folded, letters and
digits only, NFKC so `ᴮ`/`²` fold). A value is the catalogue number if its compact form
equals the compact catalogue number, optionally followed by one side token (`A`, `B`, a
digit `1`/`2`) and optionally preceded by one letter that Discogs shows before Victor-
style numbers (`D16358B`, `J16466A`) — the builder confirms the prefix letters on a
sample and lists them; without confirmation only the plain form counts.
- The value is then not used for the key. If the mention has other values (Discogs
  `matrix_variants`), the first variant that is not the catalogue number and is linkable
  gives the key; `matrix_raw` stays as stored (the page shows it), the key records which
  value it came from (builder's choice of field). Otherwise the mention gets **no
  recording** (`linkable` false), like matrixless entries (owner's decision of
  2026-12-04: no matrix -> record page only).
- Only the mention's own catalogue number counts (`mention.catalog_no`), never numbers of
  other records.

**Rule 2: scope from the registry.** The label is resolved with `Registry.resolve()`
(Discogs label ID where the record has one, via `record_issue`; else the label text):
- registry label with a family -> scope = family (as today for family labels);
- registry label without a family -> scope `label:<parent_id or id>`;
- unknown label -> `generic:<cleaned name>` (as `LabelMatch.scope` does today);
- placeholder or no label -> today's `generic:` scope of the raw text (unchanged).
The family's parsing rules apply whenever the registry gives a family, also when the
label text has none of the family's words. Because the key now depends on `labels.csv`,
the mention's normalizer version includes the registry digest, as catalogue keys already
do (`catalog_normalizer_version`): editing `labels.csv` makes all mentions stale.

**Rule 3: combined values.** If the whole value does not parse, split it into tokens
(whitespace; `Side A:`/`Side B:` prefixes and marks `▽ ✲ * ~`, `Made in ...`,
`Mechan. Copt. <year>` removed), drop tokens that are the catalogue number (rule 1), and
try the family parser on the remaining token groups. If exactly one group parses as a
matrix and nothing else digit-bearing is left except take/engineer marks the family
rules already know, that matrix is the key, marked `uncertain`. Otherwise the value keeps
its `raw:` key (today's behaviour). Joining adjacent tokens (`A 8346`) is part of the
parse; the builder defines the grouping from a sample of the 51,844 raw keys and
documents the accepted shapes in `docs/catalogue-matrix-notes.md`.

### labels.csv

Gramophone companies and other labels that should get a family are proposed as a list
(label, ID, mentions, evidence) and changed only with the owner's OK per label (rule from
the label normalisation design). First candidates: "Gramola" Record (LC 0011), Disco
"Grammofono" (LC 0006), La Voz de su Amo (LC 0004), La voce del padrone. Victor and
Victrola stay without a family until (a).

### Re-key job

`renormalize` today re-keys all stale mentions in one transaction without progress. With
every mention stale (about 1.08 M) that breaks the AGENTS.md rules. The job is changed to:
- process stale mentions in batches grouped by recording (all stale mentions of a
  recording in the same batch; unlinked stale mentions in their own batches), one commit
  per batch, resumable through `normalizer_version`;
- log progress with `catalogue.progress.Progress`;
- write only mentions whose key, take or uncertain flag changed, plus the version;
- keep merge/split/redirect/hand-decision behaviour as it is.
Before any full run: runtime on a ~10,000-mention sample, extrapolated, in the issue;
the job must stay below 3 hours on staging, otherwise it is split. Relinking
(`relink_recordings`) and `refresh_figures` run per batch / at the end as today.

### Order of rollout

Code + tests -> sample measurement -> owner OK -> local full run -> baseline comparison
-> PR -> staging (deploy, then the re-key job once).

## Measure

- Baseline script `D:\catalogue-data\reference\baseline-2026-12-11\baseline.py`, before
  and after, results under `issue-104-before`/`issue-104-after`, posted in #104:
  `recordings_per_found_row`, found rows of Tab. 8/9/10/13.
- Caruso "E lucevan le stelle": keys before (30) and after, listed.
- Recording count total and per family before/after.
- False-merge check: random sample of 50 recordings that gained mentions through the new
  rules, with titles side by side, for the owner's review (real data rows per case).

## Left to the builder

Function names and where the rules live in `catalogue/matrix.py`; the exact token
grouping of rule 3 (from samples, documented); the batch size; how a mention records which
value gave its key; tests (unit tests per rule with the real values quoted above,
integration test of the batched re-key with merge and split).

Refs #104
