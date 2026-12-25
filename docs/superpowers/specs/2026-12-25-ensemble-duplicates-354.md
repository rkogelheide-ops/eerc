# Duplicate ensemble entries merged (#354): counts and design

Status: proposal, waiting for the owner's decisions (see "Open decisions"). Implementation plan:
`docs/superpowers/plans/2026-12-25-ensemble-duplicates-354.md`. Classification: normal (a merge rule
that shifts build results). Counts are from the local build 19 (`live` schema, 2026-12-25), read-only;
nothing was written to the database.

## Why

The catalogue often holds one ensemble two or more times: once per source authority (a Discogs artist,
a BnF record, an SBN record, a GND or Wikidata entry) and sometimes twice within Discogs. The person
duplicate merge (#62, `catalogue/person_duplicates.py`) leaves ensembles out (`is_pseudo`) and needs a
person-shaped name key, so it never merges them. Two effects:

- A record's ensemble is split over several pages ("Concerts lamoureux. Orchestre" 3682,
  "Orchestre Des Concerts Lamoureux" 58834, "Orchestre des Concerts Lamoureux" 209685).
- The ensemble name links of #266 leave a credit unlinked when its name fits two entries (owner,
  2026-12-25). About 26,000 to 28,000 ensemble credits are unlinked for that reason; part of them
  would link once the duplicates are one entry ("Harry Jackson's Tanz-Orchester", 12063 and 75176).

## Goals

- Entries of kind `ensemble` whose names have the same normalised key (k1 of
  `catalogue.ensemble_names`) and are shown to be one ensemble become one entry; their credits move.
- What is not shown to be one ensemble stays apart, and the reason is counted.
- The merge runs in the build, every build, before the ensemble name links.

## Non-goals

- Grouping by credited name variants (the names under which the sources credit an entry). See
  "Counts": chained through the variants, the groups grow to 153 entries that mix the Berlin State
  Opera with the Odeon house orchestra.
- Fuzzy matching, translation of names ("Wiener Philharmoniker" / "Vienna Philharmonic"),
  place-free keys (k2) for merging.
- Keeping more than one Discogs ID per entry (see "Open decisions", 2).
- Persons: #62 stays as it is.

## Counts

All 21,064 rows of kind `ensemble` were read once and grouped in Python by `keys(name)`. Credits,
years and recordings were read only for the entries in a group (3,111), in eight read-only chunks.

### Groups

| | groups | entries |
|---|---:|---:|
| names generic (`is_generic`, never grouped) | | 531 |
| share k0 (exact key) | 852 | 1,754 |
| share k1 (normalised key) | 1,414 | 3,111 |

(#266 counted 1,484 groups with its own normalisation; this design uses the k1 of the merged module.)
Sizes of the k1 groups: 1,189 of two, 182 of three, 34 of four, 9 of five to nine. The groups hold
213,798 credits and 99,698 (entry, recording) links.

### By source of the entries

Origin of an entry: `auth` if it has a GND or Wikidata ID, else `discogs`, else `bnf`, else `sbn`.

| shape | groups | entries | credits | groups with 2+ Discogs IDs |
|---|---:|---:|---:|---:|
| discogs + sbn | 533 | 1,160 | 66,069 | 46 |
| discogs only (Discogs-internal) | 362 | 749 | 13,384 | 362 |
| bnf + discogs | 214 | 444 | 15,950 | 15 |
| auth + sbn | 118 | 256 | 67,968 | 1 |
| bnf + discogs + sbn | 53 | 174 | 14,594 | 7 |
| sbn only | 46 | 94 | 1,800 | 0 |
| bnf + sbn | 25 | 52 | 979 | 0 |
| auth + discogs (+ others) | 37 | 112 | 21,634 | 31 |
| auth + bnf (+ sbn) | 25 | 68 | 11,389 | 0 |
| bnf only | 1 | 2 | 31 | 0 |

So most duplicates are across sources (an SBN or BnF record next to a Discogs artist): 180 groups
contain an authority entry, 362 are Discogs-internal. One group holds two different Wikidata IDs
("Glenn Miller Orchestra", Q19665809, and "Glenn Miller & His Orchestra", Q2446255: Wikidata keeps the
original band apart from the later band).

### Evidence beyond the name

- **Distinctive words**: words of k1 outside `GENERIC_WORDS`. 961 groups have two or more
  ("harry jackson", "concerts lamoureux", "birmingham city"), 453 only one ("cornel", "tuxedo",
  "musette", "king", "men", "alhambra").
- **Shared recording**: two entries of the group are credited on mentions of the same recording
  (two sources describing the same side): 321 groups.
- **Years** (`mention.year_from` of the credits): 716 groups have two or more entries with years;
  39 of them have entries more than ten years apart. Most of those are one long-lived ensemble
  (Tonhalle-Orchester Zürich 1929 and 1948-1950, John Kirby 1939-1953 and 1955), so years are no
  usable blocker.
- **House orchestras**: names made of a label word and ensemble words ("Orchestre Odéon",
  "Orchestra Odeon", "Polydor-Orchester", "Zonophone Orchestra", "Victor Band"): 72 groups. These are
  different studio orchestras per country and decade under one label name.

### Twenty groups

Rule outcome as proposed below (merge / why not). The verdict is the agent's reading of the names,
IDs, credits and years, for the design only, not a measure.

| # | key | entries (id name, credits, years, IDs) | rule | verdict |
|---|---|---|---|---|
| 1 | harry jackson orch tanz | 12063 Harry Jackson's Tanz-Orchester 16, 1930-31, bnf; 75176 same name 40, 1929-36, discogs | merge, keep 75176 | same |
| 2 | cornel trio | 20167 Cornel-Trio 534, 1948-56, discogs; 42281 Cornel-Trio 31, 1956-57, wikidata+discogs; 107146 Cornel-Trio 4, 1949, discogs | merge (shared recording), keep 42281 | same |
| 3 | geza komor orch tanz | 39111 Tanz-Orchester Géza Komor 221, 1928-37; 195877 same 4, 1928 (both discogs) | merge, keep 39111 | same |
| 4 | lucky millinder orch | 17811 bnf 4; 32378 discogs 184; 218867 sbn 2 | merge, keep 32378 | same |
| 5 | concerts lamoureux orch | 3682 GND+Wikidata 390; 58834 discogs 92; 209685 sbn 67 | merge, keep 3682 | same |
| 6 | birmingham city orch symphony | 4108 GND+Wikidata 89; 199093 sbn 33 | merge, keep 4108 | same |
| 7 | bud freeman orch | 25617 Bud Freeman And His Orchestra 11; 45157 same 33 (two Discogs IDs) | merge, keep 45157 | same (Discogs-internal) |
| 8 | egon kaiser orch tanz | 65656 Egon Kaiser Tanz-Orchester 95; 189093 Egon Kaiser Tanzorchester 6 (two Discogs IDs) | merge, keep 65656 | same (Discogs-internal) |
| 9 | john kirby orch | 17203 bnf 6, 1940; 21264 discogs 247, 1939-53; 210071 sbn 2, 1955 | merge, keep 21264 | same, years 15 apart |
| 10 | orch tonhalle zurich | 7609 GND+Wikidata 23; 26542 discogs 160, 1948-50; 219217 sbn 4, 1929 | merge, keep 7609 | same, years 19 apart |
| 11 | glenn miller orch | 16118 GND+Q19665809 238; 17713 Q2446255 2,418; 198977 sbn 16 | never: two Wikidata IDs | two bands; the SBN entry stays unassigned |
| 12 | odeon orch | 9482 bnf; 30796 discogs 306; 175788, 197052 discogs; 211791, 213212 sbn | never: house name | different house orchestras |
| 13 | new orch symphony | 10527 Wikidata+bnf 5; 175722, 176755 discogs; 217830 sbn (1919-1931) | no: one word, no shared recording | unclear, several London studio orchestras |
| 14 | king orch | 32317 The King And I Orchestra 28, 1951-53; 47693 King's Orchestra 69, 1914-20; 219951 sbn 46, 1916-20 | no: one word, no shared recording | different ("And I" are connectors) |
| 15 | chor men | 33782 Men's Chorus; 35667 Chorus Of Men; 64827 Men s Chorus; 201207 sbn | no: one word, no shared recording | generic, different |
| 16 | alhambra orch | 94102 Alhambra Orchestra 1916-17; 99181 Orchestre De L'Alhambra 1931; 217729 sbn 1913-16 | no: one word, no shared recording | London and Paris: different |
| 17 | musette orch | six entries, discogs and sbn, 1933-1951 | no: one word, no shared recording | generic, different |
| 18 | bauern bayrische kapelle | 54532, 86023, 86175 Bayrische Bauernkapelle (three Discogs IDs, 1909 and 1929) | no: one word, no shared recording | generic, unclear |
| 19 | cameo dance orch | 21222 The Cameo Dance Orchestra 1956-57; 48264 Cameo Dance Orchestra 1922-27; 223821 sbn | no: one word, no shared recording | probably different (decades apart) |
| 20 | tuxedo orch | 16296 bnf 2; 95204 discogs 56; 108561 Tuxedo-Orchester; 134710 discogs 1; 222109 sbn 1 | no: one word, no shared recording | probably the same; a loss the rule accepts |

The #261 cases: "Harry Jackson's Tanz-Orchester" merges (row 1), "Tanz-Orchester Géza Komor" merges
(row 3; the second #266 candidate 221344 "Geza Komor Orchestra" has another k1 and stays apart).
"Kapelle Eugen Jahn" (98644) and "Eugen Jahn Mit Seinem Orchester" (31560) do not merge: `kapelle` and
`orch` are different ensemble words, and 31560 is linked only through its credited name "Kapelle Eugen
Jahn" (100 credits), which this design does not use.

### Credited name variants

Grouping by entry names and credited names (on two or more credits, as the #266 index) gives 1,623
groups of 4,263 entries on the 75 % of the entries whose variants were read, 317 of them only through
a variant. But the groups chain: the largest holds 153 entries ("Carl Woitschach Mit Seinem
Blasorchester", "Odeon-Kammer-Orchester", "Orchester Der Reichsoper, Berlin", "Staatsoper Orchester",
...), because Discogs credits several entries with the same short name. Variants are left out.

## Rule

For the entries of kind `ensemble` (`catalogue/ensemble_duplicates.py`, pure; stage B2 applies it):

1. **Group** by k1 of the entry's own name. A name whose k1 or k2 is generic is never grouped (as in
   #266). No chaining: an entry has one name and so one group.
2. **Never merge** a group (outcome per group, counted):
   - `authority_conflict`: two different GND IDs or two different Wikidata IDs in the group. GND and
     Wikidata keep them apart on purpose, and `person.gnd` / `person.wikidata` are unique.
   - `house_name`: a distinctive word is a label name (a fixed list in
     `catalogue/data/ensemble_house_words.txt`: odeon, polydor, zonophone, victor, columbia, gramophone,
     parlophon(e), beka, homocord, brunswick, decca, pathe, edison, vocalion, okeh, lindstrom, favorite,
     electrola, telefunken, imperial, grammophon, hmv, cetra, fonotipia, regal, regent).
   - `exception`: a pair in `catalogue/data/ensemble_merge_exceptions.csv` (`drop,keep,reason` with
     `kind:id` values, as the person exceptions of #62), for cases the owner rules out later.
3. **Evidence**, at least one:
   - `two_words`: k1 has two or more distinctive words (outside `GENERIC_WORDS`).
   - `shared_recording`: two entries of the group are credited on mentions of the same recording
     (`coalesce(own_recording_id, recording_id)`).
   Else the outcome is `one_word` and the group stays apart.
4. **Survivor**: the entry with a GND or Wikidata ID; else the one with the most credits; ties to the
   lower ID. The others merge into it with the existing in-memory merge (`_Persons.merge` and `_write`
   of `rebuild/stage_b_persons.py`): credits move, merged rows are deleted, the survivor keeps its own
   IDs and takes the IDs it lacks from the merged rows.

On build 19 this gives:

| outcome | groups | entries merged away |
|---|---:|---:|
| merge (`two_words` 888, `shared_recording` 83) | 971 | 1,153 |
| `one_word` | 370 | |
| `house_name` | 72 | |
| `authority_conflict` | 1 | |

19,224 credits move to a survivor; 190 entries merge into an authority entry. Survivors: 741 Discogs,
135 authority, 32 BnF, 63 SBN entries. 286 merged groups hold two or more Discogs IDs; 302 Discogs IDs
are dropped from the rows, because `person.discogs` holds one ID (open decision 2).

Without the evidence step (every group without conflict or house name merges) it would be 1,341
groups and 1,594 entries; that variant would also merge rows 13 to 20.

### Where it runs

Stage B2, `run_persons`: after `set_kinds` "kinds before name links" (the entries are only ensembles
from then on) and before `_analyze` and `link_by_name`, as `_timed("ensemble duplicates", ...)`. The
second `set_kinds` sees the merged rows. Counts go into the B2 result as `ensemble_duplicates_<outcome>`.

### Stable IDs (#199)

Nothing new is needed. A merged-away entry is no public group; the `ids` step after B5 matches the
registry IDs of the last build by authority IDs (anchor) and credits (members). The survivor keeps its
own IDs, so its old ID carries over by anchor; a merged-away old ID redirects to the group that took
most of its credits, which is the survivor. A merged-away Discogs ID that the survivor does not keep
gives no anchor, but the credits still lead the redirect there. A later build that stops merging a
pair (an exception added) gives the merged-away entry a new ID; its old ID was a redirect and becomes
active again only if the registry rule matches it, as for persons.

### Merge evidence for recordings and discs

Ensemble credits linked by authority count as performer evidence in `catalogue/recording_evidence.py`
and `catalogue/disc_candidates.py`. After the merge, a Discogs credit and an SBN credit of the same
ensemble point to one entry, so more recording and disc merges find shared performers. That is
correct evidence, but it shifts merges in B4/B5, so the staging diff will show more than the ensemble
pages (open decision 3).

## Runtime

- Keys for the 21,064 entries: 5.8 s in Python on the laptop; grouping and decisions well below 1 s.
- Shared recordings: one query for the members of the one-word groups only (453 groups, 1,011 entries),
  `select distinct person_id, coalesce(own_recording_id, recording_id)` over their credits. Read for
  all 3,111 group members it took 165 s in eight chunks on the cold laptop; for the 1,011 entries about
  a third of that. Estimate: under 1 min on staging.
- Credits per entry (for the survivor): one grouped count over `mention_person` for the 3,111 members,
  about 1-3 min on the laptop, less on staging. Alternative: the count of `ROLE_COUNTS_SQL` that
  `set_kinds` already reads just before; the plan reuses it.
- Writes: about 19,000 credits remapped and 1,153 rows deleted with `_write`: seconds.
- Total: about 2 min more for B2, measured in the pipeline ("B2 ensemble duplicates" line of a staging
  sample build). No local build (C: has about 11 GB free).

## Measures ("Done when")

1. The read-only report `python -m catalogue.ensemble_duplicates report OUT` writes `merges.csv` and
   `blocked.csv` (as the #62 report) and counts the ensemble credits of a 4 % sample that are ambiguous
   for #266 today and would link after the merges. That count could not be taken yet: the local
   database was stopped for maintenance during the counts (see the issue comment).
2. On staging: entries merged per outcome, the B2 runtime line, and the ensemble credits newly linked by
   #266 by method, posted on #354.

## Open decisions

1. **Evidence**: merge only with two distinctive words or a shared recording (recommended: 971 groups,
   the one-word groups like "Tuxedo Orchestra" stay apart), or every group without a conflict
   (1,341 groups, includes "Men's Chorus", "Alhambra Orchestra", "King's Orchestra")?
2. **Discogs-internal duplicates**: merge them (recommended; 228 of the 971 groups; "Bud Freeman And His
   Orchestra" twice) and keep only the survivor's Discogs ID on the row (302 IDs dropped, the page links
   one Discogs artist), or leave groups with two Discogs IDs apart (then 286 groups fewer)? Keeping
   several Discogs IDs per row would need a schema change and is not proposed.
3. **Recording and disc evidence**: let the merged entries count as one performer for recording and
   disc merges (recommended: it is the same ensemble), or keep the merge out of that evidence so the
   staging diff shows the ensemble change alone?
4. **Survivor**: the authority entry, even when a Discogs entry has more credits (recommended, as #62:
   the authority name stays the page name; "Cornel-Trio" keeps 42281 with 31 credits over 20167 with 534,
   whose ID then redirects), or the entry with the most credits?
