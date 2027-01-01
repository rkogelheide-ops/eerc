# Pilot: let AI decide what is the same (#405)

Status: waiting for the owner's approval. Classification: normal (new dependency, paid API calls, groundwork for data rules). The scope and the cost limit come from the owner (2027-01-01); recordings and the rules on uncertainty were added the same day.

## Why

EERC's rules cannot recognise everything that is identical. Discs stay unconnected, works are split or wrong, persons appear several times, and entries without a matrix number belong to no recording. The owner expects that AI can clear up many of these cases. The pilot shows whether that is true and what it costs.

## Goals

For works, discs, persons and recordings separately:

- how often a model is wrong, and how much it leaves open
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
| Works: same title, several works | 58,378 titles | 159,337 works | 8,171 titles with GND links by composer, 385 of them with several GND works |
| Discs: same number, kept apart | about 100,000 pairs across sources | not counted as groups yet | 29,265 pairs joined by matrices, 107,096 pairs of neighbouring numbers (#254) |
| Recordings: same title and performer, at least one entry without a recording | 142,874 groups (an entry can be in several) | 492,412 entries have no usable matrix number | 30,430 recordings confirmed by matrix in several records; 30,801 groups with several confirmed recordings |
| Persons: same name, several entries | 6,632 names | 17,989 persons | 9,307 persons with authority links from several sources, 185 names shared by different persons with a GND or Wikidata ID |

Reading about 60 works, 45 open credits and 60 disc pairs showed:

- **Works** split because a local work hangs on one surname, often the lyricist's. "Drei alte Linden" is filed under Balz, not Winkler. Sources without a composer form another work.
- **Discs** stay apart because one source gives a face number as the matrix, or describes only one side. Of seven pairs that count as different by matrix, five looked like the same disc. Where the titles differ, most pairs really were different discs.
- **Persons** with the same name can be duplicates, namesakes, or a leader and their orchestra.

Recordings were only counted, not read. The same title by the same performer can be a second recording made years later. That is the main risk of this task.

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

Every entry appears exactly once. For works, the group also holds up to 10 GND works, labelled G1, G2 and so on. A set may name one of them or "none". The model never supplies an ID of its own. An answer with an unknown, missing or repeated label is invalid. It counts as unclear and is reported.

The instructions say that a wrong match weighs more than an open one. `likely` means that the facts point to a match but leave room for another explanation.

### What an entry contains

| Task | Group | Shown per entry |
|---|---|---|
| Works | same normalised title | titles as written, credited names with roles, performers, sources, number of entries; for GND works title, variants, composer, larger work, catalogue number |
| Discs | same label family and number, one number per record | source, label and number as written, sides with titles and matrices, performers |
| Persons | same name | name, kind, life dates if the source gives them, names as credited, roles, sources, up to 8 titles with co-performers |
| Recordings | same title and a shared performer, at least one entry without a matrix | source, title, performers as credited, label and number, side, matrix where the source gives one, recording or issue date |

For works, candidates are GND works with the same title, then those of a credited composer with the most similar titles. Groups with more than 12 entries are left out and counted. Names are shown as the source credits them, not as the person EERC linked. The entries of the persons task are built only from credits with an authority ID in the source. Dates are not in the lab export; the draw reads them from the harvested files, or leaves them out and the report says so.

Only catalogue data goes to the API. It holds nothing about the owner.

### The 1,000 groups

Drawn with a fixed seed and saved before the first call, 250 per task:

- **Known answers, about 125.** Two thirds contain entries that belong together, one third only look alike. For persons, the credits of one person are split by source into separate entries. Everything that gives the answer away is hidden: authority IDs for persons, matrices for discs and recordings, and the existing link for works. In the recordings task the one third that only looks alike are different matrices by the same performer with the same title.
- **Open cases, about 125.** Random groups from the open ones above.

Known cases are usually easier than open ones (#366). Three measures against this:

- Works with a known answer include entries without a composer, whose composer is known only from the same recording. If there are too few, the report says so.
- Errors on known and open cases are reported separately.
- The owner's check covers open cases only.

### Models and cost

Prices as of 2026-12-10, halved by the batch API. The estimate assumes 2,000 input and 1,000 output tokens per group; this is not measured.

| Model | 80 groups | 1,000 groups |
|---|---:|---:|
| Haiku 5.5 | $0.03 | $0.35 |
| Sonnet 5.6 | $0.56 | $7.00 |
| Opus 5.6 | $1.12 | $14.00 |

1. **Test run:** 20 groups per task on all three models, about $1.70. It shows whether groups and instructions work, and the real cost.
2. **Stop.** The owner sees the measured cost and the extrapolation, and decides.
3. **Main run:** the other 920 groups on two models, at most about $13.20. The plan is Haiku 5.5 and the better of Sonnet 5.6 and Opus 5.6 that fits the budget. If the instructions change after the test run, its 80 groups do not count in the result.

**The $20 limit is enforced in the program.** Requests go out in batches of at most 50, with at most 4,000 output tokens each. Before each batch, the program adds what was spent and the highest possible cost of the batch. If the sum exceeds $20, it stops. Spending is saved after each batch, so a restart counts on from there. An answer cut off at the token limit counts as unclear and is reported; if this happens often in the test run, the limit is changed before the main run.

Opus 5.6 requires that Anthropic keeps requests for 30 days. That is acceptable for public catalogue data.

### Measuring

- **Wrong matches:** of all pairs the model puts into one set, the share that does not belong together. The 3 % limit applies to the `certain` ones.
- **Is the certainty worth anything?** The same rate for `certain` and `likely`. If both are equally often wrong, the marking is useless and the report says so.
- **Missed matches:** of all pairs that belong together, the share it separates; counted apart from "unclear".
- **GND choice (works):** right, wrong, "none" and unclear. Also how often the right work was among the candidates.
- **Gap of the grouping:** of the known matches, the share that ends up in one group at all. AI cannot find the rest.
- Every rate comes with its confidence interval. With 125 known groups, a measured 3 % can mean roughly 1 to 8 %.

### The owner's check

About 50 open groups, with the raw records and the answers of both models:

- 35 where the models disagree
- 15 drawn from those where they agree, because both can make the same mistake

The disagreements are chosen for difficulty. Their error rate is reported apart and not mixed with the random ones.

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

## Done when

As in #405. The report is a comment there, and the owner's decision per task is recorded in #404.
