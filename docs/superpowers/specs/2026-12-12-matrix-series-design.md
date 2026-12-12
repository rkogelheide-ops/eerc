# Matrix series: one recording across labels (issue #104, part a)

Status: approach (3, rules + evidence) chosen by the owner 2026-12-12; v1 without hand
review (owner, 2026-12-12); design awaiting the owner's approval. Builds on part (b), `docs/superpowers/specs/2026-12-12-matrix-keys-design.md`
(merged in PR #127).

## Why

One recording should be one `recording` row, whoever pressed it. Victor A 8346 is one
recording on Victor, HMV, Gramola and Opera Disc; Lindström xxB 6993 is one recording on
Odeon and on Decca 29012; Zonophone 416 and G&T 416 are two recordings. The research
questions in #100 (takes, popularity, canon) count recordings, so both too many rows and
wrongly merged rows give wrong answers.

The owner's view of the project (2026-12-12): normalisation derives rules, and then
relations between the records raise the quality of the data, step by step. A matrix
number alone is not proof that two records hold the same recording; together with the
other facts of the record (title, performers, work) it is. The same facts also show where
one key holds different recordings.

## Findings (local DB after part b, 2026-12-12)

- Today a key is `scope|prefix|number|suffix`; the scope is a matrix family or a registry
  label (`label:<id>`). `recording.matrix_key` is unique, so one recording has one key.
- 46,332 pairs of recordings share the same key without the scope (`prefix|number|suffix`,
  prefix not empty) in two different scopes. Agreement of their mentions:

  | scope pair | pairs | similar title | shared person | shared work |
  |---|---|---|---|---|
  | decca / Brunswick (label:15) | 1,353 | 96 % | 84 % | 74 % |
  | Gloria (label:25) / lindstrom | 859 | 96 % | 59 % | 65 % |
  | gramophone / Victor (label:14) | 416 | 93 % | 88 % | 57 % |
  | gramophone / La Voix de son Maître (label:49) | 320 | 95 % | 96 % | 52 % |
  | columbia / lindstrom | 898 | 57 % | 55 % | 37 % |
  | columbia / decca | 402 | 34 % | 33 % | 25 % |
  | decca / Amiga (label:28) | 305 | 1 % | 0 % | 0 % |
  | all | 46,332 | 52 % | 40 % | 33 % |

  "Similar title": trigram similarity >= 0.15 (`catalogue.linking.TITLE_THRESHOLD`) between
  any two mentions; "shared person": the same `person_id`; "shared work": the same
  `work_id`.
- Control: the same scope pairs with the number shifted by one (n vs n+1, 3,000 pairs):
  similar title 19 %, shared person 44 %. Neighbouring matrices are often the same
  session with the same artist, so **a shared person alone is weak evidence; title and
  work carry the signal**.
- Scope pairs are mixed: columbia / lindstrom holds real shared recordings (Columbia
  Graphophone owned Lindström from 1926) next to numbers that only coincide. A rule
  "these two labels share matrices" would merge wrongly; a decision per pair does not.
- 116,073 person links have the method `recording_context`: they were derived from the
  other mentions of the same recording, so they must not count as evidence for that
  recording. Works are built without recordings (`catalogue/works/`); all `mention_work`
  rows are `candidate`, most of them `local` works keyed by composer and title.
- Test case "Die tote Stadt" (Lehmann/Tauber, Lindström xxB 6993/6995): 7 keys for 2
  matrices, among them `decca|XXB|6993|` and `decca|raw:…` for `XXB 6993-4-0`,
  `XXB6995-3-O` (comment in #104).

## Goals

1. Recordings with the same matrix in different scopes become one recording when the
   records' own facts agree strongly (evidence). Weak evidence merges nothing in v1; the
   pairs are kept in a list for a later review.
2. Rules in the key derivation for what has a known structure: sub-series that keep
   different recordings apart inside a family, matrix series recognisable by their shape
   on any label, and small reading rules.
3. Everything reversible and repeatable: a re-run gives the same result, a vanished piece
   of evidence undoes its merge.
4. Measured effect: fewer recordings per real recording in Tab. 8/9/10/13, no loss in
   found rows, no new false merges in a checked sample.

## Non-goals

- Keys without a prefix (plain numbers, 161,743 recordings share one with another scope):
  coincidences are far more frequent there. Later, with a stricter threshold, own issue #130.
- Carrying facts over from one mention to another (a performer for a record that names
  none, because the same recording names one elsewhere): own issue, after this one (#129).
- Gramophone/Columbia catalogue-number shapes read as matrix when they are not the
  record's own number (`2-52479`, `052063`): own issue #131.
- `H.1` after a Lindström matrix: needs a source first (#132).
- Hand review of weak pairs and stored owner decisions per pair (owner, 2026-12-12: v1
  goes to production without hand review; review needs its own interface, e.g. a swipe
  screen, #128). The data model leaves room for it (`origin` = `decision`).
- A full run on the local database or staging without the owner's OK and a runtime
  estimate.

## Anti-goals

- A false merge is worse than a missed one (principle of `catalogue/matrix.py`).
- Evidence that feeds itself: derived facts (person links by `recording_context`, facts
  carried over later) never count as evidence, and evidence is always computed on the
  mentions of each key, never on an already merged recording. Otherwise one wrong merge
  would carry a performer that makes the next merge look strong.
- A rule that ties two labels together wholesale.

## Approaches

1. **Rules only.** A matrix-series registry puts Victor shapes on Gramophone labels into
   one scope, `xxB` on any label into `lindstrom`, Zonophone into its own sub-scope;
   evidence only to test rules. Stable keys, simple; cannot handle mixed scope pairs
   (columbia / lindstrom) and needs a rule for every relation.
2. **Evidence only.** Keys stay; a job merges recordings across scopes on evidence and
   splits keys whose mentions disagree. Decides per pair, finds unknown relations; but a
   split has no lasting key: every import would put Zonophone 416 and G&T 416 back on one
   key and the job would split them again.
3. **Rules plus evidence (chosen by the owner, 2026-12-12).** Rules do what has a known
   structure (splits, shape series, reading rules), each measured on the evidence before
   it goes in; evidence merges the rest across scopes, pair by pair. Strong evidence
   merges automatically (owner, 2026-12-12); weak evidence waits for a later review.

## Design

### Part 1: rules in the key derivation

Each rule follows the existing evidence rule (`docs/catalogue-matrix-notes.md`): source
or empirical measurement, title test against a baseline, documented in the notes and in a
code comment. `NORMALIZER_VERSION` 6 -> 7; the existing `renormalize` moves mentions.

- **Lindström shape on other labels.** A value with Lindström's size code and series
  (`x`/`xx`/`xxx` + series letter, e.g. `XXB 6993`, `xxB 7098`) on a label that is not in
  the `lindstrom` family, or on a placeholder label ("ZZ [Label unbekannt]"), is read
  with Lindström rules in the scope `lindstrom`, marked uncertain. Only with the size code
  present (a plain `B 6993` stays in its label's scope). The builder measures it (title
  test, count per label) and lists the labels it moves.
- **Lindström take plus dubbing mark.** `XXB 6993-4-0`: take 4, dubbing `-0` (Englund);
  letter `O` for the digit in that position (`XXB6995-3-O`). Take stays out of the key.
- **Sub-series inside a family.** A conflict report lists keys whose mentions disagree
  (no similar title, no shared performer or work between groups of mentions), ranked by
  scope and by the label that separates the groups. Known cases: `gramophone||416|`
  (Zonophone vs G&T), `gramophone||12853|u`, `columbia||37175|`, `lindstrom||7359|`
  (Beka vs a Brazilian record). A split rule (a sub-scope such as
  `gramophone/zonophone`, chosen by registry label and, where the sources say so, by
  years) goes in only with a source, a measurement and the **owner's OK per rule**, like
  label families. This design delivers the report and the Zonophone rule if the sources
  support it; further sub-series follow from the report as their own issues.

### Part 2: merging across scopes on evidence

**Keys per recording.** A recording can have several keys. Builder's choice (plan
`docs/superpowers/plans/2026-12-12-matrix-series.md`), following the disc merge
(`source_record.own_disc_id`): every key keeps its own `recording` row; a table
`recording_link (from_id, into_id, origin, evidence)` with `origin` = `evidence` or
`decision` says which row is merged into which; mentions move to `into_id` and remember
their own row in `mention.own_recording_id`. Every lookup of a key follows the link:
import (`catalogue/importers/flow.py`), hand decisions, the typed matrix search.
`renormalize` undoes the links it touches and `merge-recordings` re-applies them.

**Candidate pairs.** Two keys with the same `prefix|number|suffix` in different scopes,
prefix not empty, both linkable and parsed (no `raw:` keys).

**Evidence per pair**, from the mentions of each key (not of a merged recording), using
only facts as the sources deliver them:
- title: the best `title_similarity` between a mention of each key, threshold
  `TITLE_THRESHOLD`;
- performer: a shared `person_id` with a performer role, linked by `authority` or
  `unique_name` (never `recording_context`);
- work: a shared `work_id`, not rejected.

Classes (proposal; the builder calibrates on the control and the owner's sample before
the thresholds are fixed):
- **strong** = similar title and (shared performer or shared work) -> merged
  automatically;
- **weak** = similar title alone, or shared performer and shared work without a similar
  title (translations) -> not merged in v1, written to the weak-pair list;
- otherwise no relation.

Two keys in the same family (`gramophone` and a sub-scope such as `gramophone/zonophone`)
are never a candidate pair: a split rule of part 1 is not undone by evidence (design
call).

**Groups.** Strong pairs join keys into groups (union of pairs). Each pair in a group has its own evidence; a group never grows on the strength of
a merged recording. A group with two keys of the same scope can only come from different
numbers and does not occur. A group with two keys of one family (for example
`gramophone` and `gramophone/zonophone`, each strong with the same Decca key) is held
back like an oversized group, so a split rule is not undone through a third label
(final review of the branch). A group that spans more than a set number of scopes
(builder's choice, e.g. 4) is not merged and goes to the weak-pair list (design call,
conservative per the anti-goals). When owner decisions come later, a rejected pair inside
a group will hold back the whole group, not only its own edge.

**The job** (`merge-recordings` or similar): computes all pairs and groups from the
current data, compares with the stored `recording_key` rows of origin `evidence`, and writes only the difference: merge (mentions move to the group's recording,
redirect from the old recording, key row added) and undo (key row removed, mentions move
back, redirect removed). Unlike `renormalize`'s merge, the merged-away recording row is
kept (without mentions), so an undo gives the key back its **old ID and URL** (design
call); pages and searches treat a recording with a redirect as moved, as today. The group's recording is the one with the
most mentions (ties: lowest id). Afterwards linking (`relink_recordings`) and figures run
for the touched recordings, as in `renormalize`. Batched, resumable, progress with
`catalogue.progress.Progress`; runtime on a sample before any full run (the evidence query
over all 46,332 pairs took about 6 minutes locally).

**Reports.** The weak-pair list (all weak pairs and held-back groups, with their evidence)
and, for the owner's one-time check before the first run, a random sample of 50 strong
merges; each row with real data side by side (source, label, catalogue number, matrix
value, title, performers), as CSV under `D:\catalogue-data\reference\issue-104\`. The
weak-pair list is the input for the later review interface.

### Website

Nothing new beyond what keeps working: a merged recording's page shows all its mentions
(it already does), the old recording's URL redirects, the matrix search finds the
recording by any of its keys.

## Order of rollout

Code and tests -> conflict report and part-1 measurements -> owner OK per rule ->
evidence calibration (control, sample of 50 strong merges) -> owner OK on thresholds -> local run
(`renormalize`, then the merge job) with runtime estimate first -> baseline comparison ->
PR -> staging together with part (b) (order in `docs/operations.md`).

## Measure

- Baseline script `D:\catalogue-data\reference\baseline-2026-12-11\v6\baseline.py`
  before/after (`issue-104a-before`, `issue-104a-after`): found rows and recordings per
  found row of Tab. 4/8/9/11/13.
- Caruso "E lucevan le stelle": keys and recordings before/after (today 21 keys).
- Die tote Stadt: 7 keys -> 3 recordings expected (2 matrices; `xxB 6993 H.1` stays apart until #132).
- Recordings total and per scope pair before/after; strong / weak / none per scope pair.
- False-merge check: the owner's sample of 50 strong merges.

## Left to the builder

Table and job names; how `renormalize` and `recording_key` interact; the group size
limit; batch size; the exact performer role set; tests (unit tests per rule with the
values quoted above; integration test of merge, undo and a re-run that changes nothing).

Refs #104
