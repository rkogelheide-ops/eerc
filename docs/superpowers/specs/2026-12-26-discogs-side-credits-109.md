# Discogs credits on the side they belong to (#109): counts and design

Status: approved by the owner on 2026-12-26. Plan: `docs/superpowers/plans/2026-12-26-discogs-side-credits-109.md`. Classification: normal (it changes a data rule and shifts build results).

## Why

`derive` in `catalogue/importers/discogs.py` puts every artist and extra artist of a release on every side. When side A is sung by one person and side B by another, both are listed on both recordings. In the #261 sample, 40 of the 42 foreign person credits come from this. A user who asks "who sang this recording" gets wrong names.

## Goals

- A person whom Discogs places on one side appears only on that side.
- No side loses its last performer, and no correct credit from the #261 sample is lost.

## Non-goals

- Release credits for which Discogs gives no side stay on every side, as today. Marking them as "release-level" is #78.
- Credits of tracks without a position (#275), BnF (#278), foreign works.
- Composers listed as release artists (see "Not solved here").

## Anti-goal

- Guessing a side. Without evidence in the record, the credit stays where it is.

## What the counts showed

Measured offline on 2026-12-26 with the real `derive`, on every third release (160,340 of 481,014) and on all Discogs releases of the sample. Numbers for the whole file are the sample times three.

1. **Rule 2 of the issue is too broad as written.** It takes a person off a side as soon as any other track names them, in any role. A band leader who also wrote side A would vanish from side B. It would remove 7 correct credits in the #261 sample (Liberace, Ma Rainey, Tony Parenti) and take the last performer from 5,627 sides. Rejected.
2. **Discogs often states the side, and our extract drops it.** In the dump, a release-level extra artist can have a `<tracks>` value such as `A` or `A2 to B2`. `discogs_extract.py` does not keep it. It is filled for 67,364 credits, on about 26,000 releases (5 %). This answers most of the issue's open point 4 without guessing.
3. **Cyrillic side letters are not recognised in track positions.** `side_of` maps look-alike letters, `side_token` does not. On about 2,900 releases the positions "А"/"В" name no side, so their track credits are lost and rule 1 cannot work.

## Rules

For each side, in this order:

1. **Track artists replace release artists.** If the side's tracks have their own `artists`, a release artist who is named on some track, or is "Various", is not added to the side. A release artist named on no track stays (Ravenscroft Quartet, release 15670954): there is no evidence for a side. A track without a position does not count as naming anyone (added in review).
2. **The `<tracks>` value decides for extra artists.** A release-level extra artist with a readable value is added only to the sides it names. An unreadable value is ignored and the credit stays on every side.
3. **Singers named per side.** If the side has no track artists, a release artist is not added when another side's tracks credit them with vocals, this side's tracks do not name them, and this side's tracks credit a different release artist with vocals. Example: release 5564455, Roxana Matei on A, Rodion Hodovanschi on B.

Everything else stays on every side. Persons are compared by Discogs ID; entries without an ID by name.

Before the rules, `side_token` maps look-alike letters the way `side_of` does.

## Effect

| | Whole file, about |
|---|---|
| Rule 1: persons taken off a side they do not belong to | 96,200 credits on 49,800 releases |
| Rule 1: duplicates removed (the person stays through the track credit) | 130,000 credits |
| Rule 2: persons taken off a side | 68,800 credits on 23,500 releases, mostly instrumentalists (28,700) and singers (21,700) |
| Rule 3: persons taken off a side | 2,200 credits on 1,000 releases |
| Look-alike letters: releases that gain track credits | 2,000 |
| Look-alike letters: additional mentions (sides now split) | 1,400 |
| Sides that lose their last performer | 0 found |
| Credits that leave the release completely, because side B with the same number as side A gets no mention (own issue) | 80 |

On the #261 sample (120 recordings):

| | Foreign Discogs credits | Recordings with foreign data |
|---|---|---|
| Today | 40 | 20 (16.7 %) |
| Rule 1 (with the letter fix) | 24 | 12 (10.0 %) |
| Rules 1 and 2 | 22 | 11 (9.2 %) |
| Rules 1, 2 and 3 | 20 | 10 (8.3 %) |

Four credits with the verdict "right" are removed, none of them a real loss:

- "Various" (6226901) is not a person.
- Eddie Lang (12549868) is listed twice, once per side; he keeps the entry for his side.
- Lakis Karnezis (6790913) and Lutz Dietmar's orchestra (13696191): Discogs places both on side A only. The reviewers could not see that field.

## Not solved here

**The issue's target of below 5 % is not reached by this change.** Of the 10 recordings left, 5 have a foreign Discogs credit for which the record gives no usable side (e.g. 11 soloists of "Die Walküre", act 3, release 30024958, one track without a position). The other 5 have only foreign works or BnF credits. I propose to change "Done when" to: Discogs credits as in the table above, and to track the 5 % on #261.

**The Puccini example mostly stays.** On releases 5192174 and 10355886 Puccini is a release artist, and only the other side names him, as composer. The same pattern fits Liberace, who plays both sides and wrote one. The record alone cannot tell them apart. A trial rule using each ID's roles in the whole file found about 1,000 candidates but was wrong for singers such as Mouloudji. This belongs with the role separation (#102) or in its own issue.

## Approaches considered

- **A. Parser rules only** (rules 1 and 3, letter fix). No new extract. Leaves the 68,800 credits of rule 2 wrong although Discogs has the answer.
- **B. Parser rules plus the `<tracks>` field (recommended).** Needs one new run of the extractor on the dump we already have.
- **C. A guess for extra artists**: a singer or ensemble named as artist on another track is taken off this side. Checked against `<tracks>`, it was wrong in 57 of 984 cases (6 %), and next to rule 2 it changed nothing in the sample. Rejected.
- **D. Store the scope of each credit (#78).** Schema change; the credits would still be on the wrong side. Not needed.

## Changes

- `catalogue/harvest/discogs_extract.py`: keep `tracks` for release-level extra artists.
- `catalogue/importers/discogs.py`: the letter fix (own commit) and the three rules. Without the `tracks` key, rule 2 does nothing, so the code also works with the old extract.
- No migration, no new dependency.

## Rollout

1. Code with unit tests, review, merge.
2. New extract from `discogs_20261101_releases.xml.gz`. A trial reader took about 7 minutes; the extractor itself is timed on part of the dump first. Written as a new file and compared with the old one: same release IDs, no difference except `tracks`. Only then does it replace the old file.
3. Next full local build, at a time the owner chooses.
4. Upload as a new harvest date and staging build, each after the owner's OK.

#157 (cylinders) also needs a new extract. If it is decided before step 2, one run serves both.

## Checks

- Unit tests with real records: 5564455 (singers per side), 13618738 (Cyrillic positions), 6226901 (album with several records), 12549868 (one person listed twice, once per side), 13367455 (Liberace stays on both sides), 372679 (band on the release only), 15670954 (release artist named on no track), an unreadable `tracks` value.
- Before the build: the counts above again, with the real code; `derive` timed on 10,000 releases before and after.
- After the build: the #261 score before and after ("person missed" must not rise); credits per role; recording merges (B4), name links and performers carried between entries (B8), which use these credits as evidence and could not be measured offline.
- Mentions whose side split changes through the letter fix: check that their recordings keep their stable IDs (#199).

## Left to the builder

- Reading `tracks`: positions, lists, ranges (`A2 to B2`), whole sides (`B` when the tracks are B1 to B3), and spellings such as `Side A`, `A-side`, `A+B`, `A / B`. In the trial about 8 to 11 % of the values were unreadable, partly because the release has no track positions at all.

Scripts: `D:\catalogue-data\agent-scratch-2026-12-26-rule-lab\issue-109\`. There, `final.py` numbers the rules differently: its rule 3 is approach C, its rule 4 is rule 3 here.
