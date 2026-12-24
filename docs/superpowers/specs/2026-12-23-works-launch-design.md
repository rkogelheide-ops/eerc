# Works for the launch: one correct work page per piece

Issues: #180, #172, #140, #171, #259 (milestone "Production launch"; #247 is closed). Parent: #100.
Counts: local build 17, 2026-12-23, read-only scripts (statement_timeout 60 s).

## Intent

The launch persona is a musicologist who asks "which recordings exist of work X?" (#100,
#174). The answer must be complete and contain no foreign recordings. Each issue covers one
way this fails today:

| Issue | What goes wrong | Effect on the answer |
|---|---|---|
| #180 | composer_fuzzy links to another work of the same composer (opus, number, key, genre differ) | foreign recordings in, right ones missing |
| #172 | the GND holds one work twice | recordings split over two pages |
| #140, #171 | a typo, translation or extra words form a local work beside the authority work | recordings missing on the right page |
| #259 | a recording carries unrelated works | symptom; measures what the other four leave |

Yardsticks: the works recall test list (#67, 73 % on build 16, target 90 %), the
composer_fuzzy sample of 100 (#180), and the random quality sample (#261, at most 5 % wrong
per measure). On build 17 the #261 sample has work wrong 12/116 = 10.3 % and work missed
13/116 = 11.2 %, both failing
(https://github.com/rkogelheide-ops/eerc/issues/261#issuecomment-7997438931). Its work cases
map onto this design: local works beside the authority work (ranks 16, 21, 27, 37, 96, 99,
112: steps 1, 3, 4), duplicate local works for one song (6, 52, 79: step 3), one work mixing
pieces (9: step 1), the other side's work through a title joining both sides (82, 90: step 3,
whole-disc titles). Rank 55 (folk-song potpourri on Schumann op. 77) is checked against step 1.

## Goals

1. Exclude composer_fuzzy candidates whose opus, catalogue number, number, key or genre
   contradict the side (#180).
2. Merge duplicate GND works into one, with a redirect (#172).
3. Let the entries of one recording lend each other the composer and catalogue numbers, and
   use the recording's majority work for look-alike titles (#140 steps 2-3, extended).
4. Link side titles that start with an authority title of the same composer, and strip
   bracketed or slashed translations, also unbalanced (#171, #140 step 1).
5. Recount #259 and classify a sample of 100 by cause after the build.

## Non-goals

- No spelling-variant rule in `_find_part` (decided 2026-12-21 on #140).
- No variant table learned from matrix links (#238, after the launch).
- No change to title_only rules (#182) and no matrix key changes (#130).
- No public quality figures (owner, 2026-12-22).

## Anti-goals

- A wrong link is worse than a missing one: every new rule fails closed (no link, or the
  existing link stays) when the evidence is ambiguous.
- Borrowing must not spread errors across recordings that are really mixed (#259: 3,847
  confirmed recordings, 481 with different composers).

## Constraints

- The full build is the rebuild (`rebuild/`, stage B3 `rebuild/stage_b_works.py`): it starts
  on an empty schema, runs after B1 (recordings, so `mention.recording_id` is set) and before
  B4 (recording merges). Work redirects written in B3 become public redirects through the
  stable-ID step (`rebuild/ids.py`, #199).
- The incremental `python -m catalogue.works build` (`catalogue/works/build.py`) must give the
  same links as B3 for the same input; both call the same matching code.
- Ties are decided by fixed orders (#208): the same input gives the same IDs and links.
- No migration needed: `mention_work.method` has no check constraint. If one turns out to be
  needed, it is schema only.
- Docker has about 3.8 GB; B3 already holds about 0.5 GB of anchor works in memory.
- No full run, local or staging, without the owner's OK; runtime estimate from a 10,000-side
  sample first.

## Counts (build 17)

- **#180:** 55,135 public composer_fuzzy links; 5,989 (11 %) contradict the side in at least
  one signal (key 2,539, catalogue number 2,286, "Nr." 1,538, numbered member of a set while
  the side names no number 1,500, genre 930). Coarse regexes: an estimate, not a result.
- **#172:** anchor pairs with the same composer key and the same normalised preferred title:

  | Parents | Pairs | not generic, no catalogue-number conflict | sides on both |
  |---|---:|---:|---:|
  | same parent | 166 | 147 | 463 |
  | neither has one | 3,028 | 2,838 | 1,807 |
  | only one has one | 1,659 | 732 | 1,856 |
  | different parents | 8,693 | never merged | |

  2,597 works sit in more than one pair (groups). Work IDs differ from those in the issues:
  Vesti la giubba is now 179486 / 346405.
- **#171:** the prefix rule would link 3,881 local works (8,998 sides); skipped: 3,944
  whose target has parts, 701 generic heads, 2,194 ambiguous. 10,311 local works contain
  "X: Y" (colon without a leading space).
- **#140:** 591 local works equal one authority title of the same composer once a bracket or
  slash tail is cut. On confirmed recordings, 3,642 sides sit on a local work with a title
  similar (trigram >= 0.5) to the main work of their recording (main work: at least 2
  entries).
- **Borrowing (confirmed recordings only):** 50,953 public confirmed entries have no composer
  key; 25,985 have fitting siblings that name exactly one composer (1,815 have fitting
  siblings that disagree). Re-matched in memory with the borrowed composer: 3,015 local ->
  authority work, 3,140 title_only -> same work as composer_exact, 717 composer_person ->
  same work as composer_exact, 387 none -> linked, 228 title_only -> another work, 1,032
  title_only -> nothing (link stays), 14,090 local stay local. 4,841 entries without own
  opus/number have a fitting sibling with one (433 of them composer_fuzzy).
- **#259:** with all recording links (as in the issue), 7,850 of 135,263 recordings with a
  strong link carry strongly linked works with different `part_of` roots. On confirmed
  entries only: 3,847 of 64,099 (6.0 %): 1,198 are #172 pairs, 1,386 same composer with a
  shared variant title, 782 same composer with different titles, 481 different composers.

## Approaches

Considered:

- **A. One issue at a time, each with its own full build.** Simple to review, but five full
  builds (about 3 h each) and five review rounds; the owner's review time is the bottleneck.
- **B. Shared signal module, one rule version `works-6`, one full build (chosen).** One PR
  per issue in the order below, each verified with `--sample 10000 --dry-run` and unit tests;
  one combined review set; one full build after the owner's OK.
- **C. One big PR.** Fewest steps, but hard to review and to bisect when the recall moves.

B was picked by the owner on 2026-12-23: the issues share the signal extraction and the
recording context, and one build saves both build time and review time.

## Design

### Order

1. #180: signals and contradiction filter.
2. #172: merge duplicate anchor works.
3. Recording evidence: borrowed composer and catalogue numbers, majority work (#140 steps
   2-3, extended by the borrowing; tracked on #140). (not shipped, see Outcome)
4. Title rules: "X: Y", bracket/slash tails, `composer_prefix` (#171, #140 step 1). (not shipped, see Outcome)
5. #259: recount and classify after the build. (not shipped, see Outcome)

Steps 3 and 4 rely on steps 1 and 2: the borrowed links and the majority work are only as
good as the links they start from.

### 1. Signals (#180)

New module `catalogue/works/signals.py` (pure). `Signals` of a text: catalogue numbers
(system + number, e.g. `("op", "64")`, `("bwv", "534")`, `("d", "845")`, `("b", "187")`;
opus sub-numbers as a number), numbers that name a member ("Nr. 7", "No. 2", "Concerto No.
20"), key (pitch class + mode, German and English spellings: "Es-Dur" = "E flat major"),
genre (a fixed map: symphony, sonata, concerto, quartet, quintet, trio, suite, mass, ...).

- Side signals: the side title (all segments of the side, with `TitleSegment.catalogue_no`,
  which the parser extracts today but matching ignores).
- Work signals: `work.catalogue_no`, `work.work_type`, all titles of the work, and the
  signals of its `part_of` ancestors (a movement "Andante con moto" inherits op. 67 and
  "symphony" from its parent). Computed once per work when the index is built.
- `contradicts(side, work)`: true when both name a catalogue number of the same system and
  the numbers differ; or both name a key and they differ; or both name a genre and the sets
  are disjoint; or both name a member number and they differ; or the work is a numbered
  member of a set (its parent has several parts with numbers) and the side names no number
  (Humoresque).
- Use in matching: a composer_fuzzy candidate that contradicts is dropped before the top
  score is taken, so the next best candidate above `FUZZY_THRESHOLD` can win. When none is
  left, the existing paths run (parent_only for a named parent, then no link, so the side
  forms or joins a local work). My call: when every dropped candidate was a numbered member
  of one and the same set (Humoresken op. 101) and the side names no number, the side links
  to the set as parent_only, which is right and weak, instead of forming a local work. Owner decision 2026-12-23: contradicting links are removed,
  not marked weak.
- composer_exact is not filtered: a single equal title stays. When an equal title names
  several works (MAX_WORKS), the signals pick the non-contradicting ones ("Pastorale": piano
  sonata op. 28 vs. symphony no. 6). If all contradict, the hits stay as today.
- The four cases of #180 become regression tests.

### 2. Merge duplicate anchor works (#172)

A pure function plans the merges from the anchor works; a small writer applies them.

- Pair rule: same composer key; a shared normalised preferred title that is not generic
  (`GENERIC_TITLES`, tempo words only, a bare number); no catalogue-number conflict (signals
  of step 1, from catalogue_no and titles); and the same parent or neither has a parent.
  Different parents never merge. "Only one has a parent" does not merge in v1 (owner
  2026-12-23): 25 such pairs went into the review set; merging them is not part of this
  change.
- Groups: pairs form groups (union-find). A group merges only when every pair inside it meets
  the rule; otherwise only its pairs that do, keeping each work in at most one group.
- Keeper (my call): the work with the most titles, then the first in GND id order. Links do
  not exist yet when the rebuild merges, so the rule uses only the anchor data and is the same
  in both paths (#208).
- Where it runs: in B3 right after `anchors.load` and before `load_index`; it writes
  `work_redirect (old_id, new_id)` only. `load_index` already resolves titles, relations and
  composers of redirected works to the keeper. The stable-ID step turns the redirects into
  public redirects. In the incremental path: a command `python -m catalogue.works
  merge-duplicates` after `load`, using `merge_works` (moves links and decisions), writing
  only new redirects.
- "Vorspiel" and similar section names are not added to `GENERIC_TITLES` in this change.

### 3. Recording evidence (#140 steps 2-3, extended) (not shipped, see Outcome)

Matching becomes recording-aware. A recording here is its **confirmed** public entries
(`mention.link_status = 'confirmed'`), as in B8 (#129, `catalogue/recording_facts.py`):
candidate matrix links (599,845 of 1,083,757 entries with a recording on build 17) neither
give nor receive. Sides without a confirmed recording are their own group. B3 (and the
incremental build) read the public sides in batches ordered by recording, never splitting a
recording across batches. Per recording:

1. **Pass 1:** every side is matched with its own credits, as today.
2. **Fitting siblings:** two sides fit when one of their normalised segment titles (with
   bracket/slash tails cut, see step 4) is equal or has trigram similarity >= 0.5.
3. **Borrowed composer:** a side without composer keys whose fitting siblings name exactly one
   primary composer key is matched again with that key (plus the siblings' other keys of the
   same person). If this finds a work, the result replaces pass 1 with method
   `recording_composer`, confidence min(found, 0.8), also when it lands on the same work (so
   the page can tell the composer was borrowed). If it finds nothing, pass 1 stands.
4. **Borrowed numbers:** a side without own catalogue number or member number takes those of
   fitting siblings when all of them agree; only catalogue numbers (op., KV, BWV, D, ...) and
   numbers right after a genre word count, not series numbers ("rhythm-style series, no.
   45"). My call: they are computed from the fitting siblings before pass 1 and added to the
   side's own signals, so there is no extra pass. They can only narrow: drop a composer_fuzzy
   candidate that contradicts, or pick among several composer_exact hits (step 1). They never
   create a link on their own and never change the method; when they drop every candidate,
   the fallbacks of step 1 apply.
5. **Majority work:** a side still on no authority work, on a recording where at least two
   other sides link strongly (composer_exact, parent_part, composer_person, composer_variant,
   recording_composer) to one work W, links to W when its title is similar to a title of W
   (trigram >= 0.5 after cutting tails). Method `recording_majority`, confidence 0.6.
6. **Whole-disc titles (#140 step 3):** a side_uncertain side that links to several works,
   of which exactly one is the recording's majority work, keeps only that one. Count first
   in the plan; build only if it is worth it.
7. **Guard:** steps 3, 5 and 6 are skipped on a recording whose pass-1 strong links have
   different `part_of` roots (the #259 set), and when fitting siblings disagree.

**No circle with #299.** #299 (persons, needs the owner's OK) proposes the opposite
direction: a surname-only credit links to the composer of the work linked to the same
mention, or to a person linked by authority on the same recording. Neither rule may feed the
other with its own guesses:

- Borrowing here uses only the donor sides' own credits: `name_as_credited` and persons linked
  by the person build (B2) without the #299 rule.
- #299 uses only work links found from the side's own credits (composer_exact, parent_part,
  composer_variant, composer_person; composer_fuzzy after step 1), never recording_composer,
  recording_majority, composer_prefix or title_only.
- In the rebuild B2 runs before B3, so #299 needs the work links of B3 and runs after it.
  `mention_person` has no marker for #299 links today; #299 is not built and needs the
  owner's OK. This plan adds no marker: #299's plan must make its links distinguishable (and
  excluded from the composer keys of the incremental build) before it lands. A comment on
  #299 records this.

**B8 carry-over (my call).** B8 gives the work links of confirmed siblings to entries with no
work link at all, as derived rows read only by the website and the gate. It stays. The
majority rule (step 5) covers sides that sit on a local work, which B8 never receives. B8
does not take `recording_majority` links as givers (they are already derived from the
siblings); `recording_composer` links may give. B8's derived counts are rerun with the build.

**Samples (my call).** Recording-aware rules cannot be tested on random sides, whose siblings
are almost never in the sample. The build gets a `--sample-recordings N` option that draws
whole confirmed recordings (about 10,000 sides) for counts, runtime and the review set. In a
scoped incremental run, siblings outside the scope are read as evidence and their own links
are not rewritten.

B4 merges recordings after B3; the evidence uses the recordings of B1 and is not recomputed
for merged recordings (my call; B4 merges few recordings, see its counts on #100).

Pass 1 results are final for every side the later passes do not touch, so a recording of
one side behaves as today. The digest of the incremental build includes the sibling inputs
(their titles and credits), so a change on one side re-matches its recording.

`WEAK_METHODS` in `catalogue/web/queries/works.py` gains `recording_majority` (title
similarity only); `recording_composer` is shown like composer_exact.

### 4. Title rules (#171, #140 step 1) (not shipped, see Outcome)

- `parse_title`: "X: Y" (letter, colon, space) splits like "X : Y" when X is not a form
  word. Times and ratios ("3:15") stay.
- Bracket and slash tails, also unbalanced ("O soave fanciulla /Oh, lovely maiden)"), are
  cut from the title and kept as a translation, as `_TRAILING_BRACKET` does for balanced
  brackets.
- New method `composer_prefix`, after composer_fuzzy found nothing: an anchor work of the
  same composer key whose title (>= 4 characters, not generic, not tempo words only) is the
  start of the side title, followed by a separator (`:` `,` `-` `(` `.`) or a form word
  ("waltz", "Walzer", "Valse", ...). Longest title wins; exactly one work, else no link. A
  work with parts goes through `_find_part` on the rest of the title, and links nowhere if no
  part fits (never to the opera itself). Signals of step 1 apply. Confidence 0.65; shown as
  certain.
- Unit tests as in #171's "Done when": "Mattinata: Aubade" (Leoncavallo) -> Mattinata; "Aida:
  Gran Marcia Trionfale" does not link to Aida itself; "Nußknacker-Suite: Marsch" does not
  link to "Suite".

### 5. #259 after the build (not shipped, see Outcome)

Recount (all recording links as in the issue, and confirmed entries only) and classify a random sample of 100 by cause (mixed recording, wrong work
link, GND duplicate / same melody); per cause the share, the count and the issue that carries
it, as a comment on #259.

## Verification and rollout

- `BUILD_VERSION = "works-6"`, set by the first PR. No full run happens between the PRs; if one
  does, the next PR bumps the version again.
- Per PR: unit tests for each rule, `python -m catalogue.works build --sample 10000 --dry-run`
  for counts and runtime, tests under the own project name (`docker compose -p eerc-works run
  --rm test`).
- Baseline before the first PR: recall test list (#67) and a fresh composer_fuzzy sample of
  100 on build 17.
- One combined review set for the owner before the full build, about 25 real rows per rule:
  fuzzy exclusions, merged pairs (core), "only one parent" pairs, recording_composer,
  recording_majority, composer_prefix (the last three not shipped, see Outcome). Rows show the side title, credits, the old and the new
  work.
- The #261 work cases above become test cases (unit tests from their titles and credits, or
  dry-run checks on their mentions) before the full build.
- Full build: local after the owner's OK, with runtime estimate; then staging. Counts before
  and after go to each issue; recall and the fuzzy sample are rerun, and the #261 sample is
  rescored (`python -m catalogue.quality_sample score
  D:/catalogue-data/reference/sample/sample-build17.json
  D:/catalogue-data/reference/sample/verdicts-agents-final-build17.json`).

## Owner decisions (2026-12-23)

- Approach B: shared signals, one rule version, one full build.
- #172: "only one has a parent" does not merge in v1.
- #180: contradicting composer_fuzzy links are removed, not marked weak. Whether composer_fuzzy
  is shown as weak in general is decided after the new sample of 100 (if it is still above 5 %
  wrong).
- Composer and catalogue numbers may be borrowed from fitting siblings of the same recording,
  under the guard above.
- Review set thresholds: every rule has its own switch. Per rule of about 25 rows: 0 wrong ->
  in the build; 1 wrong -> look at it together, fix the rule or accept; 2 or more wrong -> the
  rule stays out of this build and is refined later. The rates themselves are measured after
  the build (#261 rescore, composer_fuzzy sample of 100).
- The works-6 build does not wait for #299.

## Left to the builder

- Exact regexes and the genre map of `signals.py`, within the rules above.
- How the recording-ordered batches are paged, as long as a recording is never split and the
  result does not depend on batch size. (not shipped, see Outcome)
- Confidence values within the order composer_exact > recording_composer > composer_prefix >
  recording_majority > title_only. (not shipped, see Outcome)

## Outcome

On 2026-12-24 the owner shipped only #180 (signals) and #172 (duplicates). The recording rules (#140, #259) and the title rules (#171) were built and measured but left out: they raised the #67 recall only from 73.6 % to 74.9 %, and the title-prefix rule produced wrong links. That code stays on the local branch `feature/works-launch`.
