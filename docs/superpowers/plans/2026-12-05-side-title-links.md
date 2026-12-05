# Side Title Links Implementation Plan

**Goal:** Readers see that each side of a record leads to its recording page: the side title becomes an underlined link to the recording.

**Why:** The owner expected a link per side and did not find one. Only the matrix chip was a link, and a chip does not look clickable; the title next to it looks like the main text but was plain.

**Approaches:** (a) title as link, chip stays a link too (chosen: the title is what readers read and click, same as person names); (b) underline the chip (a monospace box with an underline looks like a bug); (c) an extra "Recording →" link per side (more noise on every side).

## Global Constraints

- Applies where a side with a recording is listed with a title: record page "Sides", recording page "See also" and the other sides under "Issued on".
- A side without a recording keeps a plain title (no link to nowhere).
- A side with a recording but no title: the chip stays the only link.
- Both links point to the same recording URL; the chip link is kept for readers who click the number.
- No CSS change needed if `a.main` already renders as an underlined link (it does in record lists, macros.html `row_link`).

## Review Focus

- Side without recording (empty or unlinkable matrix): title is plain text.
- Keyboard and screen readers: two links to the same target per side; acceptable, the chip link reads as the matrix number.
- German page renders the same.

### Task 1: Title links

**Files:** `catalogue/web/templates/disc.html`, `catalogue/web/templates/recording.html`; test `tests/integration/catalogue/web/test_web_disc_page.py`, `tests/integration/catalogue/web/test_web_recording_page.py`.

- [ ] Failing tests: `test_side_title_links_its_recording` (disc page: `<a class="main" href="/en/recording/{r1}">Celeste Aida</a>`), `test_side_without_recording_has_plain_title` (unparsed-free empty matrix: title not inside `<a`), `test_see_also_and_other_sides_titles_link` (recording page).
- [ ] Run, expect FAIL.
- [ ] Wrap `<span class="main">{{ title }}</span>` in `<a class="main" href=...>` where a recording ID exists.
- [ ] Run the two web test files plus `test_web_page_types.py`, expect PASS.
- [ ] Commit `Link side titles to their recordings`.

After: one fresh reviewer on the branch, PR.
