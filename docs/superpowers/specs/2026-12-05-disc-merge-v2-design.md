# Disc merge v2: one disc across copies and sources

Follows [disc merge v1](2026-12-05-disc-merge-design.md), which put the side records of one
physical disc together within DNB and SLUB. v2 puts the *same disc* together when several
copies or sources describe it: the four DNB copies of HMV DA 1488, the Discogs releases of
the same Odeon issue, the BnF record of a disc DNB also holds.

## Intent

A user who opens a disc should see every copy and every source that describes it on one page,
not on 25 pages with the same title. The catalogue's value is the normalisation
(see `.agents/product-marketing.md`): a wrong merge is worse than a missed one, because it
mixes two different couplings and the user can't see it. So the rule is strict and explainable:

> Two discs are the same disc when they carry the **same catalogue number** (within one label
> family) **and both sides agree**. One agreeing side means a different coupling: the discs stay
> separate.

The owner decided (2026-12-05):

- **Same disc = same coupling and same catalogue number.** A coupling issued again under
  another number (Odeon O 4745 / Odeon 281175 / Parlophon R 2372; Columbia 39636 / DO 3490 /
  C 1899) stays as separate discs.
- **The number counts within a label family.** HMV, Electrola and Gramophone DA 1488 is one
  disc (`record_issue.family` = `gramophone`, `catalog_body` = `DA|1488|`).
- **Sides are compared by recording or by matrix.** Recording linking between sources is not
  complete (see findings), so a side also agrees when its matrix key without the label scope
  agrees.
- **No comparable sides, no merge.** Discs with the same number whose sides can't be compared
  (a side without a recording or a parsed matrix) are not merged in v2; the report counts them.
- **Built into the `merge-discs` job** (approach 2 below).

## Findings in the data (local full DB, 2026-12-05, after v1)

- 499,229 discs carry a recording. 38,042 groups (92,485 discs) share both recordings and the
  registered label; 13,590 of these groups differ in catalogue number (reissues, country issues).
- Sample of 1,282 catalogue keys (family + body) found on more than one disc:
  166 groups with the same recordings, 531 with a disc whose sides have no linked recording,
  585 with different recordings.
- "Different recordings" is mostly missing recording linking, not a different disc:
  - Odeon 165049: BnF `KI 1067` (label "Odéon", recording key `generic:odéon|KI|1067|`)
    vs Discogs `KI 1067-2` (label "Odeon", key `lindstrom|KI|1067|`). The accent keeps "Odéon"
    out of the Lindström matrix family.
  - Decca F 43098: DNB `BSWS 560` (key `decca|BSWS|560|`) vs Discogs `Side A    BSWS 551`
    (key `decca|raw:SideABSWS551`, the "Side A" prefix is not stripped).
  - Capitol CL 2665: `generic:capitol (lc 0036)||11848|` vs `generic:capitol records||11848|`.
- The take is already outside the recording key (`KI 1067-2` → `lindstrom|KI|1067|`).
- Real number collisions exist: Columbia `|39750|` (no prefix) is on discs with different
  couplings; Decca `F|43098|` could be one too. Sides protect against these.
- Discogs often has several releases of one disc (Odeon 165049: 6 releases with the same
  recordings); DNB holds several copies (DA 1488: 4 DNB records of HMV alone).
- `disc_candidates` already pairs records of different sources by catalogue key (137,459
  confirmed, 79,190 candidates) but never merges, never pairs within one source, and confirms
  on one weak support such as a similar title.

## Goals

1. Discs with the same catalogue key and agreeing sides become one disc, within one source
   (copies, duplicate Discogs releases) and across sources (DNB, SLUB, BnF, Discogs).
2. Old disc URLs keep working (redirects), as in v1.
3. The merged disc page shows each side once, with the statements of all sources under it.
4. The report shows what was merged and counts what was not, by reason, with examples.

## Non-goals (later passes)

- **"Also issued as"**: linking discs with the same coupling and another number.
- **Side numbers against disc numbers** (SLUB Grammophon `0941016`/`0941017` per side vs DNB
  `15599` for the disc): `record_issue.kind = 'side'` keys take no part in v2.
- **Merging on the number alone** (sides not comparable): counted, not merged.
- **Fixing the matrix normaliser** ("Odéon" family, "Side A" prefix, Capitol label variants).
  It is a recording-linking fix with its own runs; v2 works around it with the scope-free key.
  Recorded as follow-up.
- Changing `disc_candidates`. It stays a scoring list; the report may compare against it.

## Anti-goals

- A merge of two different couplings. Every merge rule must require both sides.
- A merge that can't be explained from the page (the shared number and the matching matrices
  are visible on the merged page).
- Unstable disc ids: re-running the job without data changes moves nothing.

## Constraints

- AGENTS.md "Data runs": runtime estimate from a sample before full runs; pipeline job below
  half of the 6-hour limit; write only changed rows; progress logging; no backfill in migrations.
- v1 runs 866 s on staging (dry run 433 s); v2 reads all four sources plus mentions and recording
  keys, so it must be measured on a sample before the plan's rollout numbers are written.
- Full runs locally and on staging only with the owner's OK; dry run first.
- Hand decisions in `disc_match_decision` override the rule, as in v1.

## Approaches

1. **Merge confirmed `disc_candidate` pairs.** Fastest, but its rule is weaker (one support such
   as a similar title confirms) and same-source duplicates are left out. Rejected: breaks the
   owner's "both sides" rule.
2. **Add the rule to `merge-discs`** (chosen). A second stage groups the v1 result by catalogue
   key and compares sides; union-find, survivor rule, per-batch redirects, decisions, dry run and
   report are reused. One job moves records between discs.
3. **Extend `disc_candidates`** (same-source pairs, "both sides" rule) and let `merge-discs` read
   its result. Two coupled jobs and a longer pipeline for the same outcome.

## Design

### Units

The job first builds the v1 groups as today (side records of DNB and SLUB). A **unit** is a v1
group, or a single record of any source that no v1 group holds (every BnF and Discogs record,
unlinked DNB/SLUB records). Withdrawn records are read, as in v1, so groups stay stable. All four sources are publishable
(2026-12-05), so every merged disc has a public record; a non-publishable source added later
must not form units until this is revisited.

### Keys of a unit

- **Disc keys**: `(coalesce(family, 'label:' || label_id), catalog_body)` of the unit's
  `record_issue` rows with `kind = 'disc'`, `uncertain = false`, `catalog_body` not starting
  with `raw:`, and a family or label id. A unit may have several.
- **Sides**: each mention of the unit's records gives a side. A side's identities are its `recording_id`
  and its **scope-free matrix key**: the recording's `matrix_key` without the part before the
  first `|` (`lindstrom|KI|1067|` → `KI|1067|`). Raw keys (`raw:` after the scope) give no
  matrix identity. Two sides agree when they share either identity.
- Sides that agree **within one unit** count once (several DNB copies of one side, two Discogs
  entries of one recording). A medley side with two recordings counts as two; both copies of the
  disc carry both, so the comparison still holds. (Builder's call, confirmed in review.)
- A side with neither identity is **not comparable**.

### The rule

Two units are joined when they share a disc key and their sides agree completely:
each side of one unit agrees with a side of the other, and the other way round, and each unit has
at least two comparable sides. Then the sides' agreement is the same both ways (the two units
describe the same coupling). The scope-free key is safe here because the shared disc key already
fixes the label family.

Units sharing a disc key that are not joined are counted by reason:

| Reason | Meaning |
|---|---|
| `not_comparable` | one unit has a side without identity, or fewer than two sides |
| `one_side` | exactly one side agrees: another coupling under the same number |
| `different` | no side agrees (number collision or reuse) |
| `side_count` | all sides of one agree but the other has more (e.g. a 6-side Discogs album) |
| `decision` | a hand rejection keeps them apart |
| `several_numbers` | the joined units share no single disc key (see below) |

Join pairs form groups by union-find over units. **A group merges only if one disc key is
common to all its units.** A unit with two numbers (a Discogs release listing "O 4745" and
"281175") could otherwise chain two issues into one disc, which the owner ruled out; such a
group is not merged and is reported under `several_numbers`. A merged group's records go to one
disc. (Builder's call, follows the owner's "same number" rule.)

Hand decisions: a `rejected` decision between any two records of two units keeps those units
apart (the group is reported under `decision` and not merged). A `confirmed` decision across
two units joins them without the rule; `disc_match_decision` means "same disc" in
`disc_candidates` too, and holds no rows yet (2026-12-05), so no old decision changes meaning. As in v1, a rejection inside a v1 group still blocks that
v1 group.

### Survivor and redirects

Unchanged from v1 (`assign_discs`, `_batch_redirects`, `sync_redirects`): a merged group keeps
a disc id that at least two members share and one owns, else the lowest own disc id; records
keep `own_disc_id` so a later rule change or rejection moves them back. Discs are never deleted.

### Pages

- A merged disc holds records of several sources. `record_layout` groups statements into sides by
  recording id, else by raw matrix text; with different recordings for one side (Odéon/Odeon)
  that gives four side blocks. The side key of the page must use the same identities as the rule
  (recording id or scope-free matrix key), so each side is shown once.
- `DiscPage.title` / `joined_titles` join the titles of several per-side records of one source.
  With two DNB copies of one disc there are four DNB records; the title must still read
  "Side A · Side B" once (equal titles are already de-duplicated; the builder checks the order
  and the list/page parity on a merged multi-copy disc).
- The page already lists sources and copies per record; no new section.

### Job and report

`python -m catalogue.jobs merge-discs [--dry-run]`, as in v1 (same workflow input, dry run by
default). The report adds per stage counts: units joined by the v2 rule, groups by source mix
(e.g. `dnb+discogs`), unmerged counts by reason with sampled examples, and the reference cases
below.

### Reference cases (must hold after the run, local data)

| Case | Expected |
|---|---|
| DA 1488 (HMV/Electrola/Gramophone, DNB/BnF/Discogs, recordings 37672 + 38755) | one disc, except copies with key `DAN|1488|` |
| Odeon 165049 (BnF 411308, Discogs 513887 …) | one disc: both records have family `lindstrom`, key `label:3||165049|`; sides agree on the scope-free key `KI|1067|` |
| Decca F 43098 (DNB 179473, Discogs 530924) | stays separate (`different`: the Discogs sides have only raw-keyed recordings, which agree by recording id only); merges once the parser is fixed |
| Columbia `|39750|` (Discogs 467053, 655155) | stays separate (`one_side`) |
| Odeon O 4745 / Odeon 281175 / Parlophon R 2372 | three discs |
| v1 cases (12366→685, 13216 stays, 8017→7233, 9809→9755) | 685 and 13216 unchanged; the pairs on 7233 and 9755 are copies of the pair on 1409 (Battistini Prologo, same side numbers and recordings) and join it |

### Rollout

As v1: branch, PR, local dry run with report (owner's OK), staging dry run, staging real run,
local real run — each run only after the owner's OK and with the sampled runtime estimate.

## Left to the builder

- How the second stage reads units, keys and sides (SQL vs Python split), as long as the runtime
  stays within the constraints and is measured on a sample first.
- Group size limits for pathological keys (a key on hundreds of discs), with a report reason.
- The exact report layout.
