# Composer keys and person-backed work links Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Sides of an authority work reach it instead of forming local duplicates: clean DNB author credits, a composer key that skips trailing phrases, a particle fallback, a person-backed match and more genre titles.

**Architecture:** The DNB 245 $c parser (`catalogue/importers/credit_text.py`) learns the missing role words, so `rederive_credits dnb` rewrites only the credits that change. The work build (`catalogue/works/`) gets a better `composer_key()`, a particle fallback in matching, a match through the composer's person id, and a longer `GENERIC_TITLES`; `BUILD_VERSION` goes to `works-5`, so the next `build-works` rematches every side.

**Tech Stack:** Python 3, psycopg, PostgreSQL, pytest (in Docker).

**Spec:** `docs/superpowers/specs/2026-12-13-composer-keys-design.md`

## Global Constraints

- Issues: commits carry `Refs #163` and/or `Refs #121`; the PR says `Closes #163`, `Closes #121`.
- No full run (`rederive_credits dnb`, `build-works`) on the local `catalogue` database without the owner's OK; check `pg_stat_activity` first; exploratory queries set `statement_timeout`.
- Tests: `docker compose run --rm test pytest <path>`; full suite `docker compose run --rm test` at the end only. No test runs while an `eerc-catalogue-run-*` container is running.
- Precision first in the parser: a line it cannot read stays whole (`uncovered_words` fallback); nothing vanishes, `source_text` keeps the line.
- Code, comments and docs in English.

## Review Focus

- Real compound surnames must keep their key: `composer_key("de Sylva, Buddy")` -> `de sylva`, `composer_key("Borel-Clerc, Charles")` -> `borel clerc`, `composer_key("Rimskij-Korsakov, Nikolaj")` -> `rimskij korsakov` (Task 2 test).
- "Surname, Forename Forename" with full forenames must stay inverted: `composer_key("Strauss, Johann Baptist")` -> `strauss` (Task 2 test).
- A person-backed match must not fire when the side has a composer key, or when two authority works of that composer share the title (more than `MAX_WORKS` -> nothing) (Task 4 tests).
- A merged person (`person_redirect`) on the side must still match the work's `composer_person_id` (Task 4 integration test).
- Translator, cadenza and editor names (`deutscher Text: Fritz Rotter`, `cadenza by Reinicke`) must not become composer keys: role category `other` or `lyricist`, never `author`/`composer` (Task 1 test).

---

### Task 1: DNB 245 $c parser learns the missing role words (#163)

**Files:**
- Modify: `catalogue/importers/credit_text.py` (`_AUTHOR_ROLES`, `_BY`, `_LEADING_BY`, and whatever `uncovered_words` needs to accept the dropped phrase)
- Test: `tests/unit/catalogue/test_credit_text.py`
- Create: `catalogue/check_author_lines.py` (measuring tool, see Step 5)

**Interfaces:**
- Produces: `parse_responsibility(text) -> list[PersonCredit]` unchanged in signature; new outputs below.

- [ ] **Step 1: Write the failing tests** (one parametrized test `test_responsibility_role_words`, `parsed()` tuples `(name, category, term)`):

| line | expected |
|---|---|
| `di Ruggiero Leoncavallo - scritta espressamente per il Grammofono` | `[("Ruggiero Leoncavallo", "author", None)]` |
| `hudba: B. Smetana - slova: K. Sabina` | `[("B. Smetana", "composer", "composer"), ("K. Sabina", "lyricist", "lyricist")]` |
| `slova J. Fifka, hudba Otto Stransky` | `[("J. Fifka", "lyricist", "lyricist"), ("Otto Stransky", "composer", "composer")]` |
| `Vincent Scotto, par. de H. Varna` | `[("Vincent Scotto", "author", None), ("H. Varna", "lyricist", "lyricist")]` |
| `Rudolf Friml, deutscher Text: Fritz Rotter` | `[("Rudolf Friml", "author", None), ("Fritz Rotter", "lyricist", "lyricist")]` |
| `Saint-Saëns, arrangé par H. Mouton` | `[("Saint-Saëns", "author", None), ("H. Mouton", "arranger", "arranger")]` |
| `J. S. Bach (1685-1750), arrangt Wilhelm Kempff` | `[("J. S. Bach", "author", None), ("Wilhelm Kempff", "arranger", "arranger")]` |
| `W. A. Mozart, avec cadenza d'Erika Rokyta` | `[("W. A. Mozart", "author", None), ("Erika Rokyta", "other", None)]` |
| `Mozart, cadenza by Reinicke` | `[("Mozart", "author", None), ("Reinicke", "other", None)]` |
| `Schubert, Transcribed by Wilhelmj` | `[("Schubert", "author", None), ("Wilhelmj", "arranger", "arranger")]` |
| `George Gershwin, creiert von Erry-Merry` | unchanged from today (whole line): creator of a recording, no new rule |

Also assert every credit's `source_text` is the input line. A life-date bracket `(1685-1750)` after a name is dropped from the name.

- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/unit/catalogue/test_credit_text.py -q` -> the new cases FAIL, the rest PASS.

- [ ] **Step 3: Implement.** Extend `_AUTHOR_ROLES` / `_BY` / `_LEADING_BY` rather than adding a new pass: Czech `hudba` (composer), `slova`/`sl.` (lyricist); `par.`, `paroles (françaises) de` (lyricist); `deutscher Text`, `deutsch:`, `d. Tekst` (lyricist); `arrangé par`, `arrangt`, `arrgt.`, `arrang.:` (arranger); `transcribed`/`trans.` (arranger); `cadenza`/`cadence` + `by|par|d'|von` (category `other`, term `None`); leading `di`/`da`/`du`/`dall'autore` before a capitalised name. A trailing Italian/French descriptive phrase without a name after " - " (`scritta espressamente per il Grammofono`) is dropped: add those words to the words `uncovered_words` may ignore for 245c, not a general "drop the rest" rule.

- [ ] **Step 4: Run** the same test file -> all PASS, including `test_sample_parses_as_labelled` (the hand-labelled sample must not change; if a labelled line changes, stop and show it).

- [ ] **Step 5: Measuring tool** `python -m catalogue.check_author_lines [--sample N]`: reads the distinct `source_text` of DNB `mention_person` rows with `role_category in ('author','composer')` whose `name_as_credited` has a comma and four or more words (the 1,758 texts of the spec), re-parses each with `parse_responsibility`, prints: texts, still whole-line (one credit equal to the cleaned line), split, and 30 random split examples `text -> [(name, category)]`. Sets `statement_timeout = '120s'`. Run it; put the numbers in the PR and show the owner the examples (real rows) before Task 6.

- [ ] **Step 6: Commit** `Parse more role words in DNB author lines` + `Refs #163`.

### Task 2: `composer_key()` skips trailing phrases (#163)

**Files:**
- Modify: `catalogue/works/text.py:26` (`composer_key`)
- Test: `tests/unit/catalogue/works/test_work_text.py` (`test_composer_key` parameters)

**Interfaces:**
- Produces: `composer_key(name: str) -> str | None`, same signature.

- [ ] **Step 1: Add the failing cases** to `test_composer_key`:

| raw | expected |
|---|---|
| `di Ruggiero Leoncavallo, scritta espressamente per il Grammofono` | `leoncavallo` |
| `J. S. Bach (1685-1750), arrangt Wilhelm Kempff` | `bach` |
| `Johann Strauss, der Erste` | `strauss` |
| `George Gershwin, creiert von Erry-Merry` | `gershwin` |
| `hudba: B. Smetana, slova: K. Sabina` | `smetana` |
| `de Sylva, Buddy` | `de sylva` |
| `Borel-Clerc, Charles` | `borel clerc` |
| `Rimskij-Korsakov, Nikolaj` | `rimskij korsakov` |
| `Strauss, Johann Baptist` | `strauss` |
| `Lehár, F.` | `lehar` |
| `Puccini, Giacomo` / `Strauss, Johann (Sohn)` | unchanged (`puccini`, `strauss`) |

- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/unit/catalogue/works/test_work_text.py -q` -> new cases FAIL.

- [ ] **Step 3: Implement.** Before anything else drop a leading `<word>:` role prefix. In "A, B": B counts as forenames when every word of B is an initial or a capitalised word of letters (hyphen allowed) and no word of B is lower case; then key = `fold(A)` as today. Otherwise key = last word of `fold(A)`. Without a comma: unchanged (last word).

- [ ] **Step 4: Run** -> PASS.

- [ ] **Step 5: Commit** `Skip trailing phrases in composer keys` + `Refs #163`.

### Task 3: Particle fallback in matching (#163)

**Files:**
- Modify: `catalogue/works/matching.py` (`_composer_match`, `_variant_match` or a new `_particle_keys`)
- Test: `tests/unit/catalogue/works/test_work_matching.py`

**Interfaces:**
- Consumes: `WorkIndex.by_composer`.
- Produces: method `composer_variant` (existing name, confidence `VARIANT` = 0.8) also for particle-stripped keys.

- [ ] **Step 1: Failing tests** (own small index in the test: work 20 "Danse espagnole" key `falla`; work 21 "Rose Room" key `de rose`):
  - `test_particle_key_falls_back`: keys `{"de falla"}`, title "Danse espagnole" -> one match, work 20, method `composer_variant`.
  - `test_particle_key_kept_when_known`: keys `{"de rose"}`, title "Rose Room" -> work 21, method `composer_exact`.
  - `test_particle_fallback_needs_equal_title`: keys `{"de falla"}`, title "Danse espagnol No. 1" -> `[]`.

- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/unit/catalogue/works/test_work_matching.py -q` -> FAIL.

- [ ] **Step 3: Implement.** When no key is in `by_composer`, the candidate keys for the equal-title variant search are the one-letter variants (today) plus each key without a leading particle from `{"de", "di", "da", "du", "del", "della", "von", "van", "le", "la"}` when that leaves a key present in `by_composer`. Equal title only, as `_variant_match`.

- [ ] **Step 4: Run** -> PASS.

- [ ] **Step 5: Commit** `Fall back to composer keys without particle` + `Refs #163`.

### Task 4: Person-backed match (#121)

**Files:**
- Modify: `catalogue/works/matching.py` (`WorkIndex.from_rows`, `match`, new `_person_match`)
- Modify: `catalogue/works/build.py` (`load_index`, `_credits`, `_digest`, the call to `match`; `BUILD_VERSION = "works-5"`)
- Test: `tests/unit/catalogue/works/test_work_matching.py`, `tests/integration/catalogue/works/test_work_build.py`

**Interfaces:**
- Produces: `WorkIndex.from_rows(titles, parents, composer_persons: dict[int, int] | None = None)` (work -> composer person id); `match(segments, composer_keys, index, side, person_ids: frozenset[int] = frozenset()) -> list[WorkMatch]`; method `composer_person`, constant `PERSON = 0.7`.
- `_credits(conn, ids)` returns `(keys, primary, categories, person_ids)` per mention, `person_ids` = all credited person ids of any role, resolved through `person_redirect` (`coalesce((select new_id from person_redirect where old_id = mp.person_id), mp.person_id)`).

- [ ] **Step 1: Failing unit tests** (index: work 30 "Mattinata" person 154, work 31 "Mattinata" person 999):
  - `test_person_match_links_work_of_credited_composer`: keys `set()`, person_ids `{154}`, "Mattinata" -> work 30, method `composer_person`, confidence 0.7.
  - `test_person_match_not_with_composer_keys`: keys `{"verdi"}`, person_ids `{154}`, "Mattinata" -> no `composer_person` match.
  - `test_person_match_needs_equal_title`: person_ids `{154}`, "Mattinata d'amore" -> `[]`.
  - `test_person_match_ambiguous`: four works titled "Mattinata" all person 154 -> `[]` (more than `MAX_WORKS`).

- [ ] **Step 2: Run** -> FAIL.

- [ ] **Step 3: Implement.** In `_match_segment`, when `keys` is empty and `person_ids` is not: equal normalised title (main title, then translations) among works whose composer person is in `person_ids`; at most `MAX_WORKS`; then `_with_parts` as for composer matches. Only if that finds nothing, fall through to `_match_without_composer`. `load_index` reads `composer_person_id` (resolved through `person_redirect`) of non-local works. `_digest` adds `sorted(person_ids)`. Bump `BUILD_VERSION` to `"works-5"` with a comment `# works-5: composer keys skip phrases, particle fallback, person match (#163, #121)`.

- [ ] **Step 4: Integration test** `test_side_without_composer_links_by_credited_person` in `test_work_build.py`: set `composer_person_id` of GND work `300122241` to a new person P; import a side "O mio babbino caro" whose only credit is `("Giacomo Puccini", "Begleitung")` linked to a person Q that redirects to P (`person_redirect`); build -> the side links to that GND work with method `composer_person`. Use existing helpers (`record`, `import_sides`, `gnd_work`); set person links with plain SQL.

- [ ] **Step 5: Run** `docker compose run --rm test pytest tests/unit/catalogue/works tests/integration/catalogue/works -q` -> PASS.

- [ ] **Step 6: Commit** `Link sides to the work of a credited composer person` + `Refs #121`.

### Task 5: Genre titles (#121)

**Files:**
- Modify: `catalogue/works/clustering.py` (`GENERIC_TITLES`)
- Test: `tests/unit/catalogue/works/test_work_clustering.py`

- [ ] **Step 1: Count.** On the local database (`statement_timeout = '60s'`): for each candidate `mattinata, canzonetta, canzone, romanza, notturno, aubade, habanera, tarantella, siciliana, barcarola, serenade espagnole, chanson, lied, waltz, march, marsch, tango, foxtrot, slow fox, one step, walzer`, the number of composer-less local works (`work_key like '-|<title>'`) and their sides. Add each candidate that has such a local work, except titles already in the list. Put the table in the PR.

- [ ] **Step 2: Failing test** `test_genre_titles_without_composer_create_no_work`: two sides "Mattinata" without composer -> `plan_local_works` returns `[]`.

- [ ] **Step 3: Implement** (add the counted titles) and run `docker compose run --rm test pytest tests/unit/catalogue/works -q` -> PASS.

- [ ] **Step 4: Commit** `Treat more genre names as generic titles` + `Refs #121`.

### Task 6: Docs, suite, estimates, then runs with OK

**Files:**
- Modify: `docs/operations.md` (note: after this change run `rederive-credits dnb`, then `build-works`), `catalogue/works/build.py` module docstring if the method list is there.

- [ ] **Step 1:** Full suite `docker compose run --rm test` -> green.
- [ ] **Step 2:** Runtime estimate: `docker compose run --rm catalogue python -m catalogue.works build --sample 10000 --dry-run`, extrapolate to 1,339,042 sides. Rederive DNB: 2,720 s from `docs/catalogue-import-report.md` (no code path change in cost).
- [ ] **Step 3:** Show the owner the measurement (Task 1 Step 5) and the estimates; ask for the local runs. Only with OK: `rederive_credits dnb`, then `python -m catalogue.works build`, then `prerender` (page cache, PR #166).
- [ ] **Step 4:** Check the "Done when" of the spec with queries (mention 210131 credit and link; Leoncavallo sides of 463210; the 137 count) and post the results as a comment on #163 and #121.
- [ ] **Step 5:** Commit, push, PR (`Closes #163`, `Closes #121`), fresh reviewer on the branch.
