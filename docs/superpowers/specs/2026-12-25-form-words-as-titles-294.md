# Form words as work titles (#294)

## Goal

A work page does not list a dance form or genre ("Foxtrott", "Slow-Fox", "Walzerlied",
"Paso doble") under "Also known as", and such a word does not link a side to a work. Example:
work 578695 "Kleines Herz zu vermieten" shows "Also known as: Foxtrott" because DNB 381653188
has 245 "Kleines Herz zu vermieten : Foxtrott".

Change size: normal (a parser rule that shifts build results).

## Where the variants come from

`catalogue/works/titles.py`, `_segment` (lines ~80-125). For DNB and SLUB (`SUBTITLE_SOURCES`)
the text after " : " (245 $b, joined in `catalogue/importers/dnb.py` `_title`) becomes a
*translation* unless it matches `_FORM_ONLY`, a regex over the 28 single words of `FORMS`. For
BnF and Discogs a trailing bracket ("Title (fox-swing)") becomes a translation without any form
check. `FORMS` holds "foxtrot" but not "Foxtrott", "Fox", "Slow-Fox", "Walzerlied" or any
two-word form, so these pass as translations.

Translations go two ways:

- `catalogue/works/clustering.py` `plan_local_works` (line 87) turns them into the local work's
  `variant` titles; `catalogue/works/build.py` `_local_works` (~line 224) writes them to
  `work_title` (source `local`) **only when the local work is created**.
- `catalogue/works/matching.py` `_match_segment` matches them as texts against the anchor
  (GND) works: composer match, person match, title-only and part lookup (`_find_part`).

The local work key (`clustering.local_work_key`) uses the segment title only, so it does not
change when a translation goes away: no local works merge or split.

## Counts (local build 19, 2026-12-25)

Candidate list: the most frequent 1-2 word local variants, sorted by hand into forms and
genre descriptors (list below). "Form-only" means every word of the normalised title is on
the list.

| What | Rows | Works |
|---|---:|---:|
| local `variant` titles, all | 104,915 | 74,658 |
| form-only local variants | 13,197 (12.6 %) | 12,426 |
| top: foxtrott 1,038; walzerlied 850; fox 546; vals 538; ländler 505; marschlied 464; slow fox 439; slow fox trot 394; volksweise 341; langsamer walzer 304; wienerlied 304 | | |
| local works whose main title is form-only | 675 (595 with composer) | |
| GND works whose preferred title is form-only | 694 | |
| side-work links made through a form-only translation | 129 links, 124 sides, 57 GND works | |
| of these sides, with another work link | 4 | |

By source (sample of 1,500 form-only variant rows, attributed to the side whose title
contains the text): DNB 1,387 (92 %, all but a few via " : ", i.e. 245 $b), Discogs 81 and
BnF 58 (brackets), SLUB 4. Extrapolated: DNB ~12,200 rows, Discogs ~700, BnF ~500.

The 129 links are mostly wrong: "Am Rindenhaus : Marschlied" and "Wenn ich Urlaub hab'! :
Marschlied" link to the composer's GND work "Marschlieder", "Quinquina : samba" to "Samba,
Samba", "Sei mein! : Fox-Blues" to "Blues", "c-Moll Trio, op. 1,3 : Menuett" to the Menuett
of op. 31 no. 3. 120 of the 124 sides have no other link and fall back to local-work
clustering (their own main title and composer), which is the right home for them.

Not counted here: recording-part markers such as "(conclusion)", "1re partie", "part II",
"1. Satz" are a further ~5,100 variant rows on 3,024 works; they are #333.

## Word list

About 80 entries, kept in `titles.py` next to `FORMS`, compared on `normalize()`d text
(accents folded, hyphens to spaces):

- Dances: fox, foxtrot, foxtrott, fox trot, fox trott, slow fox, slowfox, quick step, quickstep,
  one step, onestep, two step, shimmy, charleston, blues, swing, boogie woogie, walzer, waltz,
  valse, vals, valcik, boston, musette, ländler, rheinländer, schottisch, polka, mazurka,
  galopp, gavotte, menuett, polonaise, tango, milonga, rumba, samba, bolero, beguine, mambo,
  baiao, paso doble, conga, habanera, csárdás, marsch, march, marche, marcia, pochod,
  marschfox, schunkelwalzer, stimmungswalzer, sjömansvals, jodler.
- Genre descriptors: lied, walzerlied, marschlied, tangolied, wienerlied, wiener lied,
  volksweise, volkslied, charakterstück, couplet, schlager, chanson, song, canzone,
  weihnachtslied, cowboylied.
- Modifiers, only together with a form word: langsamer, langs., slow, engl., english,
  englischer, a, ein, eine ("langsamer Walzer", "ein Swing-Fox", "English Waltz - Slow Fox").

A text is a form when all its words are on the list and at least one is not a modifier.
"Tango Serenade", "Foxtrot Intermezzo" or "Schlager-Potpourri" stay translations (a word off
the list), so the rule errs towards keeping a variant.

## Approach

1. `titles.py`: replace `_FORM_ONLY` by `is_form(text)` built on the list above. In `_segment`
   a " : " tail, a " : " head and a trailing bracket that are a form go to `TitleSegment.form`
   (the field exists) instead of `translations`. The existing `FORMS` words stay on the list,
   so `CONTAINED_FORMS` (fantasie, potpourri, selection) keeps working.
2. `matching.py`: a form no longer counts as a title text, so it cannot link a side by
   composer, person or title alone. To keep "Trio : Menuett" able to name the trio's Menuett,
   `_with_parts` and `_find_part` also get the form text when the title has matched a work with
   parts. This is the one place where a form word names something.
3. `build.py`: bump `BUILD_VERSION` to `works-7`, so every side is matched again.
4. `build.py`: an idempotent cleanup in `build-works` that deletes local `variant` rows whose
   `normalized` is a form (`work_title_normalized` index; ~13,200 rows, one statement in
   batches of 10,000). Needed because `_local_works` writes variants only for new works, so
   existing works would keep "Foxtrott" forever. Not a migration (AGENTS.md: no backfills in
   migrations).
5. Main titles stay as they are: of the 675 local works titled only by a form word most are
   real titles ("Mazurka", "Polonaise", "Csárdás" with a composer), and the 80 without a
   composer are generic-title clustering, a separate rule (`GENERIC_TITLES`, #121).

## Effect on matching

- About 124 sides lose a link to a GND work; 120 of them get a local work (by their main title
  and composer) or join an existing one. No local works merge or split (keys unchanged).
- Side-part links through a form ("Trio : Menuett") are kept by step 2. Without step 2 an
  unknown share of movement links would be lost; the test set checks it.
- `catalogue/cce/match.py` and `cce/identify.py` read `translations` too; they lose the form
  words as search texts, which only removes noise.

## Tests

- Unit tests in `tests/unit` for `parse_title`: DNB "Kleines Herz zu vermieten : Foxtrott",
  "… : English Waltz - Slow Fox", "… : langsamer Walzer", "Foxtrott : Titel" (form as head),
  Discogs "Title (fox-swing)", BnF "El Muletro (boléro-mambo)"; negatives "Tango Serenade",
  "Title (Ständchen)", "Title : Translation".
- Matching: a side "Am Rindenhaus : Marschlied" with a GND "Marschlieder" of the same
  composer gets no link; "c-Moll Trio, op. 1,3 : Menuett" still finds the Menuett of op. 1/3.
- Integration: a local work created before the change keeps no form variant after a build.
- Works test list (#67) before and after: no drop.

## Rollout and runtime

`build-works` runs for every side (BUILD_VERSION bump): at the measured ~2.9 ms per side about
50-65 minutes for ~1 M sides, far below half of the 6-hour limit. The cleanup is a single
indexed delete of ~13,200 rows (seconds). It ships with the next staging build; after it the
counts above are rerun and posted in #294.

## Owner decisions

1. **Genre descriptors.** Treat "Walzerlied", "Marschlied", "Wienerlied", "Volksweise",
   "Charakterstück", "Couplet", "Schlager" like dance forms (dropped as variants)?
   Recommendation: yes, they say what kind of piece it is, not what it is called.
2. **Show the form?** The form stays in the data (`TitleSegment.form`) but no page shows it in
   this change. Recommendation: no display now; a "Form: Foxtrott" line can come later.
3. **Main titles.** Leave the 675 local works and 694 GND works titled only by a form word
   untouched? Recommendation: yes (mostly real titles).
