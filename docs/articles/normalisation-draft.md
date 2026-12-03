# Draft: article on normalisation (website)

Status: draft v1, 2026-12-03. General part only; case studies follow once the label and
catalogue-number runs are done. Figures are from the local full import and must be
re-checked before publishing. `[CHECK]` marks a fact or plan the owner should confirm.

Headline options:
- A: **What we change in the data, and what that costs.** Says up front that there is a price.
- B: **One recording, four spellings.** Starts from the problem, concrete.
- C: **How EERC reads its sources.** Plainest, fits a methods page.

---

## What we change in the data, and what that costs

One matrix number appears in three catalogues as `Cc 12009 I`, `CC_12009-1` and
`Cc12009-1`. A person reading these sees one recording. A computer sees three different
strings, and a search for one finds none of the others.

The Deutsche Nationalbibliothek describes a Puccini duet sung by Beniamino Gigli and Maria
Caniglia in about twenty lines of free text, among them "Beniamino Gigli, tenor. Maria
Caniglia, soprano", "Giacosa & Illica, Puccini" and "Sopr. u.Ten. in ital. m. Orch." Six
people are hidden in there, in three languages and with abbreviations from the card
catalogue.

EERC normalises this: it turns many spellings of one thing into one form that a computer
can compare. Normalised data can be searched, counted and cross-referenced across
catalogues that were never built to work together. It also differs from what the sources
wrote. This page explains what we change, what we lose by doing it, and how you can check
our work.

## What gets lost

Every normalisation is a decision about which differences matter. The ones we decide
against disappear from the normalised view. We keep the raw data, but you should know
what the normalised layer leaves out.

**The source's own wording.** On a recording page you see "Gigli, Beniamino · Tenor",
where the DNB card says "Beniamino Gigli, tenor" and Discogs says something else again.
The wording tells you something about who described the disc, when, and for whom: a
librarian following cataloguing rules writes differently from a collector on Discogs. In the normalised view that voice is
replaced by ours. Each statement still links to the source record, where the original
wording is unchanged.

**Detail below the key.** A matrix can have several takes: numbered attempts at the same
recording, sometimes on different days. EERC groups all takes under one matrix, because the
sources contradict each other about takes far more often than about the matrix itself. On
pressings that Discogs lists several times, the take differs between entries in 62 % of
Columbia groups and 72 % of Gramophone groups. The take is kept as its own field, but a
search treats two takes as one recording, although they are two performances. The same
applies to process marks such as Columbia's "W" for the Western Electric process: kept, but
not part of the key.

**Nuance in categories.** Sources name roles in hundreds of ways ("Chanté par", "Sopr.",
"Written By", MARC code `721`). EERC sorts them into eleven categories (vocal,
conductor, composer, lyricist and so on) with a specific term such as "soprano" where one
is recognisable. The original role string stays with each credit, but
filters and counts work on the categories.

**What the model has no place for.** EERC currently has no model of label history: which
company owned Odeon in 1912 and which in 1932 is not in the data. Notes about the
language sung, the accompaniment or the condition of a copy are not yet sorted into fields
`[CHECK: where these notes end up after the DNB parser]`.

**The risk of a wrong merge.** The largest loss is one you would not see. If a rule
wrongly treats two different recordings as one, their sources, persons and digitised copies
merge on one page, and the result looks as authoritative as a correct one. We would rather
miss a match than make a false one. Gramophone's lower-case suffixes in `460g` or `419 bf`
mark the recording engineer, and Fonotipia's prefix marks the disc size; removing them
would make more matches and some of them wrong, so they stay in the key. Where no
researched rule applies, the value is marked uncertain and is not used for automatic
links.

## What we gain

A question that needed days of checking catalogues side by side becomes one search, and
the answer can be counted.

- **Recordings across catalogues.** 45,122 recordings are documented in two or more of
  EERC's four sources (DNB, BnF, SLUB, Discogs), found through normalised matrix numbers.
  `[CHECK: figure as of 2026-12-01]`
- **Persons in free text.** Before the first pass of person normalisation, none of the
  810,511 person lines in the DNB data was linked to a person. Afterwards, 62 % of the
  recordings documented only by the DNB have at least one linked person. In a hand check
  of 394 credits we found no wrong link. `[CHECK: re-count after the staging run]`
- **Numbers you can cite.** "How often was this aria recorded before 1914, and by whom?"
  needs one form per work, per person and per recording. Without normalisation, every
  spelling would count separately.

## How we normalise

**The raw data stays as harvested.** EERC stores every source record as it was delivered
and builds the normalised layer on top. When a rule changes, we rebuild that layer from the
stored records, without touching the sources. Every page links to the source record.

**Rules are code, one field at a time.** Matrix numbers, persons, roles, works, labels and
catalogue numbers each have their own rules. Matrix rules depend on the label, because
companies numbered differently: Gramophone, Lindström (Odeon, Parlophon, Beka), Pathé,
Fonotipia, Columbia and Decca each have their own family of rules.

**Literature says what a part means. The data say whether it identifies a recording.**
Before a matrix rule goes in, we test it on all 1.42 million matrix values. Two tests do
most of the work:

- *Variant test:* when the same disc appears in Discogs several times, which parts of the
  matrix vary between entries? A part that varies while the number stays the same is a
  take or pressing detail, not part of the identity.
- *Title test:* when a rule merges two spellings, do the merged records share their titles
  about as often as records that were spelled the same from the start?

When the literature and the data disagree, the rule is not adopted and the value stays
uncertain. Each rule cites its source, or says "empirical" with the test figures and date.

**Persons get their identity from authority files.** A person in EERC is a person with an
identifier in the GND, ISNI or Wikidata. A name from a source is linked only to a person who
already has such an identity. If no match is certain enough, the name stays unlinked.

**Every link has a status.** A link is *confirmed* (by a rule we trust, or by hand),
a *candidate* (plausible, not yet confirmed), or *rejected*. A hand decision always wins
and survives every re-import. Candidates are shown as candidates.

**Labels and catalogue numbers are next.** Most records that EERC cannot link yet have no
matrix, but they all have a label and a catalogue number. A number alone means little:
`Typic 1099`, compared without the label, matches about 50 different labels. So labels are
normalised first, through a list of known spellings that we curate by hand. One rule we
set ourselves: the same matrices on two different labels are the same recordings on two
different discs. HMV `DB 2747` and French Gramophone `DB 2747` stay two discs.

## What AI does here

We use an AI coding assistant to build the rules, not to decide individual records. It
reads samples, counts patterns across the full data, drafts rules and tests, and runs the
measurements described above. A person reviews every rule before it goes in. The rules then
run as ordinary code: the same input gives the same result, every time, and there is no AI
call in the pipeline that normalises the data. `[CHECK: still true once the work level
uses AI proposals?]`

The acceptance test is hand-checked samples: real records with the result a person
expects. A rule that breaks one of them does not go in.

Coming: AI proposals for single records, for cases no rule covers. They will count as
confirmed only above a published, dated confidence threshold, and stay visible as
candidates below it. `[CHECK: owner confirms this plan for the article]`

## Case studies

*To follow, with real records from the database:*

- Deutsche Grammophon's "½" in matrix numbers: literature says one thing, the data another.
- The Gigli/Caniglia duet: six persons out of twenty lines of DNB text.
- Same matrix, two labels: one recording, two discs.
- Catalogue numbers: `E. G. 1133`, `E.G.1169`, `EG 7945` and `G.C.-3-12140`.
- Sub-labels: is `RCA Victor Red Seal M 1044` the same disc as `RCA Victor M 1044`?

## Check our work

Every recording page shows which source says what, and every link shows its status. The
rules are code; we plan to publish the repository so anyone can read them. `[CHECK: timing
and wording of the open-repo promise]`
