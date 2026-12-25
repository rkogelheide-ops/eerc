# Balanced quotes in local work titles (#290)

Status: approved by the owner 2026-12-25. Change size: normal (a parser rule that changes build output).

## Goal

A local work (a work without GND ID, built from side titles) shows its title with balanced quotation marks: `"Les Sylphides" ballet`, not `Les Sylphides" ballet`; `Kriegsmarsch aus "Rienzi"`, not `Kriegsmarsch aus "Rienzi`.

## Counts (local database, schema `live` = build 19, 2026-12-25)

- 403,337 works without GND ID (all `origin = 'local'`). 9,646 have an odd number of `"` (9,293 exactly one); 11,396 contain `"` at all.
- By source of the side the title came from: DNB 6,040, Discogs 2,688, SLUB 537, BnF 228, SBN 153.
- Which quote is left: the opening one (closing lost) in 8,246, the closing one (opening lost) in 937, the rest is mixed. Where the source title was cut: 2,076 at ` : `, 678 at ` / `; in 6,321 the source title simply ends with the closing quote, so the "cut" is the end of the text.
- Typographic quotes: 359 local works contain `„ “ ”`, 144 `« »`; with all double quote marks counted as one family (`" „ “ ” ‟ « »`), 412 titles with no odd `"` are still unbalanced, e.g. `Große Fantasie Aus Der Oper „Rigoletto`.
- The source title itself is balanced in 9,530 of the 9,646: the parser loses the mark. Only 116 (about 93 after the fix) are already unbalanced in the source.
- 133 further titles have an even but wrong count: both outer marks of `"A" - "B"` are stripped, giving `A" - "B`.

Examples (source, source title → current work title):

| Source | Source title | Current work title |
|---|---|---|
| dnb | `"Les Sylphides" ballet : part 4` | `Les Sylphides" ballet` |
| dnb | `Potpourri "Die Fledermaus" : 1. Teil` | `Potpourri "Die Fledermaus` |
| dnb | `Duett aus "Carmen" : "Ich seh' die Mutter dort"` | `Duett aus "Carmen` |
| dnb | `"Hollywood hotel": selection : part 1: intro.: ...` | `Hollywood hotel": selection` |
| dnb | `Pfeiflied a. "Frühlingsluft"` | `Pfeiflied a. "Frühlingsluft` |
| slub | `Brautchor aus der Oper "Lohengrin" / (R. Wagner)` | `Brautchor aus der Oper "Lohengrin` |
| discogs | `Den Lycka Jag Drömt Ur "South Pacific"` | `Den Lycka Jag Drömt Ur "South Pacific` |
| discogs | `„Ein Abend Bei Paul Lincke“ Potpourri I. Teil` | `Ein Abend Bei Paul Lincke“ Potpourri` |
| discogs | `Answer To «Swiss Moonlight Lullaby»` | `Answer To «Swiss Moonlight Lullaby` |
| bnf | `GUILLAUME TELL : "Barcarolle" - "Accours dans ma nacelle"` | `Barcarolle" - "Accours dans ma nacelle` |

## Cause

`_clean()` in `catalogue/works/titles.py` (line 39) strips every quote character from both ends of a text: `s.strip().strip("\"“”„«»")...`. That is right for a fully quoted text (`"Rigoletto"` → `Rigoletto`) and wrong as soon as the quote at the end belongs to a pair whose other half is inside the text. `_segment()` calls it on the final title (line 124), so any title that starts or ends with a quoted name loses that one mark, whether or not the title was cut at ` : ` or ` / `. All 9,646 current titles are reproduced exactly by running today's `parse_title` on their source titles.

## Approach

Change `_clean()` only (about 15 lines, `catalogue/works/titles.py`):

1. Strip whitespace and the punctuation `, ; : .` at the ends, as today.
2. If the whole text is one quoted span (`_FULLY_QUOTED`, already defined), drop that pair.
3. Otherwise keep quotes, except when the number of double quote marks (`" „ “ ” ‟ « »`, counted as one family so `„X"` counts as a pair) is odd: then drop the mark at the start of the text, or else the mark at the end, since that is the one whose partner was cut off. A `"` after a digit at the end (`12"`) is kept as an inch sign.

Keep both marks rather than drop both: the quotes say "this is the name of the opera / film", which is what the source catalogues meant, and `Kriegsmarsch aus "Rienzi"` reads better than `Kriegsmarsch aus Rienzi`. Dropping happens only for the one mark that lost its partner where the text was cut (`"Hollywood hotel": selection`, a cut inside a quoted span). Marks inside the text that are already unpaired in the source (`Madrigal, "Mikado`, `Johnnie's Comin" Home`, `1" Mouvement`) are left as the source wrote them.

Measured with a prototype of this rule on the exported titles (no database writes):

- Unbalanced local work titles: 9,646 (`"`) + 412 (typographic) = 10,058 → 93, all 93 already unbalanced in the source (Discogs 44, DNB 32, BnF 9, SLUB 4, SBN 4).
- Local work titles whose text changes: about 10,100 of 403,337 (9,973 of the unbalanced ones and 133 with an even count).
- Over all 126,049 sides whose title contains a quote mark: 32,819 get a different segment text (stored in `mention_work.segment`); odd segment titles 33,101 → 295.
- All existing cases in `tests/unit/catalogue/works/test_work_titles.py` give the same result.

## Effect on matching, merges and stable IDs

None, by construction and measured. Every comparison goes through `fold()`/`normalize()` (`catalogue/works/text.py`), which turns all non-alphanumerics into spaces, so quotes never reach a key:

- Local work key `<composer key>|normalize(title)` (`clustering.local_work_key`): unchanged for all 126,049 quoted sides. Stable work IDs are anchored on `'key:' || work_key` (`rebuild/ids.py`, `rebuild/snapshot.py`), so no local work gets a new ID and no grouping changes.
- Matching against anchor works (`matching.py`: `normalize`, trigrams) and the signals read from the texts (`signals.text_signals`): unchanged for all 126,049 sides; parent and translation keys, forms, catalogue numbers and part markers too.
- Merging duplicates (`duplicates.py`) only looks at non-local works.

So the only visible change is the title text of about 10,100 local works and the segment text of about 33,000 links.

## Tests

Unit tests in `tests/unit/catalogue/works/test_work_titles.py`, one per pattern: leading quoted name with a subtitle cut (`"Les Sylphides" ballet : part 4`), trailing quoted name (`Kriegsmarsch aus "Rienzi"`), cut inside a quoted span (`"Hollywood hotel": selection : ...`), two quoted names (`"A" - "B"`), `„X“`, `„X"`, `«X»`, a fully quoted text (still stripped), an unpaired mark from the source (kept), an inch sign (kept). Plus a test that `local_work_key` is the same before and after for these titles.

## Rollout

The build creates every local work afresh in `build_<N>` (`rebuild/stage_b_works.py`), so the fix takes effect with the next build, staging or local, and costs no extra runtime (parsing all 126,049 quoted titles twice took 82 s on the laptop, a fraction of stage B). No migration, no backfill. The incremental path (`python -m catalogue.works build`) does not rewrite titles of existing local works (`insert ... on conflict do nothing`) and skips sides whose digest is unchanged; it is not used for this fix. After the next build, a count query (the one above) goes into #290.

## Owner decisions (2026-12-25)

1. Keep both quotes, as proposed in "Approach": a pair is dropped only when it encloses the whole text; all double quote marks count as one family; with an odd count the mark at the start is dropped, else the one at the end; a trailing `"` after a digit stays.
2. The titles whose source is already unbalanced (about 93) stay as the source wrote them. The "Done when" of #290 is now: no work title without GND ID is unbalanced where its source title was balanced, on the next build, with the counts in a comment on the issue.
