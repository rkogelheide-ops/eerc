# Ensemble credits linked by name (#266): counts and design

Status: approach 2 decided by the owner on 2026-12-25 (see "Decided"); one question is open
(merge evidence, see "Open decision"). Implementation plan:
`docs/superpowers/plans/2026-12-25-ensemble-linking-266.md`. Classification: normal (it changes
a linking rule and shifts build results). Counts are from the local build 19 (`live` schema, 2026-12-25),
read-only, on a sample; nothing was written to the database.

## Why

Ensembles are performers and are treated like persons (owner, 2026-12-22, #64). Of the
260,081 credits with role category `ensemble`, 133,767 are linked to no person row.
`catalogue.name_linking.link_by_name` does not look at them: it leaves out every credit whose
category is `ensemble`, and `linkable` rejects every name with an ensemble word (`is_pseudo`).
The person index leaves out the ensemble entries for the same reason. So "Kapelle Eugen Jahn"
on a DNB record stays plain text although the catalogue has an entry of that name.

## Goals

- An ensemble credit without authority hints is linked to an existing ensemble entry when
  its name identifies exactly one entry.
- A credit whose name fits several entries stays unlinked, as with person names.
- Links are re-evaluated on every run and only changed rows are written, as with person names.

## Non-goals

- Merging duplicate ensemble entries. It is the largest blocker (see counts), but it is a
  rule of its own: #354.
- New ensemble entries for credits that match nothing.
- Credits that are not in the category `ensemble` but carry an ensemble name (a `performer`
  credit "X Orchestra"): they stay out, as today.
- Conductors or leaders of ensembles (#102 for the role split); "Orchester X" never links to
  the person X.
- The parser leftover "d'orchestre Géza Komor": a parser fix, #355.

## Anti-goals

- No fuzzy matching (edit distance, trigrams): a near name is often a different ensemble
  ("Orchester der Staatsoper" and "Orchester der Städtischen Oper").
- No translation tables for city or ensemble names in this step ("Londoner" to "London",
  "Wiener Philharmoniker" to "Vienna Philharmonic"). Such forms are reached only where an
  entry already carries them as a credited name.
- No lookups against GND, Discogs or Wikidata during linking (AGENTS.md, external data).
- No link for a name made only of ensemble and generic words ("Orchester", "Symphony
  Orchestra", "Tanz-Orchester").

## Constraints

- AGENTS.md data rules: rules are developed against samples, the full run happens in the
  pipeline (staging); runtime is estimated before a full run; only changed rows are written.
  The one migration is schema-only: the new method value `ensemble_members` in the check of
  `mention_person.link_method`, added `not valid` and validated in a second file, as 031/032.
- C: has about 11 GB free: no local build for this issue. Measures run on staging.

## Counts

Sample: `mention_person tablesample system (10) repeatable (266)`, credits with role category
`ensemble`: 25,683, of which 13,031 are unlinked (factor 10.27 to the 133,767 of the full
count). Scripts and SQL are not kept in the repository.

### What the unlinked ensemble credits are

| | sample | share |
|---|---:|---:|
| unlinked ensemble credits | 13,031 | |
| from DNB | 12,503 | 96 % |
| from SLUB | 528 | 4 % |
| with authority hints | 0 | |
| on a mention linked to a recording (confirmed or candidate) | 11,832 | 91 % |
| distinct credited names | 4,336 | |

Discogs, BnF and SBN ensemble credits carry authority hints and are linked by authority
already. The linked ones in the sample: 8,725 to ensemble entries, 2,565 to rows of kind
`person`, 1,362 to placeholders.

### The entries they could link to

- 21,064 rows of kind `ensemble`; 18,264 have a Discogs ID, 818 a GND or Wikidata ID.
- 45,623 (entry, credited name) pairs from authority links: the names under which the
  sources credit each entry ("Kapelle Eugen Jahn" 100 times on entry 31560).
- **Duplicates**: 1,484 groups of entries share a normalised name (3,559 entries); 515 of
  these groups hold two or more different Discogs IDs, so Discogs itself has the duplicate
  ("Harry Jackson's Tanz-Orchester" is 12063 and 75176). Of the 37,224 exact name keys,
  2,146 belong to more than one entry.

### Name keys

- **k0, exact**: casefolded, accents and punctuation dropped.
- **k1, normalised**: k0 words without articles and connectors (the, das, de, of, du, der,
  von, and, und, et, his, sein, mit, possessive 's), a leading "d'" or "l'" dropped, ensemble
  words mapped to one form (Orchester, Orchestra, Orchestre, Orkester and "Tanzorchester"
  split to "tanz" + "orch"), word order ignored. "Orchester Michailow" and
  "Michailow-Orchester" get the same key, as do "Grand Orchestre Philharmonique of Paris" and
  "... de Paris".
- **k2, without place**: k1 without a trailing ", Berlin" or "<Berlin>".
- Entry names and credited names count; a credited name counts if it is on two or more
  credits (the threshold of the person index; with one credit the numbers barely change).
- A name whose k1 has only ensemble and generic words never links (180 credits).

### Results on the 13,031 unlinked credits

| approach | linked | ambiguous | no entry | linked, full estimate |
|---|---:|---:|---:|---:|
| exact, entry names only | 3,523 (27 %) | 1,508 | 8,000 | ~36,000 |
| A: exact, names and credited names | 5,396 (41 %) | 3,043 | 4,592 | ~55,000 |
| B: A, then k1, then k2 | 5,974 (46 %) | 3,362 | 3,695 | ~61,000 |
| C: B, ties settled by the recording | 6,555 (50 %) | 2,781 | 3,695 | ~67,000 |

C by source: DNB 6,399 linked of 12,503, SLUB 156 of 528. In C, 581 credits are linked through
the recording: their name fits several entries, and exactly one of them is linked by
authority on a mention of the same recording (the `_present` rule of the person links).

Other forms, counted on what C leaves unlinked or ambiguous:

- **Leader form** ("Orchester X", "X und sein Orchester", "X's Tanz-Orchester"), with X linked
  to a person by the person rules: 257 credits (2 %) find exactly one person. Some are wrong
  ("Silver Stars Band" to "Silver Stars (2)"), and the credit would land on the leader's page.
- **Recording context without a name match** (the recording has exactly one ensemble entry):
  339 credits, 181 of them share no word with that entry. Too loose.
- "Mitglieder des/der ..." and "Members of ...": 249 credits (2 %). They match only entries
  that carry the same "members of" name.
- Leading "d'" or "l'": 32 credits. Only 10 are parser leftovers (lowercase "d'orch...",
  about 100 in all, DNB, #355); the rest are articles ("L'Orchestre ...", Bavarian
  "D'Dachauer Bauernkapelle"). Credits starting lowercase: 149.

### Precision check

Of B's global links on recordings where an ensemble entry is also linked by authority (1,230),
1,049 point to that entry and 181 to another. Of the 181: 23 point to an entry with the same
normalised name (a duplicate), 34 are on recordings with several ensembles (choir and
orchestra), and in the rest the sampled cases are mostly the GND entry against the Discogs
entry of the same ensemble ("Teatro alla Scala. Orchestra" against "Orchestra e Coro del
Teatro alla Scala di Milano") or a second ensemble on the record. No clear wrong link turned
up in the sampled cases; duplicates explain most of the difference.

### The 8 cases from the #261 sample (approach C)

| credited name | expected | result | reason |
|---|---|---|---|
| Fritz Weber Tanz-Orchester | 36374 | 36374 | exact |
| Berliner Trio-Vereinigung | 219512 | 219512 | exact |
| Orchester Arpád Varosz | 98694 | 98694 | exact |
| Grand Orchestre Philharmonique of Paris | 3721 | 69928 "Grand Orchestre Philharmonique" | 69928 carries this exact credited name 14 times; the recording has 3721 and 198777 from SBN |
| Orchester Michailow | 70194 (person "Michailow") | 124746 "Michailow-Orchester" | normalised key; an ensemble entry, not the leader |
| Kapelle Eugen Jahn | 98644 | unlinked | duplicate entries 98644 and 31560 |
| Harry Jackson's Tanz-Orchester | 75176 | unlinked | duplicate entries 75176 and 12063 |
| d'orchestre Géza Komor | 11535 (person, conductor) | unlinked | two entries, 39111 and 221344; 11535 would need the leader form |

Three link as expected, two link to another entry of the same ensemble, three stay unlinked
because the catalogue has the ensemble twice.

## Runtime

Measured in Python on the sample: deciding 13,031 credits takes 0.4 s (about 5 s for all
134,000); building the three key indexes over 21,064 entries and their credited names takes
about 11 s in the unoptimised script. The database side adds no query: `_load_index` already
reads every authority-linked credited name and today drops the ensemble entries after reading
them. `_nl_credit` grows by about 134,000 rows (it holds only non-ensemble credits today), and most ensemble credits sit on recordings whose context is fetched anyway.
Estimate: one to two minutes more for "B2 name links" (B2 takes 7.7 min in all), plus the
earlier `set_kinds` run. It is measured in the pipeline: the "B2 name links" and "B2 kinds"
lines of a staging sample build before and after the change. A local measure would write to
the `catalogue` database and needs the owner's OK; it is not proposed.

## Approaches

### 1. Exact key (A)

An ensemble path in `link_by_name`: credits of category `ensemble`, an index of ensemble
entries by k0 over names and credited names, one entry or nothing.

- Simplest, easy to explain, lowest risk.
- About 55,000 links; "Orchester Michailow" and the "of"/"de" forms stay unlinked.

### 2. Normalised key with the recording context (C) — recommended

As 1, but k0, then k1, then k2, each only if the earlier key found no entry; several entries
are settled by the one that is linked by authority on the same recording, else the credit
stays unlinked. New `link_method` values are not needed: `unique_name` and
`recording_context` keep their meaning.

- About 67,000 links (half of the unlinked ensemble credits); 2,781 of 13,031 stay ambiguous.
- The key rules are small and testable (unit tests per name form); word order is ignored,
  which is safe for ensemble names because the ensemble word must still match.
- Three of the eight cases stay unlinked until duplicates are merged.

### 3. Approach 2 plus the leader form

Credits like "Orchester X" with no ensemble entry are linked to the person X.

- About 2 % more; some links are wrong, and an ensemble credit on a person's page mixes
  the person's own credits with the band's. Not recommended now.

### Recommendation

Approach 2 (decided). Ensemble duplicates are the next lever (about 28,000 credits stay ambiguous):
#354, so that this issue ships the safe part first.

## Design (approach 2)

### Rule

For a credit of category `ensemble` without authority hints (`catalogue/ensemble_names.py`
holds the keys, `catalogue/name_linking.py` the decision):

1. **Members form.** A name that starts with "Mitglieder des/der", "Mitgl. des/der",
   "Members of (the)", "Membri del/della/dell'" is a members credit: the prefix is dropped
   and the rest is decided by steps 2-4. A link found this way gets the method
   `ensemble_members` (owner, 2026-12-25), whichever step found it.
2. **Keys** k0, then k1, then k2 (section "Name keys"); the first key that finds an entry
   decides. A leading "d'" or "l'" is dropped on both sides, so "d'orchestre Géza Komor"
   is keyed as "orchestre Géza Komor" before #355 is fixed. A name whose k1 has only
   ensemble and generic words is never linked.
3. **One entry**: link with `unique_name`.
4. **Several entries**: if exactly one of them is linked by authority on a mention of the
   credit's own recording (status confirmed or candidate, the `_present` rule), link it with
   `recording_context`; else leave the credit unlinked.

The index holds the rows of kind `ensemble`, by their name and by every credited name of an
authority link that occurs on two or more credits (the threshold of the person index). The
person index and `linkable` stay as they are: person credits still never link to an ensemble,
and ensemble credits never to a person.

Links are re-evaluated on every run like the person name links: `NAME_METHODS` gets
`ensemble_members`, so a link whose name has become ambiguous is cleared, and only changed
rows are written.

### Build order

`link_by_name` runs before `set_kinds` in stage B2, and `person.kind` defaults to `person`. In
a fresh build no row is an ensemble yet when the name links run. Stage B2 therefore runs
`set_kinds` before the name links as well as after them (the second run sees the new ensemble
credits, as now). The kind rule uses role shares, but these links only go to rows that are
already ensembles, so the second run cannot turn a person into an ensemble through them.

### Merge evidence

Recording merges (`catalogue/recording_evidence.py`, methods `authority` and `unique_name`,
performer roles including `ensemble`) and disc candidates (`catalogue/disc_candidates.py`,
every link but `work_composer`) take person links as evidence. Ensemble name links would add
evidence there and shift merges. The plan keeps them out (role category `ensemble` with a
method other than `authority` is no evidence), so the staging diff shows the linking change
alone; see "Open decision".

## Measures ("Done when")

1. The eight cases: linked, or the reason stated (table above, re-checked after the run).
2. No ambiguous link, automatically: a check that counts ensemble credits linked by name
   whose key fits more than one ensemble entry, and not settled by the recording, must give 0.
   It runs as a DB test of `link_by_name` (an ambiguous name stays unlinked and an existing
   link is cleared when a second entry appears) and in the read-only report
   (`python -m catalogue.ensemble_names report`).
3. On staging: the number of ensemble credits gaining a link, by source and method, and the
   new person-missed rate of the #261 sample, posted on #266.

## Decided

Owner, 2026-12-25:

1. Names that fit two entries stay unlinked; merging ensemble duplicates is its own issue,
   #354.
2. Approach 2, variant C: normalised forms, ties settled by the recording, with the existing
   methods `unique_name` and `recording_context`.
3. A link to another entry of the same ensemble counts as correct ("Grand Orchestre
   Philharmonique of Paris" to 69928, "Orchester Michailow" to 124746).
4. "Orchester X" never links to the person X (approach 3 rejected).
5. "Mitglieder des X" links to the ensemble X, with its own method value `ensemble_members`.
   That needs a schema-only migration of the method check (as 031/032), no backfill.

The parser leftover "d'" is its own issue, #355.

## Open decision

- **Merge evidence**: should ensemble name links count as evidence for recording merges and
  disc candidates, as person name links do? The plan says no for now: house-orchestra names
  ("Odeon-Orchester", "Beka-Orchester") sit on thousands of records and are weak evidence,
  and keeping them out leaves merges unchanged. If the owner says yes, task 5 of the plan
  is dropped and the staging diff must show the merge changes too.
