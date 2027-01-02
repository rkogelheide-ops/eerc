# AI lists are an input of the build

- **Date:** 2027-01-02
- **Accepted:** the place, the form and the rules of the lists.
- **Open:** whether and how a build uses each list. That is decided per list, after a test (see "Open decisions").
- **Issues:** #404 (parent), #411 works, #412 persons, #413 recordings; earlier pilot #405

## Decision

1. AI works **between harvest and build**, next to the fetch jobs. It is never called during a build and never writes to the database.
2. Its results are **frozen files with a date**, which the build reads like the GND snapshots.
3. There are three: a list of **works**, a list of **persons and ensembles**, and a **mapping table of recordings**.
4. Every result names the source records it rests on. Raw data are never changed.

```
1  Harvest       raw records of Discogs, DNB, BnF, SBN, SLUB
        |
2  Preparation   fetch jobs: GND, Wikidata        -> snapshots
        |        AI lists: works, persons         -> files with a date
        |        AI mapping: recordings  <- also reads an export of the last build
        |
3  Build         parsers, then recordings, persons, works, discs
```

Parsing is the first step of the build (`docs/pipeline.md`, step A), not a stage of its own.

## Why

- **Part of the open cases needs knowledge of music.** That "Just a Gigolo" is "Schöner Gigolo" stands in no pattern. The last three rules (build 23) did not reduce the wrong works in the sample of #261, 13 of 116. Another part can still be solved by rules (#405, #261, #408).
- **Rules remain better where patterns are fixed,** and they cost nothing to repeat. Matrix numbers stay with the rules.
- **A build must be repeatable.** An AI run is not: the same task gives another result the next time. Freezing its result keeps the build repeatable.

The pilot for the works (#411) is promising, but no proof. In its second stage 89 of 100 links were right and 6 wrong. Much of the gain came from ordinary rules that the agent wrote for itself; its knowledge added translations, parts and larger works.

## Principle: source criticism for every source

AI makes mistakes. So do librarians who copy a title from a label, discographers, databases and our own rules. A statement is neither trusted nor rejected because of who or what made it (principle 7 of the briefing). What counts is that its origin is visible and that its errors are looked for.

Sources err in different ways, and the checks follow from that. A cataloguer mistypes one title. AI can repeat one mistake a hundred times, and an invention of AI looks as convincing as a fact. A cataloguer mostly had the disc at hand; AI only knows the record and what it has learned. That is the reason for the rules below, not a general distrust.

## The three results

| | Works | Persons and ensembles | Recordings |
|---|---|---|---|
| **Made from** | raw records | raw records | export of the last build, with the raw text |
| **Holds** | title, other spellings and languages, authors, larger work | name, other spellings, pseudonyms, dates and identifiers where known | groups of record sides that hold the same recording |
| **Points to** | record sides | credits, with the role | record sides |
| **Form** | list and references | list and references | mapping table |

- **Works and persons start from the raw records,** so that errors of our parsers and rules are not inherited. That also allows a fair comparison with the rules.
- **The role belongs to the reference, not to the person.** Robert Stolz is composer on one record and conductor on another.
- **Recordings start from the database.** Where a usable matrix number exists, the rules already decide. AI is needed for the entries without one (492,412 in build 22), and there cleaned numbers, labels, works and persons help. The raw text is included, so that a parser error can be noticed. This is no independent check of the rules; a small sample from the raw records serves for that.
- **The same recording means the same matrix.** Another take is not another recording, a re-recording is. A group never joins two different usable matrices; if it touches two, it is not used and is reported. Each build checks the groups against its own matrices again.
- **Order:** works, persons, recordings, because recordings profit from both lists.

## Rules for every list

**References**

1. **A reference is `source` and `external_id` exactly as EERC stores them, the place in the raw record, and the unchanged text at that place.** For BnF the ID is the ARK, not field 001. The place is field and occurrence, or for Discogs the index and position of the track. Internal database IDs are never used, and the list does not claim EERC's side letter.
2. **One tested function in EERC maps a place to an entry.** The build reports per source how many references it mapped, could not map or found ambiguous.
3. **A reference counts only while its text is unchanged.** After a new harvest the build ignores and counts the others, and treats their records as new. Until the next version the rules alone handle those.

**Content**

4. **Knowledge of the model is a source like any other.** It is kept apart from what the records say, and shown with its origin and its certainty. It does not have to be confirmed by another source first. Identifiers are the exception, because an invented number can belong to someone else and a look into the authority file settles it: the number must exist, and name and dates, or title and author, must agree.
5. **Each reference has a certainty and its evidence.** A certainty that has not been checked selects nothing.

**Use in the build**

6. **AI is no evidence for other links,** unless a decision allows it for a named step. AI links have their own method, and links derived from them stay recognisable. Steps that use links as evidence name the methods they accept. Today the recording merge (B4) accepts every work link that is not rejected; that has to change before the first AI link enters a build.
7. **No feedback between builds.** The export for the recordings marks everything that rests on AI. A group of recordings may not rest only on a work or person that came from AI.
8. **A decision of the owner comes first.** An AI result never replaces an identifier that the record itself carries; it may report it as doubtful.
9. **AI results are marked as such** in the database and on the website.

**Versions**

10. **A version is never edited.** A new version continues the last one and handles only new, changed or disputed records. A full new run is a new list and is tested like the first.
11. **IDs of entries are assigned by a program,** which compares the new version with the last one by their references and writes redirects for merged entries. They are not derived from title or author. They are never public IDs; those come only from `core.id_registry`. The series starts with the first accepted version. The pilot does not meet this: about half of its entries with ten or more links changed their ID from the first stage to the second.
12. **A version is a folder** with the list, the references, the programs and hand-written judgements behind them, and a manifest: date, checksums and place of the harvests, counts and measured error rates. It is stored like the GND snapshots, in Blob Storage under `ai-lists/<list>/<date>/` with a local copy. A build names the version it uses and stops if it is missing. The harvests behind a version are kept as long as the version is.
13. **Every run is documented in `docs/ai-runs/`,** one file per list and run: date and time, model and its version, tool, every prompt word for word, what the model saw besides the prompts, checksums of the input, and the checks with their own prompts. A result without this record is not used.

**Test**

14. **Someone else checks.** At least 200 random results of the kind to be used are judged against the raw records, freshly drawn for each version, without showing the certainty. Undecidable counts as wrong, and the interval is reported. At most 4 wrong of 200: use; 5 to 11: measure more; 12 or more: do not use (limits of #405). The judge is another model where possible; if not, the report says so.
15. **A random sample is not enough.** In the pilot one wrong alternative title moved over 100 records of "Jealous" to the tango "Jalousie". Each version is also searched by program for entries whose authors do not fit.
16. **Agreement with our rules is no proof.** They were written with the same AI, and both read the same records. Disagreements say more; they are judged without knowing which side is whose.

## What this changes

- **Principle 6 of the briefing** allowed an LLM only to split free text. AI may now also identify works, persons and recordings, under the rules above. Like every source, it is checked.
- **Principle 2 of #404** ("choose, do not recall") is replaced by rule 4.
- **Source criticism for every source** is a new principle of the briefing (7).
- **The public text** says that no AI runs in the pipeline. It changes together with the first build that uses a list.

## Alternatives

| Alternative | Why not |
|---|---|
| Ask AI during the build | not repeatable, slow, and a build would depend on a service |
| AI judges prepared groups through the API (#405) | cheap (about $11 for the 40,086 groups of equal titles), and 3 of 168 matches were undecidable or wrong; but it inherited the mixed works of our rules and left two thirds of the groups open |
| Rules only | leaves the cases that need knowledge of music |
| AI list instead of all rules | not shown to be better; gives up what the rules do well |
| Everything from the database | inherits the errors that the lists are meant to find |

## Open decisions

All in #404, unless another issue is named:

- **The role of each list.** It leads and the rules fill the gaps; it fills the gaps of the rules; it only points to doubtful cases; or EERC takes over only the agent's rules and hand-written titles (about 2,700 works and parts), which are small enough to review and keep everything else as it is. The role also settles who wins when AI and a rule disagree. Two systems side by side cost twice the care, so a list without a clear role is dropped.
- **The comparison that decides it.** The 120 recordings of #261 serve for a first look. They are few, and the rules were tuned on them, so the decision needs a fresh sample. It asks for both sides the same question: does the entry name the right piece and the right author?
- **How the works meet the GND works and the present local works,** including their public IDs.
- **How a recording without a matrix is stored** (#413). Today `recording.matrix_key` is required.
