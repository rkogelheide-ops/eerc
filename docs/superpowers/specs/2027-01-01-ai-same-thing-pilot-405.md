# Pilot: let AI decide what is the same (#405)

Status: approved by the owner on 2027-01-01. Paid runs still need the owner's OK, see "Models and cost". Classification: normal (new dependency, paid API calls, groundwork for data rules). The scope and the cost limit come from the owner (2027-01-01); recordings and the rules on uncertainty were added the same day. Revised on 2027-01-01 after a review: harder known cases, an independent check of open cases, a main run on one or two tasks, and a decision with three outcomes.

## Why

EERC's rules cannot recognise everything that is identical. Discs stay unconnected, works are split or wrong, persons appear several times, and entries without a matrix number belong to no recording. The owner expects that AI can clear up many of these cases. The pilot shows whether that is true and what it costs, above all for the cases the rules fail on.

## Goals

For works, discs, persons and recordings, the test run shows whether the task is promising: does the model find matches in open cases, and are there obvious errors?

For the one or two tasks of the main run:

- how often a model is wrong **on open cases**, and how much it leaves open
- what it adds over a simple rule
- what a group costs, and what a run over all groups would cost and take

## Rules on uncertainty (owner, 2027-01-01)

1. **Every verdict says how sure it is.** It is stored with its certainty, the reason, the evidence used, the model and the date.
2. **An uncertain verdict is never evidence for another one.** The pilot goes further: no verdict of the AI feeds another, and the model sees only what the sources say. Links that EERC derived itself are not shown.
3. **The original data stay untouched.** A verdict is an additional statement beside them and can be removed without a trace.

For the pilot this shapes the input and the answer. For a later use in the build, #404 carries the rules on.

## Non-goals

- Changing the catalogue, the build or the website. The pilot reads an export and writes files.
- Importer errors. Example: SLUB names a composer twice and creates a second person; see #406.
- Spelling variants that no rule puts into one group. The pilot only measures how large this gap is.
- Albums with several numbers. "This disc is part of that album" is another question than "the same disc".

## Anti-goals

- A good result that rests on easy cases.
- Spending more than $20.

## What was measured (export of build 22, offline)

| Task | Open groups | Entries in them | Known answers available |
|---|---:|---:|---|
| Works: same title, several works | 58,378 titles | 159,337 works | easy: 8,171 titles linked by the rule "same title, same composer". Hard: 7,648 entries without any author credit whose work is known through a shared matrix |
| Discs: same number, kept apart | 18,975 numbers with 2 to 12 records (about 100,000 pairs across sources) | not counted | 29,265 pairs joined by matrices. No reliable pairs that are known to be different |
| Recordings: same title and performer, at least one entry without a recording | 94,140 groups of 2 to 12 with different entries (142,874 when every shared performer counts as a group of its own); they can still overlap | 492,412 entries have no usable matrix number | 30,430 recordings confirmed by matrix in several records; 30,801 groups with several confirmed recordings |
| Persons: same name, several entries | 6,632 names | 17,989 persons | 9,307 persons with authority links from several sources, 185 names shared by different persons with a GND or Wikidata ID |

Reading about 60 works, 45 open credits and 60 disc pairs showed:

- **Works** split because a local work hangs on one surname, often the lyricist's. "Drei alte Linden" is filed under Balz, not Winkler. Sources without a composer form another work.
- **Discs** stay apart because one source gives a face number as the matrix, or describes only one side. Of seven pairs that count as different by matrix, five looked like the same disc. Where the titles differ, most pairs really were different discs.
- **Persons** with the same name can be duplicates, namesakes, or a leader and their orchestra.

Reading 24 recording groups and 24 disc pairs for the revision showed:

- **Recordings:** many groups hold issues of one title from several countries or labels, and the entry without a matrix gives no more than title, performer and number. Often "unclear" will be the right answer. The same title by the same performer can also be a second recording made years later. That is the main risk of this task.
- **Recordings depend on Discogs:** 83,476 of 96,357 groups (87 %, larger groups included) consist of Discogs entries only. What this task is worth depends on the open question about Discogs (#123).
- **Different matrices do not prove different discs.** Of 12 pairs without a common recording, although their matrices are confirmed, at least 11 looked like the same disc with another spelling or a misread matrix. Such pairs cannot serve as known "different" cases.

## Approaches

1. **Assign local works to GND works only** (the first version of #405). Simplest, but says little about discs and duplicates.
2. **Decide pairs.** Easy to measure. A group of five entries needs up to ten calls, and the answers can contradict each other.
3. **Decide groups (chosen).** One call sorts all similar entries. It is closest to the real use and cheaper per entry. Measuring is harder; the answers are therefore broken down into pairs for the error rate.

The owner agreed to approach 3 on 2027-01-01, then for three tasks.

## Design

### One question for all tasks

The model gets one group of 2 to 12 entries, labelled E1, E2 and so on. It returns:

- **sets:** entries that are the same thing, each marked `certain` or `likely`, with a short reason and the facts it rests on
- **separate:** entries that are certainly none of the others
- **unclear:** entries it cannot place

Every entry appears exactly once. For works, the group also holds up to 10 GND works, labelled G1, G2 and so on. A set may name one of them or "none". The model never supplies an ID of its own. An answer with an unknown, missing or repeated label is invalid. It counts as unclear and is reported. So do a refusal and an answer that does not fit the schema.

The instructions say that a wrong match weighs more than an open one. `likely` means that the facts point to a match but leave room for another explanation.

### What an entry contains

| Task | Group | Shown per entry |
|---|---|---|
| Works | same normalised title | titles as written, credited names with roles, performers, sources, number of entries; for GND works title, variants, composer, larger work, catalogue number |
| Discs | same label family and number, one number per record | source, label and number as written, sides with titles and matrices, performers |
| Persons | same name | name, kind, life dates if the source gives them, names as credited, roles, sources, up to 8 titles with co-performers |
| Recordings | same title and a shared performer, at least one entry without a matrix | source, title, performers as credited, label and number, side, matrix where the source gives one, recording or issue date |

For works, candidates are GND works with the same title, then those of a credited composer with the most similar titles. Groups with more than 12 entries are left out and counted. Names are shown as the source credits them, not as the person EERC linked. In open cases matrices are shown as the source gives them, also where they contradict each other: that is the real difficulty. The entries of the persons task are built only from credits with an authority ID in the source. Dates are not in the lab export; the draw reads them from the harvested files, or leaves them out and the report says so.

Only catalogue data goes to the API. It holds nothing about the owner.

### The groups

All groups are drawn with a fixed seed and saved before the first call. One group belongs either to the test run or to the main run.

| Run | Tasks | Known answers | Open cases |
|---|---|---:|---:|
| Test run | all four | 10 per task | 10 per task |
| Main run, two tasks | the two most promising | 160 per task | 300 per task |
| Main run, one task | the most promising | 320 | 600 |

Open cases are random groups from the open ones above. They decide. Known answers only warn early and measure what the open cases cannot: missed matches and the GND choice.

**Known answers** have to rest on something other than the rule or the facts the model sees:

| Task | Belongs together | Only looks alike | Hidden |
|---|---|---|---|
| Works | an entry without an author credit and entries of the same work with a composer; proof is the shared matrix (2,240 titles) | the same, under a title with several GND works (126 titles) | the link, and that the entries share a matrix |
| Discs | pairs joined by matrices | none that is reliable | matrices |
| Recordings | entries confirmed by the same matrix (30,430 recordings) | different confirmed matrices, same title and performer (30,801 groups) | the matrix of at least one entry |
| Persons | credits of one person, split by source (9,307 persons) | persons with one name and different GND or Wikidata IDs, all of them credited by Discogs, which numbers namesakes on purpose | authority IDs; life dates except on entries with a DNB credit; the number Discogs puts behind a namesake, as in "Franz Huber (2)" (open groups keep it, as it is evidence there) |

- At most a third of the known works are easy ones, and they are reported apart.
- For discs, known answers can only show missed matches. Wrong matches come from the open cases alone.
- For persons, different IDs alone do not prove different persons. Of the first four such groups drawn, three looked like one person with an ID from each source (Tchaikovsky in SLUB, for example).
- For recordings, the different matrices can be misspelt as well. The reviewer checks each supposed error on them before it counts.

### Models and cost

Prices as of 2026-12-10, halved by the batch API. The estimate assumes 2,000 input and 1,000 output tokens per group; this is not measured.

| Model | 80 groups | 1,000 groups |
|---|---:|---:|
| Haiku 5.5 | $0.03 | $0.35 |
| Sonnet 5.6 | $0.56 | $7.00 |
| Opus 5.6 | $1.12 | $14.00 |

The table assumes that thinking is included in the 1,000 output tokens. All models run with the effort `medium`, set explicitly. Thinking cannot be switched off on Sonnet 5.6 and Opus 5.6 and is billed as output, so the real cost can be clearly higher.

1. **Test run:** 20 groups per task on all three models, about $1.70. It shows the real cost, whether groups and instructions work, and which tasks are promising.
2. **Stop.** The owner sees per task: the measured cost, the share of open groups with a `certain` match, the errors found, and the size of the full run. An agent reads all 80 groups against the raw records for this. 20 groups give no error rate; they only sort out tasks that clearly do not work. The owner chooses one or two tasks and approves the spending.
3. **Main run:** 920 new groups on two models, about $13.20 by the estimate. The plan is Haiku 5.5 and the better of Sonnet 5.6 and Opus 5.6 that fits the budget. If the measured cost is too high, the larger model is Sonnet; if that is not enough, one task is dropped rather than the groups per task reduced.

**What a full run would cost.** About 181,000 groups, with the same assumptions: about $60 with Haiku 5.5, $1,300 with Sonnet 5.6 and $2,500 with Opus 5.6. This is rough, because the output tokens are not measured. The test run replaces these figures, per task.

**The $20 limit is enforced in the program.** Requests go out in batches of at most 25, with at most 8,000 output tokens each, thinking included. Before each batch, the program adds what was spent and the highest possible cost of the batch. If the sum exceeds $20, it stops. Spending is saved after each batch, so a restart counts on from there. Only one run works at a time, and a run stops when the spending file is missing or holds less than the answers cost. An answer cut off at the token limit counts as unclear and is reported; large groups are hit first, so the report names their size. If it happens in more than 2 of the 80 groups of a model, the limit is changed before the main run. The limit covers the API calls of the pilot; the review below runs in Claude Code and is not part of it.

Opus 5.6 requires that Anthropic keeps requests for 30 days. That is acceptable for public catalogue data.

### Measuring

- **Wrong matches on open cases (decides):** one `certain` match per group is drawn at random, so that large groups do not count several times. The share that the review finds wrong is the error rate.
- **Is the certainty worth anything?** The same rate for 50 `likely` matches per task and model. If both are equally often wrong, the marking is useless and the report says so.
- **Left open:** the share of open groups without any `certain` match.
- **Missed matches (known answers):** of all pairs that belong together, the share the model separates; counted apart from "unclear".
- **GND choice (works):** right, wrong, "none" and unclear. Also how often the right work was among the candidates.
- **Gap of the grouping:** of the known matches, the share that ends up in one group at all. AI cannot find the rest.
- **Comparison with a simple rule:** the known answers are also decided by "everything in the group is the same" and by EERC's present rules on the same input. The model is only useful where it makes fewer errors than the first or finds more than the second.

Every rate comes with its 95 % confidence interval.

### The review of open cases

1. A fresh agent that did not work on the pilot checks 200 open groups with a `certain` match per task and model, and 50 with a `likely` one. Where both models propose the same match, it is checked once, so two models need fewer than twice as many cases. It sees the raw records and the proposed match, but not which model proposed it, how sure it was or why. It answers right, wrong or undecidable, with the evidence. If there are fewer than 200, it checks all of them and the interval gets wider.
2. If both models propose a match in the group, both are checked. Each model has its own rate.
3. **The owner checks about 50 groups:** 25 that the agent calls wrong or undecidable, and 25 drawn at random from those it calls right. Until all of them are checked, every result is marked provisional. The random ones show how far the agent can be trusted. It may be a Claude model too and make the same mistakes; in #261 agents agreed with the owner on 27 of 36 rows.
4. Where the owner disagrees, the owner's answer counts. If the owner finds more than 2 errors among the 25 random ones, the agent's rate is not used and the task gets "measure more".

Undecidable matches are reported as their own share. A match that the raw records do not support should not have been `certain`; they therefore count as wrong in the decision.

### The decision

Per task and model, on 200 reviewed matches:

| Result | Wrong | Meaning |
|---|---|---|
| **Go on** | at most 4 (2 %) | the true rate is very likely at most 5 %, the limit of #404 |
| **Measure more** | 5 to 11 | the sample cannot tell; the owner decides whether a larger one is worth it |
| **Drop or change** | 12 or more (6 %) | the true rate is very likely above 3 % |

How often each result comes up for a given true error rate:

| True error rate | Go on | Measure more | Drop |
|---:|---:|---:|---:|
| 1 % | 95 % | 5 % | 0 % |
| 2 % | 63 % | 37 % | 0 % |
| 3 % | 28 % | 70 % | 2 % |
| 5 % | 3 % | 67 % | 30 % |
| 8 % | 0 % | 12 % | 88 % |

"Go on" also needs a benefit: the report says how many open groups a full run would settle, at what cost. With fewer than 200 matches the same two interval limits apply, not the counts.

### Where it lives

- New package `pilot/` with the steps `draw`, `run`, `score` and `review`, started from `.venv` on the laptop. It uses the export files of the rule lab.
- `anthropic` is added to `requirements-dev.txt` only, so the website and the build do not get it.
- Groups, answers and reports go to `D:\catalogue-data\pilot-405\`, outside Git.
- Each model answer is saved with model, date, instruction version and token counts.
- Tests need neither database nor network: grouping, hiding, checking an answer, scoring, and above all the cost limit.

## Calls made by the author

Please check these while reading:

1. **A leader and their orchestra are not the same.** For Adrian Schubert, the person stays apart from his orchestras. Two names of what may be one orchestra are left to the model, which may say "unclear".
2. **The same song in another arrangement or language is the same work.** A potpourri that contains it is not.
3. **A reissue under the same number with other recordings is another disc.**
4. **One recording is one matrix; takes stay a detail of it** (#79, decided earlier). A new recording of the same piece by the same performer is another recording.
5. **Build 22 is used, not build 23.** Its export exists. The rules of build 23 change discs and persons somewhat, so the open discs are taken from the lab run that already contains them.
6. **The budget goes into one or two tasks after the test run,** instead of 250 groups for each of the four. With 250 each, no task would get a usable error rate.

## Done when

As in #405, with two changes that the issue takes over once this design is approved: the three outcomes above replace the fixed limit of 3 %, and the error rates are due for the tasks of the main run only. The report is a comment there, and the owner's decision per task is recorded in #404.
