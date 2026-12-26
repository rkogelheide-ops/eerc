# One work per recording (#365): counts and design

Status: approved by the owner on 2026-12-26, including the three recommendations at the end. Classification: normal (it changes which work an entry links to and shifts build results).

## Why

A recording is one piece, but the build picks a work for every entry separately. A missing composer or one different letter creates a second work for the same recording. Of 86,882 comparable recordings, 21,727 (25.0 %) have entries with alike titles on different works.

## Goals

- Entries of one recording that name the same piece point to the same work.
- Wrong links stay rare: at most 3 wrong moves in 100.

## Non-goals

- Uniting works beyond the recording (see "Second effect").
- Deciding between two authority works that both match, unless one is part of the other.
- Titles that differ within a recording, such as translations. About 12,400 recordings stay as they are.

## Anti-goal

- Uniting different pieces. Drigo's and Toselli's "Serenata" stay two works.

## The rule

**Which entries take part.** Confirmed entries with exactly one work link. Left out are links with `side_uncertain`, titles with " / ", and fantasies or potpourris on a work (`contained_in`).

**When two entries name the same piece.** One of these holds, and their opus, key, genre and number do not contradict each other (`signals.contradicts`):

- `title`: the titles are alike (trigram similarity of at least 0.6 after `normalize`).
- `segment`: the parts of the titles that were matched to a work are alike, and are not a generic title. This unites "Gitarren-Ständchen : Walzerlied, op. 120" with "Guitarren-Ständchen".
- `numbers`: the composer and genre are the same, and so is the opus or catalogue number, or the key (then the number must match too, if either title has one). This unites "Concerto no. 1 in E flat major" with "Klavierkonzert Nr. 1 in Es-Dur".

**When composers fit.** The comparison uses all authoring credits of an entry, not only the one in the work key. They fit if one side has no composer, or if both share a name, allowing for one different letter ("Berking", "Berkin"). Placeholders such as "überliefert", "traditional" or "Volkslied" count as no composer.

**Which work wins.** In this order:

1. an authority work found by more than its title or its parent work, before all others
2. a work with a composer before one without
3. the work whose composer is credited on more entries of the recording
4. the work with more entries on the recording, then with more entries in the whole catalogue
5. the higher confidence, then the part before the whole, then the lower ID

**When an entry does not move:**

| Case | Example |
|---|---|
| The composers contradict each other | "Greensleeves": Melachrino and Debussy |
| The entry has no composer and the others name two different ones | "American Tune": Brown and De Sylva |
| Both works are authority works and neither is part of the other | "Ases Tod" and "Morgenstimmung" |
| The target is an authority work found by title only on all its entries | "In The House-Blues" would become "In the house" |
| The target is a local work with a generic title | "Potpourri" |
| The match is by `numbers`, but the authority work itself does not carry them | Mozart's concerto K. 482, wrongly linked to "Litaneien" |

**One exception for authority works.** If an entry was linked by title only and the others credit a different composer, it moves to their work, even if that is a local one. "König Karl-Marsch" goes from Eilenberg to Unrath, whom the other entry credits.

### The cases from the issue

| Recording | Result |
|---|---|
| Gitarren-Ständchen / Guitarren-Ständchen | one work, Lincke |
| En dansant la samba | one work, Johnson |
| Carioca | one work, "The carioca" (GND), Youmans |
| Concerto no. 1 in E flat major / Klavierkonzert Nr. 1 in Es-Dur | one work, GND R 455, Liszt |
| Serenata (Drigo / Toselli) | the two works stay separate. Two SBN entries credit both composers; they move to Toselli because every other entry credits him |

## Where it runs

In a new build step, **B4b**, directly after the recording merges (B4). The issue proposed a place after B3 and left the order with B4 open. After B4 is better for two reasons:

- **Moved links cannot become evidence.** B4 uses shared works to merge recordings, and B3b and B3c use work links to find persons. All three have finished by then. B5 (discs) does not read work links. The guard rail of #237 holds without a filter in any of these steps.
- **The recordings are complete.** Entries that B4 brings together are decided together.

The cost: a credit such as "Wagner" that would only be linked through the moved work stays open.

## How it is stored

- **The new link** gets `method = 'recording'` and confidence 0.5.
- **The old link** stays as a row with status `rejected`, so the original decision can be traced. The website, the figures, the stable IDs and B8 already skip rejected links. Until now that status was meant for hand decisions; the method tells the two apart.
- **A local work left without links** (8,379) gets a row in `work_redirect` to the work that took most of its entries, like the merged GND works. The step `ids` then redirects its public ID through the shared entries. The gap in #323 concerns works without entries, so it does not apply here.
- **No migration is needed.** `method` has no check constraint.

## What the counts showed

Measured offline on 2026-12-26 on local build 21, which already includes the merges of B4.

| | Before | After |
|---|---:|---:|
| Recordings with alike titles on different works | 21,727 (25.0 %) | **1,851 (2.1 %)** |
| Test list #67, sides found | 550 of 746 (73.7 %) | **554 (74.3 %)** |

| Moves | |
|---|---:|
| Moved links | 33,216 on 24,924 recordings |
| by `title` / `segment` / `numbers` | 24,176 / 6,622 / 2,418 |
| to an authority work / to a local work | 8,182 / 25,034 |
| Local works that disappear | 8,379 |

**Fewer works disappear than the issue expected** (15,552). That figure united whole works. This step moves only the entries of the recording at hand, and 12,022 local works keep entries elsewhere.

**What remains.** Most of the 1,851 recordings have contradicting composers or two authority works. In 374, the numbers in the titles contradict each other ("op. 72" and "op. 82"), or one title names a fantasy on the work.

**Quality sample #261.** 20 of the sample's work links would move. 17 were judged wrong before; only 3 of them reach the right work ("Die Walküre"), the others move to a different local duplicate. 3 were judged right; for "Mein kleiner Bruder" the composer changes from Igelhoff to Beckmann, both credited. The step therefore makes recordings consistent, but improves the sample only a little.

**Errors spread as well.** If the authority link of one entry is wrong, the others now follow it. Schubert's song "Der Wanderer" follows an existing wrong link to the Wanderer Fantasy. I read about 130 random moves by title and credits only and found about 4 doubtful ones. That is close to the limit of 3 in 100, so the review against the raw records decides.

## Approaches

| | Advantage | Disadvantage |
|---|---|---|
| **A. Own step B4b, entries move per recording (recommended)** | Complete recordings; no influence on merges; every move has its evidence on the same recording | Duplicate works survive on other recordings |
| B. Decide per recording inside B3 | No extra step | Runs before the merges, so B4 would need a filter; B3 works through entries in batches, not recordings |
| C. Unite whole works as soon as one recording connects them | About 15,500 fewer works at once | One wrong recording unites two works everywhere; chains of up to 73 works |

## Second effect: not in this step

11,222 local works would have exactly one target for their remaining entries. The safe part of it is 6,226 works with the same, non-generic title and no contradicting composer, with 49,369 links. An example is "White Christmas" without a composer: 5 of its 75 entries move to Berlin, 70 stay. This is worth a separate issue with its own review, because the evidence there is one recording plus the title.

## Implementation outline

- `catalogue/works/recording_works.py`: the rule as a function without database access, and a function that loads the recordings, decides and writes. A dry run (`write=False`) gives the counts and the review sample before a build.
- `rebuild/stage_b_recording_works.py`, the step `B4b` in `rebuild/build.py`, and the step name in `.github/workflows/catalogue-job.yml`.
- `quality_sample/rows.py` gets a text for the method `recording`.
- `works/evaluate.py`: the rematch report must skip the moved links and compare with the original ones.
- `docs/pipeline.md` and `docs/data-model.md`.

**Runtime.** Deciding all 42,200 recordings with several works takes less than 10 s offline. With reading and writing I expect 1 to 2 minutes. This is an estimate; a dry run on 10,000 recordings gives the real basis before the full run.

**Tests.** Unit tests for each part of the rule, with the examples above. Database tests: the old link stays as `rejected`, an empty work redirects, a work with entries elsewhere stays, and a second run changes nothing. A build test checks the position after B4, and one for `ids` checks that the old public ID redirects.

## Done when

- The dry run confirms the counts, and an agent reviews 100 random moves against the raw records: at most 3 wrong, also reported separately for `title`, `segment` and `numbers`. If `segment` or `numbers` alone is too weak, it is left out.
- After a local build, at most 5 % of the comparable recordings have alike titles on different works. The remaining ones are listed by reason. This replaces "the rest is explained by contradicting composers", because there are other good reasons.
- The cases above are united, and Drigo's and Toselli's "Serenata" stay two works.
- The test list #67 stays at 73.7 % or more, and "work wrong" in #261 does not rise. Before and after are posted in #365.
- B4b takes at most 3 minutes.

## Decided by the owner (2026-12-26): all three recommendations accepted

1. **Opera or aria?** One entry says "Titania-Arie aus Mignon" and has its own local work; the other is linked to the opera "Mignon" (GND). The rule moves the first to the opera, because an authority work comes first, and because #261 counts the opera as right. The price: the aria loses its own work page. About 2,700 moves go to works with parts, mostly operas and symphonies. **Recommendation: accept it.** Otherwise these entries stay separate and the share of split recordings is higher.
2. **Old links stay as `rejected`.** **Recommendation: yes.** It needs no migration, but the status then no longer means only hand decisions.
3. **The second effect becomes its own issue.** **Recommendation: yes**, after this step has been checked in a build.

Counts and scripts: `D:\catalogue-data\agent-scratch-2026-12-26-rule-lab\issue-365\` (`prep.py`, then `rule.py`; `look.py` for examples, `recall.py` for the test list).
