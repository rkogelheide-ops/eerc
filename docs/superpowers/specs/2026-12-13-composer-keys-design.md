# Composer keys and person-backed work links (#163, #121)

## Intent

Sides of an authority work must reach that work instead of forming a local duplicate. The test case is Leoncavallo's "Mattinata": Caruso 1904 (Gramophone G.C.-52034) and the other sides that name Leoncavallo must land on GND work 37507, not on local works 526184 (key `di ruggiero leoncavallo`) or 463210 (no composer, 95 sides of several pieces).

## Findings (local database, build works-4, 2026-12-13)

- `composer_key()` reads every comma as "Surname, Forename". DNB credit lines kept whole by the parser ("J. S. Bach (1685-1750), arrangt Wilhelm Kempff") therefore key on the whole name. At least 137 local works (273 sides) sit beside an authority work with the same title and the last word of their key as composer key.
- The DNB 245 $c parser keeps a line whole when words remain it cannot place. 2,736 DNB author credits (1,758 texts, all but one without a person link) have four or more words and a comma. The words after the comma are mostly role words the parser does not know: `par.` 313, `deutscher (Text)` 219, `text` 162, `arrang.` 119, `slova` 173, `paroles` 44, `adapt.` 42, `musique` 38, `cadenza` 35, `trans.` 33, `hudba` 36, `arrgt.`/`arrangt` 39, ...
- Sides without a composer credit that credit the composer in another role: 10 of the 95 sides of local work 463210 credit person 154 (Leoncavallo), 8 as accompanist (Discogs).
- Authority composer keys keep particles inconsistently (`de rose` and `rose`, `di lazzaro` and `lazzaro`), so particles cannot be dropped from keys.
- Most genre titles are already in `GENERIC_TITLES` (Serenata, Ständchen, Berceuse, Barcarole, Wiegenlied); "Mattinata" is not.

## Approaches

1. **Key at work build only** (`composer_key()`): no re-import, one works rebuild. Leaves the stored credits unclean and unlinked.
2. **Parser only** (DNB 245 $c): clean credits and person links, but other sources and lines the parser still cannot read keep wrong keys.
3. **Both** (chosen by the owner, 2026-12-13): the parser fixes the DNB credits at the root, the key rule catches what remains in every source.

## Design

1. **Parser (#163).** `parse_responsibility` learns the missing role words (Czech `hudba`/`slova`/`sl.`, French `par.`/`paroles`/`musique`/`livret`/`traduction`/`réalisation`, `arrang.`/`arrgt.`/`arrangt`/`arrangement`, `trans.`, `deutscher Text`/`deutsch:`, `cadenza`) and the Italian/French by-words `di`/`da`/`du`/`dall'autore` before a name. A trailing descriptive phrase without a name ("scritta espressamente per il Grammofono") is dropped from the name; `source_text` keeps the line. Measured on the 2,736 credits: how many become clean names, with a review set of real rows before any run.
2. **Composer key (#163).** In "A, B", B counts as forenames only when it looks like them (initials, or capitalised words that are no role or phrase words); otherwise the key is the last word of A. A role prefix ending in a colon ("hudba: B. Smetana") is skipped.
3. **Particle fallback (#163).** When no key of a side names an anchor composer, the key without a leading particle (`de falla` -> `falla`) is tried, as the one-letter variant fallback is today.
4. **Person-backed match (#121).** A side without composer keys whose title equals a title of an authority work, and which credits that work's `composer_person_id` in any role, links to it (method `composer_person`, confidence 0.7). The work index carries `composer_person_id`; the side's digest includes its credited person ids.
5. **Genre titles (#121).** Add the missing genre names to `GENERIC_TITLES` after counting the composer-less local works per candidate title.
6. **Runs.** `BUILD_VERSION = "works-5"`. Order: `rederive_credits dnb` (about 45 min, then persons and name links about 10 min), then a full `build-works` (about 45 min). Both only with the owner's OK; staging through the existing pipeline jobs.

## Non-goals

BnF credit phrases (#122), Discogs multi-role credits (#120), title typos and translations (#140).

## Done when

- Caruso 1904 (mention 210131) has a composer credit `Ruggiero Leoncavallo` and links to work 37507; the Leoncavallo sides of 463210 link to 37507 too.
- The count of local works beside an authority work (137) drops; real compound surnames (de Sylva, Rimskij-Korsakov, Borel-Clerc) keep their keys.
- Unit tests for parser, key and matching rules; suite green.
