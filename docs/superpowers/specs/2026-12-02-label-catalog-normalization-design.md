# EERC: label and catalogue-number normalisation

Status: open questions decided by the owner on 2026-12-03 (see "Decisions"); code implemented
on `feature/eerc-catalog-keys` (2026-12-03), see `docs/superpowers/plans/2026-12-03-label-catalog-normalization.md`.
The evidence runs on the full import, label list v1 and family rules (plan Tasks 1, 3, 5, 7, 8, 9
on the database) are pending the owner's OK and review.
Belongs to step 3 of the order agreed in the disc level design
(`2026-12-02-disc-level-design.md`, "Order with the work level"): disc merging by
normalised label + catalogue number. Not tied to a branch yet.

## Why

EERC wants to show which records in DNB, BnF, SLUB, Discogs and future catalogues
(Europeana, Gallica, CHARM, DAHR, ...) describe the same disc. The matrix links sides
(recordings), but most records that stay unlinked have no matrix at all: 97 % of the
69k unmatched BnF mentions, and large parts of DNB and Discogs. What these records do
have is the issue identity printed on every disc: **label + catalogue number**.

Today both are stored as written (`mention.label`, `mention.catalog_no`) and only the
search compares catalogue numbers, with a crude rule (`normalise_catalog` in
`catalogue/web/search_input.py`: lower-case letters and digits, label ignored). That
is enough to find a number someone types, not to say "these two records are the same
disc".

## Findings (light sample on the local full import, 2026-12-02)

Queries were kept small because a job was running: `tablesample system (1)` on
`mention`, plus one index-supported lookup of 20 BnF records. Numbers are indicative;
phase 0 measures properly.

**Coverage.** BnF, DNB and Discogs mentions all carry a label and a catalogue number;
SLUB about 95 % a label but only about 40 % a catalogue number (107 sampled rows).

**Label spellings.** Distinct raw labels in the 1 % sample: BnF 173, DNB 264, Discogs
726, SLUB 33. Typical variants:

| Source | Examples |
|---|---|
| DNB | `His Master's Voice (LC 0002)`, `Odeon (LC 0015)`, placeholder `ZZ [Label unbekannt] (LC 0758)` |
| Discogs | disambiguators `Apollo (23)`, `Crown (10)`; sub-labels `Victor Red Seal`, `RCA Victor Red Seal`; `Capitol Records` |
| SLUB | `Schallplatte "Grammophon"`, `Gramophone Monarch Record`, `Gramophone Concert Record`, `Disque Pathé` |
| BnF | `DECCA` and `Decca`, `Odéon`, `His master's voice`, `V disc` |

DNB's label code `(LC nnnn)` and Discogs' label ID (already in our payload,
`catalogue/harvest/discogs_extract.py`) are ready-made label identifiers within their
source.

**Catalogue-number spellings.**

| Pattern | Examples |
|---|---|
| separators inside the series letters | `E. G. 1133`, `E.G.1169`, `EG 7945`; `D.B.2409`; `Sp.B 41807` |
| thousands separators | `170.076`, `521.927` (dot); `48 687`, `50 223` (space); `X. 2.620` |
| hyphen or space between series and number | `O-31412`, `O 11998`, `O - 7234` |
| one number per side | `111495/111496` (Odéon), `947970/947971` (Grammophon) |
| DNB qualifiers in brackets | `19714 (2m)`, `2745 (C)`, `62711 (L)`, `48909 (H)`, `T 40576 (2)` |
| Gramophone single-face numbers | `G.C.-3-12140`, `GC 4-42459`, `GC-2-42676 x`, `2-042065` |
| leading zero | `052308`, `03048`, `04875` |
| letter suffix | `14042-F`, `69047-D` (US Columbia) |
| placeholder | `none` (Discogs) |

**A number without a label is worthless.** Of 20 BnF records without matrix, looked up
in the other sources by letters-and-digits equality: `Typic 1099` matches about 50
different labels, `Dounia 154` about 60. With a matching label, 5 of 20 have a
plausible counterpart: `DUCRETET THOMSON Y8752` = Discogs `Ducretet Thomson Y 8752`,
`Columbia LF234` = Discogs `Columbia LF 234`, `Odéon 281559` = DNB
`Odeon (LC 0015) 281559`, `Dounia 173` = Discogs `Dounia 173`, `RCA Victor M 1044` =
Discogs `RCA Victor Red Seal M 1044` (sub-label). `Aeolian-Vocalion M-1044` in DNB has
the same number on a different label.

Conclusions:

1. The label is a mandatory part of the key. **Label normalisation is the harder half**
   and comes first.
2. Catalogue numbers need the same treatment as matrices: clean spelling noise, keep
   characters that carry meaning, rules per label family, uncertain where not
   researched.
3. Some records hold more than one number (side numbers, several issue fields,
   Discogs co-labels). One number per mention is not enough.

## Working principle

As for every EERC level: coarse first, refine step by step. A wrong merge is worse
than a missed one. Every rule is versioned and re-runnable; every key keeps its raw
value; hand decisions survive re-imports.

## Goals

1. **Label registry.** Raw label spelling → a `label` with a stable ID, canonical
   name, matrix family, optional parent (sub-label) and external IDs (DNB label code,
   Discogs label IDs, later Wikidata). Unknown labels still get a usable scope.
2. **Catalogue-number normaliser** `normalize_catalog(label, raw) -> CatalogKey`,
   built like `normalize_matrix`: parts, key string, `uncertain`, version.
3. **Issue rows per record**, so a record can carry several label/number pairs
   (disc number, side numbers, co-labels), each with its key.
4. **Candidate pairs**: records of different sources with equal keys, with the
   evidence that supports or contradicts them. This is the input for the disc-merge
   design (step 3); the merge itself (disc redirect, page changes) is specified there.
5. **Search** uses the new keys instead of `normalise_catalog`.

## Non-goals

- Label history (owners, mergers, dates when a label belonged to which company).
- Country issues and reissues as their own concept (they show up as conflicts, see
  Matching, and stay separate discs).
- Album sets (Columbia Masterworks `MM 603` as one Discogs release).
- Fuzzy matching on title/performer alone, without an equal catalogue key.
- New sources. The design must make adding one cheap, nothing more.

## What we recycle from the matrix work

| From | Reuse |
|---|---|
| `matrix.FAMILIES`, `matrix_family()` | The label families become the top layer of the label registry. `matrix_family()` then looks up the registry, so matrices and catalogue numbers share one label → family mapping. |
| `search_input.LABEL_ALIASES`, `LABEL_WORDS` | Move into the registry (aliases, words that continue a label name). |
| `normalize_matrix` cleaning | NFC, `_` as separator, whitespace collapse, `THOUSANDS_DOT`, round brackets = wrapping, square brackets = cataloguer's addition → parsed but uncertain, marks that are not part of the value. |
| `MatrixKey` shape | `CatalogKey` with `scope`, `series` (letters before the number), `number`, `suffix`, `extra`, `uncertain`, `raw`, property `key`; raw fallback `scope|raw:...` for unparseable values. Unknown labels get scope `generic:<cleaned label>` so different unknown labels never share numbers. |
| `NORMALIZER_VERSION`, `renormalize.py` | A separate `CATALOG_NORMALIZER_VERSION` that also covers the label list; stale rows are re-normalised by a job, as for matrices. |
| Evidence method of the matrix rules | A rule is adopted only if keys it merges agree in title more often than the baseline (the "titles agree x % (baseline y %)" checks documented in `matrix.py`). |
| `linking.title_similarity`, `TITLE_THRESHOLD` | Corroboration of candidate pairs. |
| `link_status`, `link_decision` | Status `candidate` / `confirmed` / `rejected` and hand decisions keyed by the sources' own IDs. |
| Family knowledge | Gramophone letter `O` for size digit `0` and the meaning of leading zeros, Lindström and Gramophone series letters: hypotheses for catalogue-number rules, each to be checked with the evidence method (see Phase 0). |

**The matrices as ground truth.** The most useful recycling is the data itself.
Records whose mentions link to the same recordings with the same coupling carry the
same recordings; when their label spellings also look alike they are very likely the
same disc (not when the labels differ, see Decisions, 1). Their label/number pairs give
a labelled test set for free:

- same coupling, label spellings that look alike but different `label_id` → alias
  missing in the registry (checked by hand, since a different label is a different
  disc);
- same disc, different catalogue key → a normalisation rule is missing;
- equal catalogue key, but the records link to different, non-overlapping recordings
  → the key merges what it should not (country issue, reissue, or a rule error).

Every rule and every alias batch is measured against this set before it is adopted.

## Design

### Label normalisation

Steps for a raw label:

1. Clean: NFC, casefold, strip accents for comparison only, collapse whitespace.
2. Extract and remove source-specific parts: DNB `(LC nnnn)` → label code; Discogs
   `(n)` disambiguator → dropped from the name (the Discogs label ID is taken from the
   payload instead); quotes.
3. Drop generic words at the start or end: `record(s)`, `disque`, `schallplatte`,
   `platte`, `records inc.` (list in the registry, tested).
4. Look up in this order: external ID (DNB code, Discogs ID) → alias → cleaned name.
5. No hit: `label_id` stays null; scope is `generic:<cleaned name>`. Placeholders
   (`ZZ [Label unbekannt]`, empty) give no scope at all and never match.

Registry content lives in a **versioned file in the repo** (e.g.
`catalogue/data/labels.csv`: label, canonical name, family, parent, external IDs,
aliases), reviewed by pull request like the matrix rules; a job mirrors it into the
`label` / `label_alias` tables for SQL joins. Hand-curated lists in the database only
would be hard to review and to reproduce on staging and prod.

Building the first list (coarse first): the raw spellings that cover most mentions
(target: 90 % of mentions per source), grouped automatically by DNB label code and
Discogs label ID, then by the ground-truth pairs above, then reviewed by the owner with
real rows per case. The long tail stays `generic:` and can still match exactly within
its own spelling.

Sub-labels (`Victor Red Seal` under `Victor`, `RCA Victor Red Seal` under `RCA
Victor`) get their own `label` row with `parent_label_id`. Exact label equality is
required for a confirmed match; parent/child equality gives at most a candidate (see
Open questions).

### Catalogue-number normalisation

`normalize_catalog(label, raw) -> list[CatalogKey]` (a list because of side pairs).

General rules, all families:

1. Same cleaning as matrices (NFC, `_`, brackets, whitespace).
2. Placeholders (`none`, `o. Nr.`, `-`, `[ohne Nummer]`, ...) → no key.
3. Bracketed qualifier at the end (`(2m)`, `(C)`, `(L)`) → field `qualifier`, not part
   of the key. Its meaning (DNB) is a research item; Phase 0 checks whether records
   that differ only in the qualifier agree in title.
4. Series letters: dots, spaces and hyphens inside or after the letters are dropped,
   letters upper-cased (`E. G. 1133`, `E.G.1169`, `EG 1133` → series `EG`, number
   `1133`; `O - 7234` → `O`, `7234`).
5. Thousands separators: a dot followed by exactly three digits (`THOUSANDS_DOT`); a
   space only between a 1-3 digit group and an exact 3-digit group in a value with no
   other digits (`48 687` → `48687`).
6. Leading zeros are **kept** (`052308` ≠ `52308`): for Gramophone they encode size or
   category. A family rule may strip them once evidence shows they are noise for that
   family.
7. `a/b` with two numbers of equal length → two keys, `kind = side`; otherwise the
   value is parsed as one and flagged uncertain.
8. A trailing letter after a hyphen or space (`14042-F`, `GC-2-42676 x`) is kept as
   suffix. Upper-cased only where a family rule says case is noise.
9. Anything not matching the general pattern → raw fallback key, uncertain.

Family rules come only with evidence. Hypotheses for Phase 0:

- Gramophone: `G.C.-`/`GC` in front of single-face numbers (`G.C.-3-12140`,
  `GC 4-42459`) is label text, not part of the number; the digit before the hyphen
  (`2-`, `3-`, `4-`) is part of the number (category/size).
- Gramophone family (HMV, Gramophone, Electrola): which letter series (`DA`, `DB`,
  `EG`, `EH`, `EJ`, ...) are shared across these labels, so that HMV `DB 2747` and
  French `Gramophone DB 2747` can be the same disc.
- Lindström: Odeon international numbers with and without `O`/`A` series letter.
- US Columbia: `-D`/`-F` suffix is part of the number (different series).
- Polydor / Grammophon: whether `48 687` and `48687` style is the only variance.

Key: `scope|series|number|suffix`, where scope is the `label_id` (or `generic:...`).
The family is stored alongside for candidate generation across labels of one family.

### Data model (new migration, number after the disc migrations)

```sql
-- Label registry, mirrored from catalogue/data/labels.csv
create table label (
  id               bigserial primary key,    -- stable, public later
  name             text not null,            -- canonical display name
  family           text,                     -- matrix family or null
  parent_label_id  bigint references label(id),
  dnb_label_code   text,                     -- 'LC 0015'
  discogs_ids      bigint[] not null default '{}',
  wikidata         text
);

create table label_alias (
  alias_norm  text primary key,              -- cleaned spelling
  label_id    bigint not null references label(id),
  origin      text not null                  -- 'rule', 'dnb_code', 'discogs_id', 'hand'
);

-- One row per label/catalogue-number pair a record states
create table record_issue (
  id                 bigserial primary key,
  source_record_id   bigint not null references source_record(id),
  position           smallint not null,      -- order in the record
  label_raw          text,
  catalog_raw        text,
  label_id           bigint references label(id),
  family             text,
  catalog_key        text,                   -- CatalogKey.key, null if none
  kind               text not null default 'disc' check (kind in ('disc', 'side')),
  qualifier          text,
  uncertain          boolean not null default false,
  normalizer_version text not null,
  unique (source_record_id, position, catalog_key)
);
create index record_issue_key on record_issue (catalog_key);
create index record_issue_record on record_issue (source_record_id);
```

`mention.label` and `mention.catalog_no` stay as they are (display, search by raw
text). Records are never deleted, so issue rows can be re-derived at any time.

### Import

Importers get an optional contract function `issues(payload) -> list[IssueData]`
(label raw, catalogue raw, kind, external label ID). Default: the label/number pairs
of the record's mentions, de-duplicated. Source-specific:

- **Discogs:** all entries of `payload["labels"]` with their IDs (today only the first
  label is used, co-labels are lost).
- **BnF:** every `071` ind1=0 field (label `$b`, number `$a`).
- **DNB:** every `028` ind1=3 field; the label code from the label text.
- **SLUB:** the `(Label)` and `(Katalognummer)` view values.

`run_import` writes issue rows on insert and payload change, in the same transaction
as the mentions. A backfill job derives them for the existing full import (set-based
where possible; runtime measured locally before staging).

### Matching (candidate generation)

A job builds candidate pairs of records from **different sources** with an equal
`catalog_key` (same scope, so same label). Evidence per pair:

| Evidence | Effect |
|---|---|
| shared matrix key on any side | strong support |
| title similarity ≥ `TITLE_THRESHOLD` | support |
| shared person (by person ID) | support |
| overlapping year range | weak support; disjoint ranges by more than 5 years: against |
| both records have matrices, none shared | strong against (country issue, reissue, error) |
| key uncertain, or label is `generic:` | needs two supports, as uncertain matrix keys need a second source |

Status: `confirmed` with equal label and at least one support and nothing against;
`candidate` otherwise; `rejected` only by hand. Pairs of parent/child labels are
generated as `candidate` only, never confirmed automatically. Pairs across different
labels of one family (HMV / Gramophone / Electrola `DB 2747`) are **not** disc
candidates: a different label is a different disc, even with the same matrices (see
Decisions, 1).
Decisions are stored like `link_decision`, keyed by the sources' IDs and the raw
values. How confirmed pairs become merged discs is the disc-merge design's job.

### Search

`parse_query` uses the label registry for the label prefix and `normalize_catalog`
for the rest; the exact jump compares `record_issue.catalog_key` (indexed) instead of
`regexp_replace` over `mention.catalog_no`. Without a recognised label, the input is
normalised under each family, as matrices are today. Perfcheck budgets apply.

## Phases (for the implementation plan)

0. **Evidence** (when no import job runs; full-table queries are heavy):
   label spelling inventory per source with counts; catalogue-number shape inventory
   per family; the ground-truth set from shared-matrix record pairs; baseline: how
   many pairs the crude letters-and-digits rule plus exact label finds, and how many
   it gets wrong. Report with real rows per case for the owner.
1. **Label registry v1**: top spellings, DNB codes, Discogs IDs, owner review.
2. **Catalogue normaliser v1**: general rules plus those family rules that pass the
   evidence check; unit tests from the real values in this document.
3. **Storage and backfill**: migration, importer contract, backfill and re-normalise
   job.
4. **Candidates**: job and report (pairs per source pair, confirmed/candidate,
   conflicts). Input for the disc-merge design.
5. **Search switch** to the new keys.

## Anti-goals

- Two different discs presented as one.
- Matching on a number without a label.
- Dropping characters whose meaning is not researched (leading zeros, suffix letters,
  qualifiers stay available in the row even when not part of the key).
- Label lists that exist only in one database.

## Risks

- **Same number, different disc within one label**: country issues (Columbia, Odeon
  international numbering), reissues under the same number years later, re-used
  numbers. Mitigation: confirmed only with support and no conflicting matrices.
- **DNB qualifiers** may carry meaning (pressing, size); if Phase 0 shows that, they
  move into the key for the affected families.
- **Label list effort**: hundreds of spellings per source. Mitigation: external IDs
  and ground-truth pairs group most of them automatically; the long tail stays
  `generic:` and still matches identical spellings.
- **Load**: backfill and candidate job touch about a million records; both run as
  jobs outside import runs and are measured locally first.

## Decisions (owner, 2026-12-03)

1. **Keep the levels apart.** A disc is identified by label + catalogue number. Two
   records with the same matrices (same recording, even the same coupling) on different
   labels are the same *recordings* on *different discs* (HMV `DB 2747` and French
   Gramophone `DB 2747`). Shared matrices link at the recording level and count only as
   evidence that two records with the same label and catalogue key are one disc; they
   never merge discs on their own. Spelling variants of one label (`DECCA` / `Decca`)
   are the same label via the registry.
2. **Sub-labels** (`Victor Red Seal`) get their own `label` row with
   `parent_label_id`; parent/child matches are candidates only.
3. **Label list as a file in the repo** (`catalogue/data/labels.csv`), mirrored into
   the database by a job.
4. **Public label pages later**: `label` IDs stay stable so `/label/<id>` is possible;
   not built now.
