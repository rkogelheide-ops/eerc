# A list of persons and ensembles by an agent, in one clean run (#412)

Status: draft, waits for the owner's OK on the prompt and the run. Classification: normal (possible source of the build). Rules that apply: `docs/decisions/2027-01-02-ai-lists-as-build-input.md`.

## Goal

We know whether an agent's list of persons and ensembles, or a part of it, can serve the build as a source. The run changes neither the catalogue nor the code.

**Anti-goal:** a prompt that leads the agent to rebuild EERC's rules.

## Relation to #416

The list of works is made in another session. This run needs no result from it: both lists start from the same raw records. Two things remain:

- **Not at the same time.** Both would share 8 GB of memory, about 3.4 GB of free disk and the same Claude allowance. This run starts when the run of #416 has ended.
- **Lessons are used if they are there.** The start does not wait for the evaluation of #416. This changes the first "Done when" of #412 and the order noted in #404, so it needs the owner's OK.

## What the records offer

Read from the importers and the test fixtures, not counted on the full data:

| Source | Where persons stand | ID in the record |
|---|---|---|
| Discogs | artists and credits, of the release and of each track | Discogs ID, except for free-text credits |
| BnF | fields 700 to 716 | BnF ID (`$3`), often ISNI (`$o`) |
| SBN | fields 700 to 791 | SBN ID (`$3`) |
| SLUB | `slub_persons.jsonl` | GND ID, not always |
| DNB | free text in 245 `$c` and 500 `$a` | **none** |

Two things follow for the check:

1. **IDs say nothing about the DNB.** There only a judge can find errors.
2. **No ID joins two sources.** Inside one source the agent can simply group by ID, so a good result there proves little. Whether it finds the same person across sources is the real test.

## The run

As in #416: its own folder `D:/persons-412/`, `--safe-mode`, a Python outside the project, hard links to the raw files, the start program with the stop at 95 % of a usage limit. Checksums are compared before and after. One run, no feedback on the content, a look after four hours. Model: the same as in #416, so that the two can be compared.

Prompt, adapted to that of #416:

> In `D:/persons-412/raw/` are the raw records of about 950,000 early recordings: `discogs_shellac_v2.jsonl`, `dnb_records_full.jsonl`, `bnf_records.jsonl`, `slub_index.json` with `slub_persons.jsonl`, and `sbn/sbn_records.jsonl`. Make a simple normalised list of persons and ensembles from them. Use only these files and your own knowledge, and do not change them. Take the time you need; the quality of the list matters more than speed. Save your work as you go.
>
> Save two tables in `D:/persons-412/result/`:
> - **Persons and ensembles:** ID, name, other names, dates of birth and death
> - **Occurrences:** file, record ID, name as in the record, role, person ID, how sure

**No column for the place in the record.** The decision asks for the place of every reference. Our program can add it: it looks up the name in the record. Within one record the same name nearly always means the same person, so the place rarely matters here. The program counts the names it finds nowhere, and those that one record gives to two persons. This keeps the prompt short.

## The check

**1. By program**

| Question | Measure |
|---|---|
| Is the format right? | files, records and names that exist; every person ID in both tables |
| How much is covered? | share of credits with an entry, per source |
| Kept together within a source? | pairs of credits with the same ID that are in one entry |
| Kept together across sources? | pairs of IDs from two sources that belong to one Wikidata item, from EERC's stored Wikidata answers. This link is not in the raw files, so the agent cannot copy it |
| Namesakes mixed? | entries with two different IDs of the same kind |
| Entries that do not fit | dates in the record that contradict the entry; credits with a role such as singer before birth |

- Each rate is given per pair and per person; otherwise a few famous names decide it.
- Placeholders such as "Unknown Artist" are left out (`catalogue/data/placeholder_persons.csv`).
- Two IDs of one kind are not always an error, because Discogs itself has duplicates (#354). A judge reads 50 such entries.
- The log shows whether the agent used the IDs, other files or the internet. The report says so.

**2. By a judge** who did not work on the list, another model where possible, against the raw records:

| Sample | Cases | Shown |
|---|---:|---|
| random occurrences | 200 | without the certainty |
| occurrences where the record does not give what identifies the person, such as a surname alone or a pseudonym | 100 | without the certainty |
| disagreements with EERC, across the sources | 100 | without saying which side is whose |

Undecidable counts as wrong. Limits for the 200, from the decision: at most 4 wrong, use; 5 to 11, measure more; 12 or more, do not use. They hold for the kind of result that was drawn. If only the occurrences marked as sure are to be used, those need 200 cases of their own.

**3. Record** in `docs/ai-runs/`: the prompt word for word, what the agent saw besides it, model and version, checksums, the checks with their prompts. The rates go into a comment on #412, the owner's decision on the role of the list into #404.

The scripts stay beside the run on `D:`, as in the pilot. A tested function in EERC follows only if the build is to use the list.

## For the owner to decide

1. The prompt, above all the missing column for the place.
2. The start after the run of #416, without waiting for its evaluation.
3. The run itself. It costs no API money but uses the Claude allowance. The start program stops before extra usage, which might cost money.
