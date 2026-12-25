# Balanced Quotes in Local Work Titles Implementation Plan

**Goal:** Local work titles keep balanced quotation marks (#290).

**Spec:** `docs/superpowers/specs/2026-12-25-work-title-quotes-290.md`

**Change size:** normal (a parser rule that changes build output). Only `_clean()` in `catalogue/works/titles.py` changes; no migration, no backfill, no build in this change.

## Steps

- [ ] Add failing unit tests to `tests/unit/catalogue/works/test_work_titles.py`: the four examples from #290 (`Kriegsmarsch aus "Rienzi"`, `Ouvertüre zu "Ritter Blaubart"`, `It's anybody's spring. From "Road to Utopia"`, `... Tango aus dem Tonfilm "Der Blaufuchs"`), `"Les Sylphides" ballet : part 4`, a cut inside a quoted span, a fully quoted text (still stripped), `"A" - "B"`, typographic quotes (`„X“`, `„X"`, `«X»`), an unpaired mark from the source (kept), an inch sign (kept), and `local_work_key` unchanged by the quotes.
- [ ] Run them and see the new cases fail, the existing ones pass.
- [ ] Change `_clean()`: strip whitespace and `, ; : .`; drop a pair that encloses the whole text (`_FULLY_QUOTED`); with an odd number of double quote marks (`" „ “ ” ‟ « »`) drop the mark at the start, else the one at the end unless it is a `"` after a digit.
- [ ] Run the works unit tests (`tests/unit/catalogue/works/`), all pass.
- [ ] Commit with `Refs #290`, push, update draft PR #334.
- [ ] Owner's session: DB tests that touch work titles, then the next build; the count query from the spec goes into #290.
