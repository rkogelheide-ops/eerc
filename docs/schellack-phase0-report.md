# Shellac catalogue: Phase 0 feasibility report

Date: 2026-11-29. Goal (see `BRIEFING_schellack-katalog.md`, section 9): do open
sources contain label and matrix numbers, so that matrix-based matching works?

**Result: Go.** Two large open sources carry matrix numbers for about 90 % of their
records, under CC0 metadata licences.

## Coverage per source

| Source | Access | Shellac records | Matrix no. | Label | Catalogue no. | Audio | Metadata licence |
|---|---|---|---|---|---|---|---|
| SLUB "Archiv der Stimmen" via DDB | DDB API v2, no key | ~14,100 | 94–98 % | 91–94 % | 43–56 % | 100 % linked (MP3) | CC0 |
| DNB (original disc records) | DNB SRU, no key | not counted yet; digitisation ongoing in 2026 | 90 % (36/40) | yes (MARC 028 ind1=3, with label code) | yes | via linked reproduction record | CC0 |
| Internet Culturale (Italy) via Europeana | Europeana API (key) | ~16,700 "78 rpm" (incl. some CD reissues) | ~16 %, free text only ("1755b matrix") | partly | partly | yes | Europeana metadata: CC0 |
| National Library of Latvia via Europeana | Europeana API | ~2,070 | none seen | publisher | – | yes | CC0 |
| Österreichische Mediathek via Europeana | Europeana API | ~450 | none seen | – | – | yes | CC0 |

Samples: SLUB 2 × 250 records (offsets 500 and 7,000), DNB 40 original records,
Europeana 100 search results + 3 full records per provider.

## Findings

- **SLUB**: matrix, label and catalogue number are in the record as labelled strings,
  e.g. `65628 RA (Matrizennummer)`, `Disque Pathé (Label)`, `1 P 112 (Katalognummer)`.
  Audio rights are "In Copyright": link only, never copy (briefing principle 3).
  Recording year in only ~17 % of index records; GND IDs not in the search index
  (full LIDO records not checked yet).
- **DNB**: SRU search for "78 UpM" returns the *digital reproduction* records; field
  776 `$w` points to the original disc record, which has the matrix in MARC
  `028` with first indicator `1`. Spelling differs from SLUB (`665brII`,
  `115 1/2 bs`, `11611/2BTVI`).
- **Europeana**: the SLUB data appears there too (duplicate of the DDB route).
  Only Internet Culturale has matrix numbers, inside free-text descriptions.
- **Label names are inconsistent** (`Schallplatte "Grammophon"`, `Grammophon`,
  `Deutsche Grammophon Gesellschaft`, ...): labels need normalising as well.
- **CHARM** (now `charm.rhul.ac.uk`) is protected by Anubis against automated access.
  Not to be bypassed; manual lookups or a requested export only.

## Matrix normalisation: first run on real data

`schellack/matrix.py` was run over all 559 matrix values from the SLUB and DNB
samples: 362 parsed by a researched rule, 171 parsed but flagged uncertain (mostly
labels without rules yet: Homokord, Polydor, Vox, Telefunken, ...), 26 not parsed
(raw value kept, flagged). Unparsed patterns to research:

- cataloguer brackets: `[WB 1635]`, `[c 6034]`, `[...]597`
- dot separator (Decca): `IAR.353`, `VAR.119`
- hyphenated take plus extra code: `XXB 6577-II H.6`, `15438-1 Z`, `50589-1-1`
- Deutsche Grammophon electrical era: `4765 2 GN`, `1183 2 GS 9`, `2337 2 GE 5`
- Gramophone with location code: `936 x-Bi-2 z`, `2443 B-N-27`
- HMV overseas prefixes: `EO-RC 364-1 A`, `CR 1471 I A`
- Soviet: `8068/3 G-1942`

## Step A: SLUB/DNB overlap (2026-11-29)

Data: all SLUB shellac records via DDB (15,155 matrix values, 11,691 distinct keys,
so ~3,400 SLUB values are further copies of the same recording); DNB samples:
20 blocks of 100 records from the 327,766 hits for "78 UpM" (600 original disc
records, 568 with matrix) and 300 originals behind the ~4,400 DNB digitisations.

| DNB sample | with matrix | key also at SLUB |
|---|---|---|
| random blocks | 568 | 13 (2.3 %) |
| digitised originals | 290 | 9 (3.1 %) |

All matches shown by the check were confirmed by comparing titles, including
matches across label names (DNB "His Master's Voice CR 2495-I" = SLUB
"Electrola CR 2495 I") and languages ("Ah si, ben mio" = "Dass nur für mich dein
Herz erbebt").

The check found two bugs in `normalize_matrix`, both fixed with tests:
unknown labels shared one key space, and long trailing numbers ("ET 20-6443")
were read as takes, which produced false matches.

Rough extrapolation (block samples, so only an order of magnitude): DNB holds
~100,000 shellac originals with matrix numbers. ~2,000 SLUB recordings would get
DNB catalogue data, and ~150 would get a second audio copy from the DNB
digitisations.

Interpretation: linking works and the matches are precise, but the two sources
overlap little. The bigger gain is coverage: the DNB catalogue as backbone
(~100k recordings), SLUB + DNB as listening links (~18,500 discs).

## BnF (2026-11-29)

Access: SRU `https://catalogue.bnf.fr/api/SRU`, no key; robots.txt asks for
`Crawl-delay: 5`. Query `bib.anywhere adj "78 t, aig."` finds ~86,900 shellac
discs. UNIMARC: matrix in `071` ind1=1, label/catalogue number in `071` ind1=0,
Gallica audio link in `856`, persons with BnF authority ID and ISNI in `70x`.

Sample of 5 × 100 records (positions 1 to 85,000):

| Field | Share |
|---|---|
| label | 100 % |
| catalogue number | 100 % |
| matrix number | 35 % |
| person authority ID | 36 % |
| Gallica audio link | 17 % |
| matrix also at SLUB | 1 record (0.2 %) |

Top labels: Gramophone, Columbia, Pathé, HMV, Ultraphone, Odéon, Telefunken.
Of 431 matrix values, 172 parse with a researched rule, 218 are uncertain
(labels without rules yet), 41 fail. The repertoire is largely French, so the
overlap with SLUB is very small; the overlap with the DNB is not measured yet.
Metadata licence: Licence Ouverte / Open Licence (Etalab) since 2014, confirmed
2026-11-30 (details in the data model design, section 10).

## Discogs (2026-11-29, first look)

Monthly data dumps at `https://data.discogs.com/`, marked CC0. The November 2026
releases dump (10.6 GB) was streamed and filtered without storing it:

- 481,014 releases with format "Shellac", 322,420 (67 %) with "Matrix / Runout"
- countries: US 170k, UK 68k, Germany 33k, France 25k, USSR 18k, ...
- overlap of matrix keys: 1,120 of 11,691 SLUB keys (9.6 %), 185 of 773 DNB sample
  keys (23.9 %), 56 of 388 BnF sample keys (14.4 %)
- `normalize_matrix` parses 171k Discogs values with a researched rule, 321k as
  uncertain, 408k not at all (run-out text with extra characters)
- ~3 of 23 sampled matches had unrelated titles: a title check is needed as
  second signal before a match counts as confirmed

## Next steps

1. Add rules for the patterns above (research each label's conventions first).
2. Measure overlap: how many SLUB matrices also occur at the DNB (the actual linking value).
3. Decide on the label normalisation table.
4. Document terms of use per source in `docs/sources.md`.
