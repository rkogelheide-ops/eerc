# Use the copies of a disc as evidence for persons and works (#381): counts and design

Status: approved by the owner on 2026-12-31. Classification: normal (it changes the build order and linking rules and shifts build results).

## In short

The issue assumes that discs must be joined **before** persons and works. The counts do not support that. The copies help most when they are read **after** the existing rules:

- **Works gain a lot:** about 25,000 entries move to the work of their copy, and 18,400 of them get a composer that way.
- **Persons gain little:** about 7,500 open credits. Read earlier, the copies would replace good links with worse ones.

So the disc merge stays behind B4. The works step B4b moves behind it, and one new person rule joins it there.

## Goals

- Entries on the same side of a joined disc that name the same piece point to the same work, also when one of them has no matrix.
- A credit that every other rule left open links to the person whom a copy credits on the same side.
- No link found this way is evidence for a disc, a recording or another link.

## Non-goals

- A recording for a side without a matrix (#258). That issue can use the side table introduced here.
- Showing a copy's performers on an entry that names none (#401).
- A general second pass (#346).

## Anti-goal

- A copy that overrules a link the entry already has by its own evidence.

## Who reads what

| Step | Reads from other entries | Consequence |
|---|---|---|
| B2, B2b, B3b, B3c persons | authority persons on the own recording; titles; works | need no disc |
| B3 works | the entry's own credits | needs no disc |
| B4 recording merges | persons, works, matrices | must not see links made through a disc |
| B5 disc merge | matrices, numbers, titles, side letters; **no persons, no works** | could run any time after B1 |
| B5 disc candidates | shared persons, as support for the report | must not see links made through a disc |
| B4b one work per recording | works and credits of the recording | gains from the sides, so it belongs behind B5 |

Checked on build 22 with the rule of #254: with the recordings as they were before B4, the merge gives exactly the same 688,835 discs. Moving it to the front would be safe, but it is not needed.

## What was measured (offline, build 22 with #380 and #254)

94,554 joined discs have 183,276 sides with two or more entries, 428,365 entries in all. 330,871 of them belong to their side by matrix, 97,494 by title.

### Persons

The rule tried: exactly one person linked by a source ID on the same side of another record fits the name (`_context`, as in `recording_context`).

| 510,027 credits on these sides | Credits |
|---|---:|
| Open before, now linked | 7,548 |
| Same person as before | 371,209 |
| Different person, if the copy came first | 843 |
| Still open | 130,427 |

The 843 are the argument against "discs first". In the 30 looked at, the copy often leads to a duplicate without an ID or to a pair entry: "George Gershwin" becomes "George & Ira Gershwin", "Boito" becomes "Бойт". That is why the rule only looks at credits that are still open.

Of the 7,548 links, 6,867 are DNB credits. 2,457 lead to a person with a GND or Wikidata ID, 5,084 to one without, and 7 to placeholders, which the rule will leave out.

**Control.** Credits with a source ID, decided from the surname and the copies of other sources only:

| Side matched by | Both persons have an ID: decided | Different person |
|---|---:|---:|
| Matrix | 9,933 | 1.0 % |
| Title | 2,311 | 0.8 % |

Where one of the two persons has no ID, the control cannot tell a duplicate from an error. The agent check has to answer that.

### Works

The rule of #365 (`recording_rule.decide`) was run on groups of entries connected by a recording **or** a disc side, starting from the links after B4b.

| | Count |
|---|---:|
| Groups with alike titles on different works, before | 23,708 |
| The same, after | 2,086 |
| Entries that move | 24,973 |
| of these, entries without a recording | 20,125 |
| of these, from a work without composer to one with | 18,398 |
| of these, from a local to a GND work | 4,026 |
| Held back because the composers contradict each other | 4,655 |

Typical: BnF has "Mon ange : slow chanté" without a composer, the copy credits Coquatrix.

**Control.** The composer and work of an entry are hidden, and its side decides:

| Side matched by | Entries that move | Work of a composer the entry does not credit |
|---|---:|---:|
| Matrix | 21,120 | 0.8 % |
| Title | 3,714 | 2.6 % |

- Some of the 2.6 % are spellings ("derevitsky" / "derewitzky") or contradictions between the sources, not errors of the rule.
- For matrix sides the control is too kind, because B4b had already united many of these entries. The row for titles is the one that counts. It is close to the limit of 3 in 100, so the agent check decides.

## The design

### Order

`… B3c, B4, B5, B5b, B5c, B5d, B6 …`

| Step | What it does |
|---|---|
| B5 | discs, unchanged |
| **B5b** (new) | writes which entries share a side into `mention_disc_side` |
| **B5c** (new) | links open credits through the side, `link_method = 'disc_side'` |
| **B5d** (today's B4b) | one work per recording **and** side |

### Which entries share a side

Per disc with two or more records:

1. Entries with the same recording or the same matrix key without label scope share a side. Entries of one record with the same letter count as one.
2. An entry without a matrix joins the one side whose title matches (`disc_sides.titles_match`). If none or several match, it stays alone.
3. Added after the check: two DNB or two SLUB entries with different letters are never joined by title, because these sources write one entry per side and both titles often share a long film or operetta subtitle. An entry that has the matrices of both lettered sides of another record joins neither.
4. The letter alone never decides, because sources letter the sides differently (#254). The disc page may still fall back on it, since there it only affects the display.

The table holds `mention_id`, `side_id` (the lowest entry ID of the side) and `how` (`matrix` or `title`). Only sides with two or more entries are stored.

### Persons (B5c)

- **In scope:** credits without a source ID that are still open; no ensembles.
- **Evidence:** persons linked by `authority` on the same side in another record, no placeholders.
- **Decision:** `_context`, unchanged. Two fitting persons mean no link.
- An ID is not required, as in `recording_context`, which rests on the same kind of evidence.

### Works (B5d)

- A group is everything connected by a recording or a side. The rule itself and its guards stay as they are.
- A move whose evidence is on the same recording keeps the method `recording` or `recording_weak`. Otherwise it is `disc_side` or `disc_side_weak`.
- The old link stays as `rejected`, as today.

### No circles

B2 to B5 have finished when the new links appear. In addition, `disc_side` person links join `NOT_FED`, so B5d does not read them, and `_AUTHORED`, so a removed link shows `author` again. Neither B4 nor the disc candidates accept the new method, in case one of them is ever run again.

### Where it lives

| File | Change |
|---|---|
| `catalogue/disc_sides.py` | the pure function that groups the entries of a disc into sides |
| `catalogue/disc_side_links.py` (new) | writes the table; the person rule |
| `catalogue/works/recording_works.py` | groups by recording and side; the new methods |
| `catalogue/name_linking.py`, `catalogue/works/sides.py`, `catalogue/disc_candidates.py` | know the new method |
| `rebuild/build.py`, `rebuild/stage_b_*.py` | new order and steps |
| `rebuild/lab/` | the person rule in `RULES`; a report for the works moves, for which the export also needs work titles, composer keys and `part_of` relations |
| `catalogue/db/migrations/` | the table, and the new person method in the check of `mention_person` (`mention_work.method` has none); schema only |
| `docs/pipeline.md`, `docs/data-model.md` | the order with the reason for each dependency; the table |

### Runtime

Offline, grouping the sides took 27 s and the works rule 70 s, both including loading. In the build I expect less than 5 minutes more; the issue allows 10. Reading and writing in PostgreSQL has not been measured, so the plan starts with a dry run on a sample.

## Result of the rule lab

Build 22 with the links as they were before any move, the discs of `lab-discs`, code of commit d401228. Works and persons were compared with a lab run without sides.

| | Forecast | Lab |
|---|---:|---:|
| Discs | 688,835 | 688,835 |
| Open credits that get a person | about 7,500 | 7,578 |
| Person links changed or lost | 0 | 0 |
| Work moves gained | about 25,000 | 26,727 |
| Work moves changed | - | 360 |
| Work moves lost | - | 540 |
| Moves to a work with a composer, from one without | 18,398 | 19,417 |
| Groups with alike titles on different works, before and after | 23,708 to 2,086 | 39,712 to 2,534 |

- The forecast started from the links after B4b, the lab from the links before any move, so its "before" is higher.
- Most of the 540 lost moves (443 in the first lab run) are no longer needed: the other entry now joins the work of this one.
- Without sides, the lab repeats 34,550 of the 34,555 moves of build 22; the rest are ties.

**Controls**, repeated with the final code:

| Side matched by | Works: composer the entry does not credit | Persons: different person, both with ID |
|---|---:|---:|
| Matrix | 1.3 % of 33,016 | 1.0 % |
| Title | 2.7 % of 5,132 | 0.8 % |

The title control for works was 3.1 % at first, above the limit of 3. The owner decided on 2026-12-31 to go on to the agent check. The two guards for sides, added afterwards, brought it to 2.7 %.

**Agent check** against the raw records, 100 cases each, half of the work cases by title:

| | Right | Wrong | Cannot tell |
|---|---:|---:|---:|
| Works | 97 | 3 | 0 |
| Persons | 88 | 1 | 11 |

- Works: one entry was joined to the other side of its disc. The guard for DNB and SLUB came from this case; the other 199 cases are the same in the final run. One title was alike only through a long film subtitle (a rule of #365, now issue #402). One Discogs composer credit is wrong.
- Persons: the wrong one is an error in Discogs. In the 11 open cases the person found has only a surname and no ID.

**Runtime.** Expected in the build: about 1 minute for B5b, 2.5 for B5c and 3 to 8 for B5d, together about 4 to 10 minutes more than B4b took. This is extrapolated from dry runs on samples and from the query plan, not measured on all data. The limit is 10 minutes, so the next build has to show it.

## Approaches

| | Advantage | Disadvantage |
|---|---|---|
| **A. Copies as a late hint, behind B5 (recommended)** | Existing links stay; no circles by construction; discs unchanged | B3 does not see a copy's composer. The copy itself does, and B5d carries its work over |
| B. Discs directly after B1, copies used in B2 and B3 (the issue's title) | Persons and works see the copies at once | The copy displaces better links (843 cases); touches the core of B2 and B3; guards against circles needed in B4 |
| C. As today, then persons and works a second time | Would also catch chains | B2 and B3 took 49 of the 144 minutes, so a full repeat breaks the time limit |

What B could gain in B3 beyond A was not measured. I expect little: a copy with the same title and a composer has already found its work, and B5d passes it on.

## Tests

- **Unit, sides:** matrix, scope-free key, title, swapped letters, two matching titles, two sides of one record.
- **Unit, persons:** a clear person, two fitting persons, a placeholder, an existing link that stays.
- **Unit, works:** an entry without a matrix moves; contradicting composers do not; a group connected by a side and a recording.
- **Database:** B5 to B5d on a small example, run twice with no change the second time; the steps in the right order.

## Done when

- The lab confirms the forecast: about 7,500 person links gained, none changed or lost; about 25,000 work moves. Clear differences are explained.
- A fresh agent checks 100 person links and 100 work moves against the raw records, at most 3 wrong in each. Half of the work moves rest on a title match, the riskier kind.
- The next build has the same discs as the lab run of #254 and takes at most 154 minutes, apart from the time of B2b (#380).
- The table of the issue is repeated on that build in a comment there.

## Decided by the owner (2026-12-31)

1. **Discs stay behind persons and works (approach A).** This departs from the original title of the issue, which is now "Use the copies of a disc as evidence for persons and works".
2. **Performers from the copy.** 15,824 entries name no performer, nor does their recording, but a copy of the disc does. 14,838 of them are BnF entries matched by title. B8 could pass the performers on, marked as derived. This is an issue of its own after this one (#401), because it changes the website's queries and what visitors see.

## Data

Scripts and output: `D:\catalogue-data\agent-scratch-2026-12-31-issue-381\` (`order.py`, `sides.py`, `persons.py`, `works.py`, `works_control.py`, `persons_control.py`). Input: the lab export of build 22 and the disc run `sides-254-reviewed`.
