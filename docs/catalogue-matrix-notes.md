# Notes: improvements to `normalize_matrix`

Research notes, evidence and decisions for `catalogue/matrix.py`. Open work is tracked
in GitHub issues with the label `area: matrix` (#54–#60), not here.

Collected 2026-11-30 from two analyses:
- shape analysis of all 1.42M matrix values per label:
  `D:\catalogue-data\matrix_patterns_report.md`
- literature research with citations:
  `D:\catalogue-data\reports\Matrizennummern Schellack nach Label.md`
  (rules resting only on GHT/Lotz material are marked "access to be verified, do
  not publish"; confirm them in a browser before citing publicly)

Work rule for every item: test first with real values, then measure on all 1.42M
values before and after (share parsed, share uncertain, and **no new key
collisions** between recordings whose titles differ). Each rule in code cites its
source in a comment. This is a separate task from the data model implementation;
raising `normalizer_version` triggers re-normalisation (data model design section 8).

**Evidence rule (from 2026-11-30):** literature says what a part *means*, the data
say whether it *identifies* a recording. Before a rule goes in, and to settle open
questions, run `D:\catalogue-data\scripts\matrix_evidence.py` (report:
`D:\catalogue-data\reports\matrix_evidence.md`):
- *rank*: unparsed values by scope and shape, with share of all unparsed. Work
  from the top; research literature only for large patterns.
- *variant test*: Discogs v2, same label + catalogue number + side, several
  spellings (each distinct value once). A part that varies while the number stays
  is take/stamper/pressing, not identity.
- *title test*: merge two spellings of one number and compare titles with a
  baseline of identical spellings (plus a negative control).

Rules without literature are allowed when the tests are clear; the code comment
says "empirical" and gives n, agreement, baseline, date and script. Where
literature and data conflict, the rule is not adopted, the conflict is documented
here and the value stays uncertain.

## Evidence review 2026-11-30 (normalize_matrix v5)

Unparsed values (v4): 354,927 of 1.42M. By scope: Gramophone 16.1 %, Columbia
14.1 %, Decca 6.1 %, Lindström 5.8 %, Victor 4.7 %, RCA Victor 4.2 %, Capitol 3.4 %,
Philips 3.3 %, Polydor 2.6 %, Brunswick 2.1 % (top 10 = 62 %). The shapes are
fragmented: the 60 largest scope/shape patterns cover only 19.5 % of unparsed
values. Largest single patterns: Gramophone `9-9` (`30-793`, 2.0 %), RCA Victor
`9-9-A` (`11-9957-A`, 0.9 %), Columbia US `Ⓦ9 9-A-9` (`Ⓦ140984 1-D-17`, 0.8 %),
Gramophone `A9-A-9` (`D5-VB-1034`, 0.7 %), Decca `A9A9A` (`WL5953T12A`, 0.7 %).

| Item | Data | Literature | Decision |
|---|---|---|---|
| 2 DG "½" | Title test: 163 keys, agree 65.0 % (baseline 92.3 %). Same-title cases (Euryanthe, Regenlied) next to clearly different ones (`1554 ½ BM` Moldau vs `1554 BM` Zauberflöte). | Bauschke/Lotz: issued take; Lehmann League: second take. Both imply one matrix. | **Conflict → not adopted (v5).** "½" stays in the number, value uncertain. 6,306 DG values ok → uncertain. |
| 7 Columbia US `1-D-17` | Rank: Columbia `Ⓦ9 9-A-9`, `9 9-A-9`, `9-A-9 9`, `9-A-9  9` together ≈ 6,000 values (1.7 % of unparsed). Not yet tested. | Matrix, take, mother letter, stamper (report). | **Next** by volume: parse matrix + take, test the rest with the variant test. #54 |
| 8 Stamper letters | Variant test: Gramophone suffix varies in 28 % of stable groups, mostly `''`/`T` (`AMP.3056` / `AMP.3056 T 1`, 735) and `''`/`IBTR` (99). | GRAMOPHLTD / BUCKINGHAM keys (report). | Open: title-test `T`, `IBTR`, `IP` before removing them from the key. #55 |
| 9 Lindström signs | — | Englund, LMF. | **Done (v4)** for £, Ⓛ, Ⓟ and W/P before x or Be/Bo; plain `L` (`L-CE`, 1,226) stays open (#56). |
| 10 Telefunken `-U`, Homocord dates | Telefunken `9 9` (`20 392`) 686 unparsed. | Report. | Open, small volume. #57 |
| 11 Take tokens | Variant test: the take varies on one pressing in 62 % (Columbia), 72 % (Gramophone), 30 % (Lindström), 99 % (Paramount) of stable groups; mostly missing vs `1`/`I`/`2`. Confirms: take is not identity. | Per family (report). | Design confirmed (take not in key). Lindström `-0`/`-00` done (v4); US Decca letter as take (v5, empirical). |
| 12 New families | Decca UK done (v3). Decca outside UK: W missing 797 keys, 98.7 % (baseline 96.9 %); one trailing letter 5,793 keys, 99.3 % (baseline 97.6 %). | Stuart (UK); DAHR snippet only for US Decca. | **v5, empirical:** Decca `W`/`WL` → process W; outside the UK series one trailing letter = take. Values stay uncertain (meaning not researched). Victor/RCA (8.9 % of unparsed) next (#58). |
| 13 `xBe`/`Be` | Title test: 3,200 keys, 98.2 % (baseline 89.4 %). | LMF, GHT-O, Zwarg lists. | **Done (v4).** |
| 14 HMV `OA`/`0A` | Title test: 452 keys, 96.7 % (baseline 93.1 %). | 0 = size digit (WIT, DAHR). | **Done (v5):** leading O before a letter → 0. |
| 15 Columbia WAX/CAX | Title test: 46 keys, 58.7 %; control (W vs C, shifted numbers) 28.8 %. But W missing vs W present: 3,967 keys, 96.9 % (baseline 90.5 %); variant test `L`/`WL` ×65, `''`/`W` ×161. | W = Western Electric, C = Columbia's own process. | **Done (v5):** W → process attribute (`WL 2508` = `L 2508`); W vs C stay distinct. |
| 16 Gramophone suffix letters | Not tested (acoustic lower-case suffixes rarely vary in Discogs groups). | Recordist + size codes. | Keep in key; no change. |

Result v4 → v5 on all values: distinct keys 702,936 → 692,140; multi-source keys
without a shared title word 4,347 → 4,333.

**Done 2026-11-30 (commit 5e7bf4d, `NORMALIZER_VERSION = "2"`): items 1–6.** Effect on
all 1.42M values: parsed by a researched rule 376,495 → 471,362; unparsed 496,178 →
355,974; multi-source keys 48,657 → 61,288; share of multi-source keys without a
shared title word 8.1 % → 7.1 % (manual sample: most are translations or typos, a few
are source errors that the linking title check turns into candidates). Measurement
scripts: `D:\catalogue-data\scripts\measure_normalizer.py`, `check_new_rules.py`.
Items 7–16: see the evidence review above and the issues it links.

**Done 2026-11-30 (`NORMALIZER_VERSION = "3"`): Decca UK part of item 12.** New family
`decca`; the UK 78rpm series from Stuart's *Decca Classical* (MA/MB … MRA/MRB, see
`DECCA_SERIES` in `catalogue/matrix.py`) are no longer uncertain and get a size hint
where Stuart states one. All other Decca values (US Decca `DLA`, plain numbers, `W`,
`L`, `DRX`, LP era) stay uncertain. Effect on all 1.42M values: ok 471,362 → 491,128;
multi-source keys without a shared title word unchanged (4,338); among Decca keys
found in several sources 129 of 2,422 (5.3 %) share no title word, all already
present in v2. Open for Decca: US Decca series, German Decca, `DRX` (#59).

**Done 2026-11-30 (`NORMALIZER_VERSION = "4"`): item 13 and the Odeon part of items 9
and 11.**
- 13: the Odeon size code `x`/`xx`/`xxx` is no longer part of the key (`xBe 377` =
  `Be 377`, `xxB` = `B`). Evidence: LMF (xBe 1–3994 continues as Be 3995), GHT-O, and
  Zwarg's GHT lists, where no number of the A, B, Be, Bo or P series occurs with two
  different x forms. Series letters stay distinct (`Be` ≠ `B`).
- 9: process signs go into the new field `MatrixKey.process`, not the key: `£`, `£W`,
  `Ⓛ` (= £), `Ⓟ` (= P), and the letters W/P only directly before a size `x` or the
  Berlin series `Be`/`Bo`. Plain `L`, `Po`, `Wo`, `Pho`, `Lb` stay untouched (London,
  Paris and other location series).
- 11 (Lindström): take tokens `-0` (dubbing) and `-00` (montage) give no take number;
  the token stays in `take_raw`.

Effect: Lindström failures 21,663 → 20,616; distinct keys 705,675 → 702,936; 3,207
keys now merge several prefix spellings, titles agree in 3,133, disagree in 55 (1.7 %:
translations, swapped sides, and source errors; spot checks against Zwarg, e.g.
`xxB 5779`, `xxB 5586`, `Be 8296`, all confirmed the merged reading). Multi-source keys
without a shared title word 4,338 → 4,347. Still open in 9/11: the ambiguous `L` sign
(`L-CE`, `L-E`), Vox and Telefunken take conventions, `-O/-OL/-OP` overdub suffixes (#56).

## Local primary sources (added 2026-11-30)

Copies under `D:\catalogue-data\literatur\` (not in the repo; several are
"research purposes only", so use them to derive and test rules, do not republish).

| Source | Path | Helps with |
|---|---|---|
| Christian Zwarg for GHT Wien: Odeon matrix lists (`odmxBe…`, `odmxBo…`, `odmxP…`, `odmxPh…`, `odmxA/B`; folder is named "Fonotipia" but holds Odeon) | `server-dissertation\Fonotipia\` | 9 (Lindström process markers), 11 (Odeon take tokens), 13 (lists keep `xBe 1–249` "Berlin: Jumbola" apart from the `Be` series) |
| Zwarg/GHT: Parlophon matrix lists (`2-250` …) | `server-dissertation\Parlophon\` | 9, 11; Parlophon series forms such as `2-250` |
| Zwarg/GHT: Beka block numbering | `server-dissertation\Beka\` | Lindström family, Beka number forms |
| Zwarg/GHT: Vox catalogue lists with masters (`master 11 B`) | `server-dissertation\Vox\` | 11 (Vox take convention), 12 (Vox family) |
| Zwarg: Odeon incl. Fonotipia spreadsheet | `server-dissertation\odeon inkl. fonotipia (christian zwarg).xls` | test values for Lindström/Fonotipia rules |
| Robert Johannesson, 78opera.com artist discographies A–Z | `server-dissertation\ROBERT JOHANNESSON\` | real spellings with takes across many labels (e.g. HMV `0CS1386-1`, Felix `FX165-2D`); 8, 11, 14 |
| Philip Stuart, *Decca Classical 1929–2009* (text PDF), chapter "MATRIX NUMBERS" | `stuart\DeccaComplete.pdf` | 12 (Decca): MA/MB 12"/10"; FMA/FMB export from Oct 1929; G replaces M from Sept 1930 (to GB7730, Mar 1936); KA/KB mobile unit 1931–33; TA/TB 1001–3663; Crystalate/Rex F500–2243 continued as R/DR (10") and AR (12") from 1937 to DR26636 (1959); FA/FB, SA/SB France 1930; ARS, SAR, IAR, HAR, FAR, VAR, CAR (12") and SDR, FDR (10") post-war; MRY/MRZ 1948, MRA/MRB 1949–54 (Rosengarten); `X` before matrix from 1959 = licensed recording |
| Philip Stuart, LSO and ASMF discographies (text PDFs) | `stuart\LSO.pdf`, `stuart\ASMF.pdf` | a few HMV/Columbia/Decca 78 matrices as test values; mostly LP era |
| Clough & Cuming, *WERM* vol. 1 and supplements 2–3 (image scans, CHARM) | `charm\WERM1.pdf`, `charm\WERMThirdSupplement.pdf`, `charm\WERMSecondSupplement.pdf` | label abbreviations and dating; few matrix numbers |
| Gray & Gibson, *Bibliography of Discographies* vols. 1–2 (image scans) | `charm\GrayBib1.pdf`, `charm\GrayBib2.pdf` | finding further label/artist matrix lists |

Not useful for matrix rules: `Gramophones.pdf` (Wilson, playback technology),
`Weberndiscog.xls` (no matrix column), `METSProfile.zip` (METS/MIX schemas).

## Bugs in the current code (fixed in v2)

1. **Deutsche Grammophon after 1917 is mapped to the Gramophone family.**
   `matrix_family` matches "grammophon"; DG separated from the Gramophone Company
   in 1917 and numbered differently afterwards (engineer letter series + studio
   digit). About 22k DNB values (label "Grammophon"), plus Polydor. Needs its own
   family; the label alone may not tell the era (pre-1917 "Grammophon" discs are
   Gramophone Co.), so the value shape has to decide.
2. **"½" / "1/2" means different things per family.** Gramophone Co.: an extra
   matrix between two numbers (keep as part of the number). DG/Polydor 1930s
   (e.g. `886 1/2 GS 8`): a take marker (issued take per Bauschke/Lotz; a second
   take per the Lehmann League; conflict). Today the DG form becomes number "886½".
3. **Pathé "+digit" is read as a take** (`53105GR+2` → take 2). No source supports
   that; keep "+" and the digits raw and uninterpreted.

## Spelling variants to accept (large volume)

4. Dot as separator: `WLX.487`, `2EA.15889`, `OA.037632`, `Be.8008` (the Lotz/
   Englund dot is sorting padding). Roughly 30k+ values at Columbia, HMV, Odeon,
   Decca alone.
5. Brackets: `(CL 8287)`, `(Be 7669)`, cataloguer brackets `[WB 1635]` (bracketed
   values: parse, but mark uncertain).
6. Marks to strip before parsing: Columbia circled W `Ⓦ`, triangle/Δ, "Made in
   Germany", "AUSTRIA", italic "CO" copy mark (as plain "CO" in data).

## Run-out parts that are not the matrix (mostly Discogs; #54, #55, #57)

7. Columbia US `140984 1-D-17`, `49498 3-C-19`: matrix, take, mother letter,
   stamper number; keep only matrix + take. Do not convert letter O to zero there.
8. Stamper letters: HMV/EMI key GRAMOPHLTD (G=1 … D=10), Decca key BUCKINGHAM
   (B=1 … M=10); Roman stamper numerals after a catalogue number (early Gramophone).
9. Lindström process markers in front of the series: W (Western Electric, 1926+),
   £ (Lindström system), £W, P (from Sept 1933): `PBe 11585` = process P + series Be.
   Keep as attribute, not as part of the series prefix.
10. Telefunken "-U" (dubbing), Homocord date codes (`A15B` = 15 Jan 1924), DG
    mastering dates: not matrix.

## Take tokens per family (store raw token, map per family; #56)

11. Odeon/Lindström: "-1" = take 1; "-0" dubbing, "-00" montage, "-O/-OL/-OP"
    1932–33 overdubs. Vox: plain number = take 1, "-1" = take 2. Telefunken: plain =
    take 1, "-I" = take 2, "-II" = take 3. HMV electrical: "-1" or Roman numeral =
    take. Brunswick before April 1928 and early Gramophone: no take token (each
    take had its own number). Gennett: no letter = first take, A, B … later takes.

## New families worth adding (by volume without rules; #58, #59)

12. Decca (89k values), Victor/RCA (47k), Polydor/DG (see 1–2), Telefunken (28k),
    Brunswick (27k), Capitol, Homocord, Kristall, Okeh, Regal (parse Regal by its
    matrix family: Columbia or Victor forms).

## Questions checked before changing behaviour (13–15 settled in v4/v5, see above)

13. Lindström `xBe` and `Be`: one series per Englund/Lotz (x = size). Merging them
    in the key could be right or could merge different recordings; verify on data.
14. HMV `OA.037632`: letter O for zero (0A = 10", Victor USA location)? Verify with
    titles before normalising O→0.
15. Columbia UK: the same recording may exist as WAX and CAX; keep them distinct.
16. Gramophone acoustic suffix letters are recordist + size codes (a/b/c Fred
    Gaisberg, g/h/i Darby, x/y/z Clarke, …); case is meaningful. Could fill
    `size_hint` and an engineer attribute; not needed for matching.

## Context rules (issue #104, normaliser version 6)

`catalogue/matrix_keys.py` (`derive_key`) adds three rules that need the record's context
(design: `docs/superpowers/specs/2026-12-12-matrix-keys-design.md`):

- **Own catalogue number.** A value that is the record's catalogue number (letters and
  digits compared, case and punctuation ignored), optionally followed by a side token, is
  not a matrix: `3196-B` on Brunswick 3196, `(52063)` on 52063, `7-52002` on
  `G.C.-7-52002` (series letters printed only on the label). A side letter may be glued
  (`3196B`), a side digit only after a separator (`87044. 1`), because a glued digit
  continues the number. Catalogue numbers with fewer than 3 digits never count. The next
  value of the side is used instead; without one the mention gets no recording.
- **Scope from the label registry.** The key's namespace comes from `labels.csv`: a label
  with a matrix family uses the family; a label without one uses `label:<id>` (a sub-label
  its parent's id); a label unknown to the registry `generic:<cleaned name>`; a placeholder
  or empty label keeps `generic:<raw text>`. The normaliser version includes the
  registry digest, so a `labels.csv` change re-keys all mentions.
- **Combined values.** Only when the whole value does not parse: a leading `Side A:`, `Side A - ` or `side B ` before a digit (not `Side A5941`: the
  letter may be the matrix prefix),
  the marks `▽ ✲ * ~ ☆ △ ▲ Δ`, `Made in <country>` and `Mechan. Copt. <year>` are
  removed, then tokens that are the catalogue number. If nothing was removed, the value
  is not combined and keeps its raw key (`T. M 52462`). The rest is parsed as a whole
  (`7903 ½ GR 8`, DG); else, if exactly one token with digits is left: a bare number
  together with the letters-only tokens right before it, which may be its prefix
  (`A 8346`; if that does not parse, the value stays raw), or a token with its own
  letters alone (`A8346` after the engineer mark `GT`). Letters after the number that
  would change the key (`A 8346 AG`, `1630 b`: mark or suffix?) keep the value raw; with
  several numbers only a reading of the whole rest counts. The matrix needs at least
  3 digits. The key is marked uncertain. Examples: `7-52002 GT A8346` →
  `gramophone|A|8346|`; `16493B 9956` (Starr 16493) → `9956`. Values with two or more
  numbers left (`A8346 87044`, `Side A: 7-*52002P A8346 2S8`) keep their raw key.

## Matrix series across labels (normaliser version 7; issue #104)

Design: `docs/superpowers/specs/2026-12-12-matrix-series-design.md`. The spec's "Findings"
hold the numbers behind this section (local database after the matrix-key rules of
version 6, 2026-12-12). Matrix keys are `scope|prefix|number|suffix`; the same
`prefix|number|suffix` in two scopes is either one recording catalogued under two labels
or two numbers that only coincide.

### Rules in the key derivation

- **Lindström shape on any label.** `LINDSTROM_SHAPE` in `catalogue/matrix.py`: optional
  process sign, the size code `x`/`xx`/`xxx`, series `A`, `B`, `Be` or `Bo` (not followed
  by another letter, so Fonotipia `xPh` and `xBa` stay out), then a digit. A value of this
  shape on a label outside the Lindström family (also a placeholder label) is read with
  the Lindström rules in the scope `lindstrom` and marked uncertain, so a person checks it.
  The size code is what makes the shape safe: Decca and others print plain `B 6993`,
  which stays in its label's scope.
  Measured on the local database on 2026-12-12 (script
  `D:\catalogue-data\reference\issue-104\part-a\shape`): 648 mentions on 36 labels, 202 of
  them join an existing Lindström recording, and the titles agree in 182 of 202 (90 %).
  The control, the same labels at number + 1, agrees in 46 of 131 (35 %), so the shape is
  a real signal. Most disagreements are on Jumbo-Record (registry id 89, LC 0401) and
  Jumbola-Record (id 159, LC 0402); Zwarg's lists keep `xBe 1-249` ("Berlin: Jumbola")
  apart from the `Be` series (see "Local primary sources"). **Exception (owner decision
  2026-12-12):** the shape rule does not apply to these two labels; their values keep the
  scope `label:<id>`. The ids are `LINDSTROM_SHAPE_EXCLUDED_LABEL_IDS` in
  `catalogue/matrix_keys.py` (there are no sub-labels of them in `labels.csv`).
- **Take plus dubbing mark.** `LINDSTROM_TAKE_DUB`: `XXB 6993-4-0` is matrix `XXB 6993`,
  take 4, dubbing mark `0`; `-00` is a montage (Englund); the letter `O` stands for the
  zero (`XXB6995-3-O`). Only a take of 1-99 counts, so `-0-0` stays unparsed. The take is
  not part of the key; the mark goes into `take_raw`. Before this rule `XXB 6993-4-0`
  had a raw key of its own.
- **Side prefix.** `SIDE_PREFIX` in `catalogue/matrix_keys.py` removes a leading
  `Side A:`, `Side A - ` or `side B ` before a digit from a combined value (closes #60).
  `Side A5941` stays, since the letter may be the matrix prefix.

### Merging across scopes on evidence

46,332 pairs of recordings share a key without the scope (prefix not empty) in two
different scopes. Their mentions agree to very different degrees, per scope pair: decca /
Brunswick 96 % similar title (1,353 pairs), Gloria / lindstrom 96 % (859), gramophone /
Victor 93 % (416), columbia / lindstrom 57 % (898), columbia / decca 34 % (402),
decca / Amiga 1 % (305); over all pairs 52 % similar title, 40 % shared person, 33 %
shared work. A rule "these two labels share matrices" would therefore merge wrongly
(columbia / lindstrom holds real shared recordings next to coincidences), so the job
decides per pair (`catalogue/recording_evidence.py`, stage B4 in `rebuild/stage_b_merges.py`).

Evidence comes only from source facts of the mentions of each key, never from the merged
recording. Person links made by `recording_context` (derived from the other mentions of
the same recording) do not count; performer evidence needs the methods `authority` or
`unique_name` and a performer role. Classes:

| Class | Condition | Effect |
|---|---|---|
| strong | similar title (`TITLE_THRESHOLD`) and a shared performer or a shared work | merged |
| weak | a similar title alone, or a shared performer and work without a similar title | listed in the report, not merged |
| none | anything else, for example a shared performer alone | no relation |

A shared person alone is not enough. Control: the same scope pairs with the number
shifted by one (n against n+1, 3,000 pairs) show a similar title in 19 % and a shared
person in 44 %; neighbouring matrices are often the same session and artist. Title and
work carry the signal.

Anti-loop rule: evidence is computed on the mentions of each key (`own_recording_id`
remembers the key a mention came from), not on a recording that is already merged, and
derived facts never count. One wrong merge therefore cannot supply the performer that
makes the next merge look strong. Strong pairs are united into groups; a group spanning
more than `MAX_GROUP_SCOPES` (4) scopes is held back. Two scopes of one family
(`gramophone`, `gramophone/zonophone`) never pair, and a group with two members of one
family (joined through a third label) is held back too, so a split rule is not undone by
evidence.

### Storage and runs

`recording_link (from_id, into_id, origin, evidence)` says which recording is merged into
which (`origin` `evidence` from the job, `decision` reserved for hand decisions, which
the job never touches). The merged-away recording row stays, so undoing a merge gives
the key its old id and URL back. `merge-recordings` computes the desired links from the
current data and writes only the difference; a repeat run writes nothing.
`renormalize` takes apart the links whose mentions it re-keys, so **run
`merge-recordings` after every `renormalize`** (`docs/operations.md`). The job only
counts weak pairs; the read-only report `python -m catalogue.merge_recordings_report --out DIR`
lists weak pairs, a seeded sample of strong ones and keys with conflicting mentions.

### Not in this version

Hand review of weak pairs (#128), carrying facts over between mentions of one recording
(#129), keys without a prefix (#130), Gramophone and Columbia catalogue-number shapes
that look like matrices (#131) and the meaning of `H.1` after a Lindström matrix (#132)
are separate issues.

## Gramophone family keys (normaliser version 8; #131, #186)

Measured on the key dump of build 14 (`python -m rebuild keys-dump`, Gramophone family), with the
cross-references posted in #186. Spec: `docs/superpowers/specs/2026-12-20-keys-gramophone-design.md`.

- **Catalogue-number shapes are not matrices.** A Gramophone-family value of the whole shape
  "optional `GC`, a 1–2 digit category, a hyphen, 4–6 digits" (`4-32247`, `32-1235`,
  `G.C.-9-13979`) names a disc or a side, also when it is not the record's own number. Of
  12,349 such values in matrix fields, 1,097 one-digit-category values and 190 two-digit ones
  appear in another record's catalogue field, with the same title in 86 % and 82 %. A Discogs
  run-out `32-1232 / Cc 18857` sets the number beside the real matrix. `derive_key` skips them
  like the record's own catalogue number (next variant, else no recording), `split_combined`
  drops them as tokens, and the import keeps them as catalogue numbers of kind `matrix_field`.
  A matrix with a take (`12849-3`) has its long number first and never has this shape.
- **Take followed by `A`.** `Cc 12849-IIIA`, `OEA 18196-1A`: the take is the take, `take_raw`
  keeps the letter. Before, these were suffixes (`IIIA`) or raw keys (2,716 values).
- **Zonophone stays in the `gramophone` scope** (#142): Zonophone/other-Gramophone keys agree in
  title in 77.8 % of 2,116 pairs, more than keys of two other Gramophone labels (75.5 %).
