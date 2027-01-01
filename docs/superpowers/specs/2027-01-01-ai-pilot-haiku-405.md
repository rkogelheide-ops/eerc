# AI pilot: main run with Haiku only (#405)

Status: approved by the owner on 2027-01-01 with works and recordings across sources. The change to works only and the plan were approved the same day. Four points changed after the code review and are marked "(after the review)"; they wait for the owner's OK together with the pull request. Classification: normal (changes instructions, selection and measuring; paid API calls). Replaces the sections "The groups" (main run), "Models and cost" (main run) and "The decision" (what is counted) of `2027-01-01-ai-same-thing-pilot-405.md`. Everything else there stays valid, above all the rules on uncertainty, the hiding of answers and the $20 limit.

## Why it changes

The test run (80 groups, three models, $0.74, result in #405) and the owner's answer to it:

- **Sonnet and Opus are too expensive.** Over all open groups they would cost about $600 and $965. The owner rules that out for a private project. Haiku would cost about $42.
- **Haiku is timid, not wrong.** It called only 13 sets certain (12 right) but 45 likely (43 right, 1 wrong, 1 undecidable). Counting both, 55 of 58 were right. This is a small sample and gives no error rate.
- **Many groups need no AI.** See the next section.
- **The sample hardly held cases that can go wrong:** re-recordings by the same artist, different works of one title.

## Rules first, AI for the rest

Counted offline on build 23 (export of 2027-01-01):

| | Works | Recordings |
|---|---:|---:|
| Open groups | 56,254 | 96,962 |
| of these with two entries that share a disc, a label and number, or (works) a recording or a matrix | 16,168 | 34,443 |
| **Rest** | **40,086** | **62,519** |
| Rest with more than one source, no two entries on one disc | not counted | 4,216 |

Two entries of one title on the same disc are a case for a rule, which costs nothing and can be checked as a whole. For recordings that is #258, for works #408. The pilot therefore draws its open groups only from the rest: this is what AI would have to decide, and the error rate has to hold there. The rest is also harder than the test run.

(after the review) For works, the same matrix with at least four digits is a case for the rule, too, and a number counts even when its label belongs to no known family. This moved 4,746 more groups to the rule. About 4 % of the open groups drawn for a dry run still show one number on two entries: the catalogue marks that number as uncertain, or does not know the label. They stay in, because the present data gives a rule no safe hold on them.

## What changes

1. **Model:** Haiku 5.5 only.
2. **Task:** works only. 87 % of the open recording groups hold Discogs entries alone, and whether Discogs stays is open (#123). Across sources, only 4,216 groups are left once the same disc goes to a rule. That is too little gain for another 200 reviewed cases. Recordings can follow when #123 is decided.
3. **The known groups follow the same selection.** No two entries share a disc, a label and number, or a matrix; this also holds between two works that only look alike (after the review). Otherwise they would be easier than the open ones.
4. **Build 23** instead of 22. It already unites works on one side of a disc (#381).
5. **More facts for works:** label and number, and the matrix, as the source writes them. The test run left them out although they often decide. For groups with a known answer the proof is a shared matrix: the entries of that recording are already left out of the group, and a group that still shows its number twice, in whatever spelling, is dropped. An entry that is linked to two different works is left out.
6. **Clearer instructions** (version 2):
   - The lists hold only labels such as E1, never sentences.
   - Every entry stands in one place. If A goes with B and B with C, all three form one set; its certainty is that of the weakest link.
   - "certain" does not need proof against every thinkable namesake. Examples say what is enough: the same title with the same composer, or with the same matrix.
   - The same title alone is never enough, and neither is a shared performer if the title is common.
   - An entry that mixes several things is "unclear".
   - Reviewers see only the definition of a work, not the rules for "certain". Otherwise they would repeat the model's errors.
7. **More cases that can go wrong:** half of the known groups hold works that only look alike (so far a third). Build 23 has 99 titles for this and the main run needs 80; if they run short, the report says so. The easy known groups are left out.

Facts that the importers drop, such as composers in BnF titles, stay missing here. They are parser errors, see #409 (principle 1 of #404).

## Runs

| Step | Groups | Expected cost |
|---|---|---:|
| Trial of the new instructions | 40 new ones: 10 known, 30 open | $0.01 |
| Main run | 660 new ones: 160 known, 500 open | $0.20 |

The program reserves the highest possible cost of each batch, about $0.05. The total stays far below the $20, of which $0.74 is spent.

- **Trial:** it only shows whether the answers are usable and the instructions work. If more than 2 of 40 answers are unusable, or a wrong match follows from an instruction, the instructions are changed and a new trial (`trial2`) is drawn.
- **500 open groups,** because Haiku matched something in 6 of 10 open groups of works. In the harder rest it may be fewer. If 200 matches are not reached, all of them are reviewed and the interval decides; no groups are added (after the review).

## Measuring and decision

- **Certain and likely matches count together.** 200 matches are drawn at random from both and checked against the raw records, one per group. The same limits apply: at most 4 wrong "go on", 5 to 11 "measure more", 12 or more "drop or change". Undecidable counts as wrong.
- The report also shows both kinds apart. That tells whether the marking is worth anything, but the interval of each is wider.
- On "go on", a likely match is stored and shown as likely, and it is never evidence for another verdict (rules 1 and 2 of the owner).
- **Wrong matches on known look-alikes** are reported with their interval, per group. If some are joined in more than 5 % of these groups, the result is at most "measure more", whatever the open cases say. Our key can be wrong here (a Te Deum from "Tosca" stands under Verdi), so the reviewers check each such match among the other cases. One they call right does not count as an error.
- **Review:** 200 cases, 25 per agent, so 8 agents from the owner's Claude Code allowance. The owner then checks 50 cases as before. (after the review) "Go on" needs an owner who disagrees with none of the 25 cases that the reviewers call right; before, two were allowed. One error in 25 can already mean 4 % or more. Any disagreement makes it "measure more"; a "drop or change" stays as it is.

## After "go on"

Not part of the pilot; it gets its own design. This is the intended shape, from the principles of #404:

1. A finished build supplies the open groups. A job asks the model and writes the verdicts to a file, kept beside the GND snapshots.
2. The **next** build reads the file. It calls no service.
3. A verdict names the records by source and external ID, and the side or title, never EERC's own IDs, which can change. So it stays valid over builds. A group is asked again only when its facts change.
4. The job therefore runs once over everything, then only for new or changed groups, for example after a harvest. A new model or new instructions are a deliberate decision.
5. The database needs a table for the verdicts, a link method that marks AI, and build steps that apply them. The old tables for hand decisions are about to be removed (#345) and are not used.

A full run over the rest would cost about $11, at the measured price per group.

## Please check while reading

1. **Certain and likely count together.** Otherwise Haiku decides too little to be useful.
2. **Works only.** Recordings wait for #123.
3. **Groups on the same disc go to rules,** not to AI.
