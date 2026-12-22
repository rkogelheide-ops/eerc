# Person duplicates: merge by name rule (#62)

## Intent

The same human sometimes sits in several person rows: Discogs "Fred Rose" next to GND
"Rose, Fred", four "Liszt, Franz" rows next to Franz Liszt (#90). Person pages are split,
credit counts and search results are wrong. A rule in the build merges such rows into the
person whose name comes from an authority (GND or Wikidata). The owner decided (2026-12-22):
the rule merges automatically; the owner checks a random sample, not every pair.

## Goals

- Merge persons without an authority name into the one authority-named person with the same
  name, when nothing speaks against it.
- Every build gives the same merges; old person URLs redirect to the kept person (through the
  stable ID registry of #199).
- A wrong merge can be stopped for good by one line in a file in the repository.
- A report lets the owner check a random sample before the rule goes to staging.

## Non-goals

- Spelling variants ("Mozart, W. A.", "Beethoven, L. v."): only equal name keys merge.
- Two GND records for one human (Zenatello): different resolving GND IDs never merge here.
- Discogs names with a disambiguation number ("Billy Mitchell (6)").
- Persons with the same name and no authority-named person among them: nothing to anchor on.
- Matching persons without IDs to the GND by lobid lookups: #136.

## Anti-goals

- Merging namesakes. When in doubt, no merge: a duplicate page does less harm than two
  people on one page.
- Live lookups during the build (AGENTS.md, "External data is an input").

## Size, measured on the local database (2026-12-22, read-only)

Counted with the rule below (name key = `catalogue.name_linking.name_key`: case, accents,
particles, "Surname, Given" vs "Given Surname"), by `python -m catalogue.person_duplicates
report` against the local database and its authority store of 2026-12-14:

| outcome | persons |
|---|---|
| merged | 2,484 |
| blocked: GND ID not in the authority store (`unknown_gnd`) | 30 |
| blocked: the anchor carries a different ID of the same kind | 618 |
| blocked: candidates of one key carry different IDs of the same kind | 76 |
| blocked: several anchors with the key | 61 |
| blocked: life dates | 54 |

Numbered Discogs names ("Billy Mitchell (6)") are left out before counting. The four
"Liszt, Franz" rows (1224, 2320, 2637, 2765) carry GND IDs the local store has never fetched,
so they are `unknown_gnd` locally; they merge into person 101 once fetch-authorities has
asked lobid for them and lobid answers "unknown".

The same-kind block is what keeps namesakes apart: when the anchor already has Discogs ID
A, a candidate with Discogs ID B is a person Discogs itself keeps apart from A.

## Approaches

1. **Rule in the build's person step (chosen by the owner).** Runs in stage B2 after the
   display names and before the name links; merges are part of every build and become
   redirects through the ID registry.
2. Separate job after the build that merges on the live database with `merge_persons`.
   Rejected: a build starts empty, so the job would have to follow every build, and there
   would be two paths to the same persons.
3. Move only the credits to the anchor, keep the persons. Rejected: leaves empty persons
   and dead pages.

## The rule

A person **D** (drop) is merged into a person **K** (keep) when all of these hold:

1. **K is an anchor:** `name_source` is gnd or wikidata, and `name_key(K.name)` has a surname
   and at least one given name.
2. **D has no authority name:** `name_source` is null, `wikidata` is null, and `gnd` is null
   or a GND ID that gives no name: not in the DNB names and held in the authority store's
   `gnd-names` with no name (lobid answered "unknown"). Such a GND ID counts as absent and is
   dropped in the merge, not moved to K. A GND ID missing from the store (never fetched, or
   lobid failed) may still resolve: no merge, outcome `unknown_gnd`. (Changed after the final
   review: the first version treated every GND without a name as dead.)
3. **Names agree:** `name_key(D.name) == name_key(K.name)` (the whole key: surname, all
   given names, suffix); D's name is a single readable name in either order
   (`_readable(name, inverted=True)`; `linkable` would reject every "Surname, Given" name
   and with it most SBN and BnF names and the Liszt rows), is not `is_pseudo`, and does not
   end in a Discogs number `(n)`.
4. **K is the only anchor with that key.** Several anchors with one key: no merge.
5. **No same-kind ID conflict:** for each of discogs, bnf, sbn, viaf, musicbrainz, if D and
   K both carry the ID, the values are equal.
6. **The candidates of one key agree among themselves:** if two candidates for the same
   anchor carry different values of one of these IDs (counting every candidate of the key,
   also those blocked by condition 5), none of that key's remaining candidates merges
   (Discogs keeps them apart, and the anchor could hold only one of the IDs).
7. **Life dates allow it:** if K has a birth year and D has credits with a year, D's earliest
   credit year (`mention.year_from` over D's credits) is not before K's birth year + 10.
8. **No exception** in `catalogue/data/person_merge_exceptions.csv` names the pair.

Several candidates may merge into one anchor if condition 6 holds. The merge itself is today's: credits, work
references and missing IDs move to K, D is removed (`merge_persons` semantics; in B2 the
in-memory equivalent `_Persons.merge` and the set-based write).

### Exceptions file

`catalogue/data/person_merge_exceptions.csv`, columns `drop`, `keep`, `reason`, each side an
authority ID such as `discogs:3981143` or `gnd:118573527`. A line blocks the merge of the
person carrying `drop` into the person carrying `keep`. Authority IDs, not person IDs,
because a build starts empty. Empty at first (header only).

## Where it runs

- **Build:** stage B2 (`rebuild/stage_b_persons.run_persons`), new timed step "duplicates"
  after "names" and before "analyze"/"name links", so the name links already see the merged
  persons. Counts go into the B2 counts (`duplicates_merged`, `duplicates_blocked_*`).
- **Stable IDs:** the dropped person's authority IDs move to K, so step `ids` matches D's
  old public ID to K and registers a redirect, as for Wikidata merges today. Which old ID the
  kept person carries follows today's `rebuild/ids_match.assign`: both old IDs match K
  through shared authority IDs, and the one with more shared credits wins, so where D had
  more credits than K, D's old ID becomes the kept person's ID and K's old ID redirects.
  Both old URLs keep resolving; `ids_match` stays unchanged (call made in the design, see
  below). An integration test confirms that both old IDs resolve to the kept person.
- **Import path** (`python -m catalogue.persons` after an import): unchanged. The rule takes
  effect at the next build. (Builder's call, see below.)

## Report for the owner's sample

`python -m catalogue.person_duplicates report OUT_DIR`, read-only against the live schema,
using the same decision function as the build:

- `merges.csv`: every pair the rule would merge, with D and K side by side: id, name, IDs,
  life dates (K), credits, credit year range, role categories, two record titles of D.
- `blocked.csv`: pairs with matching keys that a condition blocked, and which condition.
- `sample.csv`: 50 random rows of `merges.csv` (fixed seed), at least 10 per candidate kind
  (SBN, Discogs, BnF, GND without name; all of a kind if it has fewer), for the owner's check.

## Runtime

The read-only count above (all 180k persons loaded, keys built, years of the candidates
queried) took 59 s on the laptop. The rule adds about a minute to B2; the writes are
about 36k credit updates and 2.5k person deletes, set-based. Far below the pipeline limit; no
split needed.

## Done when

- Report run on the local database; owner checked `sample.csv`: at most 2 wrong merges in 50.
- Rule in B2 with unit tests for each condition and an integration test that a merged
  person's old public ID redirects.
- Liszt: the "Liszt, Franz" rows with nameless GND IDs merge into person 101 in a build whose
  authority store has fetched their GND IDs (staging).
- Numbers (merged, blocked per condition, credits moved) in an issue comment, from the next
  local or staging build. The full build is started only with the owner's OK.

## Calls made in the design (owner to check)

- Inverted names count as readable (condition 3), so SBN and BnF names take part.
- A clash among the candidates of one key blocks the whole key (condition 6).
- The surviving public ID follows today's ID matching; no change to `ids_match`.
- Sample stratified by candidate kind, because SBN brings more than half of the merges.
- Threshold for the sample: at most 2 wrong merges in 50.

## Left to the builder

- Module layout: a pure decision function (persons, earliest years, exceptions -> pairs with
  reasons) shared by B2 and the report; where it lives (`catalogue/person_duplicates.py`
  suggested).
- How B2 applies the merges (reuse `_Persons` and `_write`, or a set-based pass of its own).
- How "GND ID that gave no name" is read in B2 (after `refresh_person_names`, a person with
  `gnd` set and `name_source` null).
- Import path left unchanged: builder's call; revisit only if imports outside builds matter
  again.
