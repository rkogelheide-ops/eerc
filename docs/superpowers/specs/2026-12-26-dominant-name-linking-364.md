# Link a name to the person who dominates it (#364): counts and design

Status: approved by the owner on 2026-12-26, including the three points at the end. Plan: `docs/superpowers/plans/2026-12-26-dominant-name-linking-364.md`. Classification: normal (it changes a linking rule and shifts build results). First step of #346.

## Why

A DNB credit carries no authority ID, so it is linked by name, and today only when exactly one person fits. One stray entry is enough to block a famous name: "I. Berlin" with 1 credit blocks Irving Berlin with 5,829. Every new source adds such entries, so more data makes linking worse. 48.8 % of the DNB credits have no person, and "person missed" is the largest failure in the #261 sample.

## Goals

- A name links to the person who clearly dominates it, also when small entries share the name.
- A wrong person stays rare: at least 97 % agreement, separately for full names and for surnames alone.

## Non-goals

- Splitting DNB credit text (#356), merging duplicate persons (#286, #354).
- Ensemble credits. They keep their rule from #266 (see "Decisions made in this design").
- New persons. The rule links only to persons who already exist.

## Anti-goal

- Guessing between namesakes. "Johann Strauss" must not turn father and grandson into the son because the son is more frequent.

## The rule

The input is a credit that is still unlinked, has no authority hints and is not an ensemble credit.

1. **String and role kind.** The credited name is compared as a whole string: case, accents and punctuation removed, "Surname, Given" turned round, a trailing Discogs number such as "(7)" dropped. There are two role kinds: authoring (`AUTHORING`) and everything else, without `ensemble`.
2. **Evidence.** Count the credits with this string and role kind that are linked by `authority`. Links made by name never count, so the rule cannot confirm itself (#237).
3. **Surname alone.** If the credit has no given name or initial, persons known only by a surname and without a GND or Wikidata ID do not count. SBN and Discogs have entries that are just called "Wagner" or "Schubert".
4. **Dominant share.** At least 3 credits remain, and one person holds at least 95 % of them.
5. **Who can be linked.** The person has kind `person`. If the credit has only a surname, an initial or an abbreviation, the person also needs a GND or Wikidata ID.
6. **Namesake guard.** No link if other identified persons together hold 1 % or more of the string's credits. A person counts here when they have a GND or Wikidata ID, a birth date that differs from the dominant person's (a missing date counts as different), and a name that is not just a shorter form of the dominant person's name.
7. **The side's own evidence wins.** No link if a composer of a work linked to the side, or a person linked by authority on the same own recording, also fits the name and is someone else, unless the dominant person is there too. The credit stays open.

An `author` credit gets the category `composer` or `lyricist`, as in `link_by_name`.

### Examples

| Credit | Result | Why |
|---|---|---|
| Irving Berlin (author) | Berlin, Irving (5249) | 100 % of 3,533 credits |
| Adalbert Lutter (performer) | Lutter, Adalbert (12784) | 100 % of 262 |
| Marek Weber (performer) | Weber, Marek (4482) | 97.9 % of 379; the rest is his orchestra, which has no ID |
| Franz Völker (performer) | Völker, Franz (126) | 100 % of 685 |
| Mozart (author) | Mozart, Wolfgang Amadeus (54) | 99.9 % of 1,856 |
| Johann Strauss (author) | open | the son holds 96.0 %, the father 3.9 %: namesake guard |
| Wagner (author) | open | Richard holds 91.8 % |

## Where it runs

In a new build step, **B3c**, directly after B3b. The issue proposed to run the name links again after the person merges in B2. B3c is better for three reasons:

- **The merges are done.** 11,036 open credits have exactly one candidate in the finished build. The dominant share alone links 9,797 of them to that same person. A second run of `link_by_name` would add only the other 1,239, so it is not needed.
- **The more specific rules go first.** `recording_context` (B2) and the composer of the linked work (B3b, #299) have already decided. B3c sees only what they left open.
- **No feedback.** B3 matches works partly by the persons on a side. In B2, the new links would influence the work links that rule 7 uses as a check.

The links get their own `link_method`, `dominant_name`. They are evidence for nothing:

| Place | Change |
|---|---|
| Recording merges (B4), `recording_evidence.py` | none; only listed methods count |
| Disc candidates (B5), `disc_candidates.py` | exclude `dominant_name`, next to `work_composer` |
| Works matching, `works/sides.py` | exclude it, so that a rematch on a finished build does not read it |
| `_AUTHORED` in `name_linking.py` | add it, so that a removed link shows `author` again |
| Performers carried across a recording (B8) | none; they are carried over like `unique_name` links. B8 feeds only the website and the gate |

## What the counts showed

Measured offline on 2026-12-26 on the extracts of local build 21. "Agreement" compares the rule with credits already linked through the recording or the work, which do not use the string statistics. A link to a duplicate entry with the same name counts as agreement.

**1. The rule as written in the issue often links surnames to nobody in particular.** If the evidence of one source is left out, "Wagner" and "Schubert" win as bare entries without an ID. Requiring an ID and ignoring these entries (rules 3 and 5) improves both numbers for surnames:

| Surname alone, authoring | Open credits predicted | Agreement with the work's composer |
|---|---:|---:|
| Rule of the issue | 54,611 | 97.8 % |
| With rules 3 and 5 | 60,616 | 99.7 % |

**2. Effect of the final rule.**

| | Without the namesake guard | **With the guard (proposed)** |
|---|---:|---:|
| New links | about 175,000 | **about 163,000** |
| DNB credits with a person | 51.2 → 67.6 % | **51.2 → 66.5 %** |
| Agreement, full name | 99.6 % (101,064) | **99.7 %** (99,346) |
| Agreement, surname alone | 98.4 % (63,609) | **98.5 %** (61,321) |
| Expected mix-ups of identified namesakes | about 450 | **about 50** |
| #261: recordings with a missed person, of 117 | 28 → 22 | **28 → 22** |

The rule decides 17 open sample credits, all correctly. The issue names 197,738 links and about 70 %; that includes 18,222 ensemble credits, which stay out here.

**3. The guard costs about 12,000 links, mostly correct ones.** The largest groups are Joh. Strauss (2,012), Johann Strauss (1,565), Warren (541) and J. Strauss (414).

**4. Contradictions are rare.** Rule 7 holds back about 1,260 credits before the guard. In about 300 of them the two persons are really different, for example "Joh. Strauß" on a work by Josef Strauss. The rest are duplicate entries of one person.

**Limits of these numbers.** The comparison credits are probably easier than the open ones, because their person was already on the recording. The names that `linkable()` rejects ("C. M. v. Weber", "Fats" Waller; about 6,500 links) do not occur among them. With one library source left out at a time, 1.1 % (SBN), 1.8 % (BnF) and 0.3 % (SLUB) of such names go to a different person. The reviewed sample below is therefore the real test.

## Approaches

| | Advantage | Disadvantage |
|---|---|---|
| **A. Share per credited string, own step B3c (recommended)** | Highest agreement; the evidence is the exact spelling; cannot feed back into works or merges | Silent for spellings that no authority credit carries |
| B. Share over all persons who fit the name | Reaches 17,811 more credits ("Bernhard Etté", "Schumann") | Where A is silent, surnames agree only 86.3 %, below the 97 % target |
| C. Change `link_by_name` in B2 | No new step | The links would influence work matching; the linked work cannot serve as a check |

**Thresholds.** 90 % would predict about 9 % more credits and lower the agreement for surnames from 98.4 to 98.1 %. 99 % would predict about 16 % fewer and gain 0.1 to 0.2 points. A minimum of 10 instead of 3 credits costs 10 % of the credits and gains 0.3 points for surnames. 95 % and 3 credits stay.

## Decisions made in this design

- **Ensembles stay out.** The share agrees with the recording in only 94.4 % of the ensemble credits, below the target.
- **A person credit does not link to an ensemble entry**, as in #266. This leaves 2,430 credits open.
- **Names that `linkable()` rejects are allowed.** The filter protects against misreading a name; here the whole string must have been linked by an authority before.

## Implementation outline

- `catalogue/dominant_name_links.py`: the rule as a function without database access, and `link_by_dominance(conn, mention_ids=None, commit=True, write=True)`, built like `link_by_work`. It re-evaluates its own links on every run, writes only changed rows and logs progress with `Progress`. The dry run (`write=False`) gives the counts before a build.
- `rebuild/stage_b_dominant_names.py` and the step `B3c` in `rebuild/build.py`.
- Migrations 036 and 037 widen and validate the check constraint on `link_method`, as 034 and 035 did. No backfill.
- The module docstring of `name_linking.py` says that V1 and V2 still hold inside `link_by_name` and that B3c adds to them.

**Runtime.** B3b took 156 s for 276,683 credits and 34,534 changed rows. B3c looks at about 440,000 credits and writes about 163,000 rows, so I expect 4 to 6 minutes. This is an estimate; the dry run on 10,000 credits gives the real basis before the full run. B2 does not get slower.

**Tests.** Unit tests for each part of the rule, with the examples above. Database tests: own links are re-evaluated and removed, a second run writes nothing, `authority`, `unique_name` and `work_composer` links stay untouched, and `dominant_name` is no evidence in B4, in B5 or for works. A build test checks the position of B3c.

## Done when

- The dry run on all credits confirms the agreement of at least 97 % per group and posts links gained in #364. Existing links do not change, because the step only fills open credits.
- An agent reviews 100 random new links against the raw records: at most 3 wrong, counted for full names, surnames and names that `linkable()` rejects.
- Irving Berlin, Adalbert Lutter, Marek Weber and Franz Völker are linked on DNB records. No "Johann Strauss" credit is linked by `dominant_name`.
- After a local build, the DNB link rate and the #261 rates before and after are in #364, with "person wrong" at most 5 %.
- B3c takes at most 6 minutes. This replaces "B2 does not grow by more than 2 minutes".

## Decided by the owner (2026-12-26)

1. **The rule adds to V1 and V2.** A name with several candidates used to stay open. Now it links when one person clearly dominates.
2. **The namesake guard is in.** It gives up about 12,000 mostly correct links and avoids about 400 mix-ups such as Strauss father and son.
3. **The new step may take up to 6 minutes.** This replaces the limit of 2 more minutes in B2.

Counts and scripts: `D:\catalogue-data\agent-scratch-2026-12-26-rule-lab\issue-364\` (`prep.py`, then `a.py` to `d.py`; results in the `.out` files).
