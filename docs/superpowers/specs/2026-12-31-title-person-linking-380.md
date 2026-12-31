# Link an open DNB author credit through its title (#380): counts and design

Status: approved by the owner on 2026-12-31, including the three recommendations at the end. Plan: `docs/superpowers/plans/2026-12-31-title-person-linking-380.md`. Classification: normal (it changes a linking rule and shifts build results).

## Why

The DNB writes "Gilbert" on a side, without an ID. Four Gilberts wrote hits, so the name alone decides nothing, and 128,859 DNB author credits are open (rule lab, build 22). The other sources often credit the same title with an ID. Today no rule uses that.

## Goals

- An open DNB authoring credit links to the person whom the other sources credit for the same title under the same surname.
- Works profit: the links exist before the works step B3.
- A wrong person stays rare: at most 3 in 100 new links.

## Non-goals

- Performers and ensembles.
- Open Discogs credits (see "Decisions made in this design").
- Pair entries ("Cahn-Van Heusen"), merging duplicate persons (#370), composers for titles without any credit (#383).
- New persons.

## Anti-goal

- Guessing between relatives and co-authors with one surname. If the title does not separate Walter and Willi Kollo, the credit stays open.

## The rule

The input is a credit of a library source without authority hints, in an authoring role (`author`, `composer`, `lyricist`, `arranger`), that the name links of B2 left open.

1. **Title.** Both titles go through `parse_title` and `normalize`, which the works step already uses. The main title and its translations count, the subtitles of DNB and SLUB (" : slow fox-trot") do not. A title that covers several sides (" / ") does not count for the credit to be linked.
2. **Generic titles are out:** `GENERIC_TITLES`, and titles made only of form, tempo or numbering words ("slow fox trot", "2. Satz: Andante").
3. **Evidence.** Entries of other sources with an equal title and an authoring credit with the same surname. Only `authority` links count, so the rule never confirms itself. Discogs counts (owner, 2026-12-27). Persons of kind `person` only; an entry known by a surname alone and without a GND or Wikidata ID does not count.
4. **Share.** One person holds at least 90 % of this evidence. One credit is enough.
5. **Namesake guard.** No link if a second person with a GND or Wikidata ID and the same surname is credited for the title, unless both are entries of one person (same name, and birth years that do not differ).
6. **Given name.** A given name or initial in the credit must fit the person, by the same test as in `name_linking`. In addition, it must fit the person's main name when that has the same surname. Every given name must agree with the one in its place, so that "J. C. Bach" does not go to Johann Sebastian. Without this second test, 10 "Johann Strauss" credits went to Josef.
7. **Who can be linked.** The person has a GND or Wikidata ID. Only a credit with a full given name may link to a person without one, as in #364.

An `author` credit gets the category `composer` or `lyricist`, as in `link_by_name`.

### Examples

| Credit | Title evidence decides | Today |
|---|---|---|
| Gilbert, "Marta" | Louis Wolfe Gilbert (25 of 26) | open |
| Wagner, "A lover's lullaby" | Larry Wagner (20 of 20) | open |
| J. Strauß, "Komm in die Gondel" | Johann Strauss, the son (1 of 1) | open |
| Mozart, "Symphony in E flat major, K. 543" | Wolfgang Amadeus (17 of 17) | **Leopold**, through a wrong work (B3b) |

## Where it runs

In a new step **B2b**, between B2 and B3, with its own `link_method`: `title_person`.

- **After all of B2,** because the rule needs the merged persons and the IDs that "GND by name" adds at the end of B2.
- **Before B3,** so that works see the person. This also moves links forward that exist today but come too late: the rule decides 27,499 credits of B3b and 50,870 of B3c, with a different person in only 47 and 110 of them.
- `recording_context` and `unique_name` keep priority, because B2 has already decided them. B3b and B3c still see everything the rule leaves open.

| Later step | Reads the new links? |
|---|---|
| Works, B3 (`works/sides.py`) | **yes**, this is the purpose |
| Recording merges, B4 | no; only listed methods and performer roles count |
| Disc candidates, B5 (`disc_candidates.py`) | no, excluded: discs are compared by title, so a person found through the title is no second piece of evidence |
| `_AUTHORED` in `name_linking.py` and its copy in `works/sides.py` | `name_linking.py` gets the method, so that a removed link shows `author` again. The copy in `works/sides.py` stays as it is, because works should see the new role |

## What the counts showed

Measured offline on 2026-12-31 on the lab export of build 22, with a prototype.

### Gain

| | Links |
|---|---:|
| DNB `author` | 29,314 |
| DNB `lyricist` | 1,026 |
| DNB `composer` | 824 |
| DNB `arranger` | 258 |
| **Total** | **31,422** |

- Open DNB author credits fall from 128,859 to about 99,500.
- 21,748 of the links are bare surnames, 5,804 have an initial.
- The other three roles gain little, but they cost nothing extra and stay in.
- **#261 sample:** of 20 missed persons, 2 are found (S. Krannig; Kent in "Kent - Burton"). No right link is lost, and one new link (Burton) needs a verdict.

### Why this is less than the issue says

The issue names 50,486 credits. The prototype finds 47,118 with nearly the same rule. Most of the difference to 29,314 comes from links to persons without an ID and to surname-only entries. The issue's own figure for persons with an ID is 30,191.

### How often is it wrong?

The control takes credits whose person is known, hides the given name, and lets the title decide. The shares are weighted to match the open credits by number of evidence credits, title length, and how common the surname is. "Different person" leaves out duplicate entries of one person.

| Control | Person with ID | Person without ID |
|---|---:|---:|
| DNB credits with a full name | 0.6 % | 1.8 % |
| SLUB, BnF and SBN credits, each without its own evidence | 2.9 % | 10.8 % |

The library control is the harder and more independent one. It is also too strict, because some of its "known" persons are wrong themselves: SBN credits "My foolish heart" to Trummy Young instead of Victor Young. I expect the true rate between the two rows, so the limit of 3 in 100 is reachable but not safe.

**SBN looks worse than it is.** Only 83 % of its cases agree at first. About 4,600 of the 5,532 differences are names that fit each other, mostly duplicates such as "Berlin" without an ID next to "Berlin, Irving". This is work for #370, not an error of this rule.

### Thresholds

| Variant (all with ID, except full names) | DNB author links | Effect |
|---|---:|---|
| **1 credit (proposed)** | 29,314 | see above |
| At least 2 credits | 23,426 | loses 5,888 links; wrong persons per 100 drop by an estimated 0.5 or less |

A share of 95 % instead of 90 % changes the result by about 1.5 % and the agreement by 0.1 points or less. Excluding generic titles costs only about 30 links.

### Effect on works

B3 builds the key of a local work from the surname of the composer. For several authors without a role it takes the first in the alphabet. With the new links, the key changes on 12,236 of 90,640 sides. On 11,761 of these, other sources name a composer for the title:

| | Key equals the other sources' composer |
|---|---:|
| Today | 3,157 |
| With the rule | 6,787 |

This comparison is partly circular, because the same entries are the evidence for the rule. It shows the direction, not the size. Changed keys can also split a local work in two; only a build shows that.

### Limits

- The control credits are easier than the open ones, also after weighting.
- No random sample has been checked against the raw records yet. That is the real test (see "Done when").
- The prototype did not have the second given-name test of rule 6. The lab run will.

## Result of the lab run (2026-12-31)

The finished rule on build 22, compared with the code of `main`:

- 30,085 credits gain a person (forecast 31,422), none loses one, and 205 change to another person. Open DNB author credits: 128,859 -> 100,768.
- #261 sample: 2 of 20 missed persons are found, no right person is lost.
- An agent checked 100 random links with a surname or an initial against the raw records: 97 right, 2 wrong, 1 unclear. The sample came from the run before two corrections. The unclear link rested on the subtitle "Wienerlied" and is gone; the other 99 are the same in the final run.
- Two corrections came out of this review and the code review: subtitles and descriptions are no titles (rules 1 and 2), and every given name is compared (rule 6).

## Approaches

| | Advantage | Disadvantage |
|---|---|---|
| **A. Own step B2b before B3 (recommended)** | Works profit; also brings about 78,000 links of B3b and B3c forward; corrects some of their errors | A wrong link can now lead to a wrong work; a lab run cannot show the effect on works |
| B. Own step after B3c | No risk for works; fully measurable in the lab | Works gain nothing; wrong B3b links such as Leopold Mozart stay |
| C. Part of `link_by_name` in B2 | No new step | Runs before "GND by name", so fewer persons have an ID; mixes two kinds of evidence in one function |

## Decisions made in this design

- **An ID is required** for surnames and initials. This gives up about 8,700 DNB links, whose targets are often duplicates such as "M. Schisa". They can follow once #370 has merged such entries.
- **Discogs credits stay out.** The rule would link 4,199 of them, but the control agrees in only 93.8 % (`unique_name`) and 97.2 % (`recording_context`) of the cases.
- **No check against persons on the recording.** 38 links contradict one, and the cases looked at are duplicates or pair entries.

## Implementation outline

- `catalogue/title_person_links.py`: the rule without database access, and `link_by_title(conn, mention_ids=None, commit=True, write=True)`, built like `link_by_dominance`: it re-evaluates its own links, writes only changed rows and logs `Progress`. It loads evidence only for titles that occur in scope.
- `rebuild/stage_b_title_persons.py` and the step `B2b` in `rebuild/build.py`.
- `rebuild/lab/rules.py`: one entry between `name` and `work_composer`, plus the title evidence in `Knowledge`. The export already has all the columns.
- Migrations 038 and 039 widen and validate the check on `link_method`, as 036 and 037 did. No backfill.
- `disc_candidates.py`, `_AUTHORED` and `docs/pipeline.md` as described above.

**Runtime.** The prototype needs about 2.5 minutes of computing time for titles and names, and seconds for the join. With database reads and up to about 110,000 written rows I expect 4 to 6 minutes. A dry run on 10,000 credits gives the real figure before the build.

**Tests.** Unit tests for each part of the rule with the examples above, including Johann and Josef Strauss. Database tests: own links are re-evaluated and removed, a second run writes nothing, links of other methods stay untouched, works see the new links, disc candidates do not. A build test checks the position of B2b.

## Done when

- The lab run against `main-b22` confirms the gain (about 31,400 DNB links) and the control.
- A fresh agent checks 100 random new links, drawn from bare surnames and initials, against the raw records: at most 3 wrong. **If there are more, the rule goes to at least 2 credits and a new sample is drawn.**
- After a local build, #380 has the open DNB author credits before and after, and the effect on the #261 sample, including wrong works.
- Works recall (#67) is not worse. If it is, the rule moves behind B3c (approach B).
- B2b takes at most 6 minutes.

## Decided by the owner (2026-12-31)

1. **Place:** before B3, so that works use the links.
2. **ID required** for surnames and initials, at the cost of about 8,700 links for now.
3. **One credit is enough** as evidence, with 2 as the fallback if the sample fails.

Scripts and results: `D:\catalogue-data\agent-scratch-2026-12-31-issue-380\` (`prep.py`, `join.py`, then `e1.py` to `e7.py`; results in `x\*.out`).
