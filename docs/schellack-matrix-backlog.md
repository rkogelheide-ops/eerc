# Backlog: improvements to `normalize_matrix`

Collected 2026-11-30 from two analyses that are not yet reflected in
`schellack/matrix.py`:
- shape analysis of all 1.42M matrix values per label:
  `D:\schellack-daten\matrix_patterns_report.md`
- literature research with citations:
  `D:\schellack-daten\reports\Matrizennummern Schellack nach Label.md`
  (rules resting only on GHT/Lotz material are marked "access to be verified, do
  not publish"; confirm them in a browser before citing publicly)

Work rule for every item: test first with real values, then measure on all 1.42M
values before and after (share parsed, share uncertain, and **no new key
collisions** between recordings whose titles differ). Each rule in code cites its
source in a comment. This is a separate task from the data model implementation;
raising `normalizer_version` triggers re-normalisation (data model design section 8).

**Done 2026-11-30 (commit 5e7bf4d, `NORMALIZER_VERSION = "2"`): items 1–6.** Effect on
all 1.42M values: parsed by a researched rule 376,495 → 471,362; unparsed 496,178 →
355,974; multi-source keys 48,657 → 61,288; share of multi-source keys without a
shared title word 8.1 % → 7.1 % (manual sample: most are translations or typos, a few
are source errors that the linking title check turns into candidates). Measurement
scripts: `D:\schellack-daten\scripts\measure_normalizer.py`, `check_new_rules.py`.
Items 7–16 remain open.

**Done 2026-11-30 (`NORMALIZER_VERSION = "3"`): Decca UK part of item 12.** New family
`decca`; the UK 78rpm series from Stuart's *Decca Classical* (MA/MB … MRA/MRB, see
`DECCA_SERIES` in `schellack/matrix.py`) are no longer uncertain and get a size hint
where Stuart states one. All other Decca values (US Decca `DLA`, plain numbers, `W`,
`L`, `DRX`, LP era) stay uncertain. Effect on all 1.42M values: ok 471,362 → 491,128;
multi-source keys without a shared title word unchanged (4,338); among Decca keys
found in several sources 129 of 2,422 (5.3 %) share no title word, all already
present in v2. Open for Decca: US Decca series, German Decca, `DRX`.

## Local primary sources (added 2026-11-30)

Copies under `D:\schellack-daten\literatur\` (not in the repo; several are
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

## Run-out parts that are not the matrix (mostly Discogs)

7. Columbia US `140984 1-D-17`, `49498 3-C-19`: matrix, take, mother letter,
   stamper number; keep only matrix + take. Do not convert letter O to zero there.
8. Stamper letters: HMV/EMI key GRAMOPHLTD (G=1 … D=10), Decca key BUCKINGHAM
   (B=1 … M=10); Roman stamper numerals after a catalogue number (early Gramophone).
9. Lindström process markers in front of the series: W (Western Electric, 1926+),
   £ (Lindström system), £W, P (from Sept 1933): `PBe 11585` = process P + series Be.
   Keep as attribute, not as part of the series prefix.
10. Telefunken "-U" (dubbing), Homocord date codes (`A15B` = 15 Jan 1924), DG
    mastering dates: not matrix.

## Take tokens per family (store raw token, map per family)

11. Odeon/Lindström: "-1" = take 1; "-0" dubbing, "-00" montage, "-O/-OL/-OP"
    1932–33 overdubs. Vox: plain number = take 1, "-1" = take 2. Telefunken: plain =
    take 1, "-I" = take 2, "-II" = take 3. HMV electrical: "-1" or Roman numeral =
    take. Brunswick before April 1928 and early Gramophone: no take token (each
    take had its own number). Gennett: no letter = first take, A, B … later takes.

## New families worth adding (by volume without rules)

12. Decca (89k values), Victor/RCA (47k), Polydor/DG (see 1–2), Telefunken (28k),
    Brunswick (27k), Capitol, Homocord, Kristall, Okeh, Regal (parse Regal by its
    matrix family: Columbia or Victor forms).

## Open questions (check before changing behaviour)

13. Lindström `xBe` and `Be`: one series per Englund/Lotz (x = size). Merging them
    in the key could be right or could merge different recordings; verify on data.
14. HMV `OA.037632`: letter O for zero (0A = 10", Victor USA location)? Verify with
    titles before normalising O→0.
15. Columbia UK: the same recording may exist as WAX and CAX; keep them distinct.
16. Gramophone acoustic suffix letters are recordist + size codes (a/b/c Fred
    Gaisberg, g/h/i Darby, x/y/z Clarke, …); case is meaningful. Could fill
    `size_hint` and an engineer attribute; not needed for matching.
