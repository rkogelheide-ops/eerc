# EERC: separating matrix reading from grouping (link status)

Status: agreed with the owner on 2026-11-30, not implemented. Branch:
`feature/catalogue-review`.

## Problem

The website shows one status per row: "confirmed link" / "unconfirmed link"
(German: "Zuordnung bestätigt" / "Zuordnung ungeprüft"). It mixes two different
questions:

1. **Is the matrix number read safely?** Does a researched rule for the label's
   numbering scheme exist? This is a property of the number in one statement.
   Stored as `mention.matrix_uncertain` (from `MatrixKey.uncertain`).
2. **Do statements from different sources belong to the same recording?** This
   is about grouping. It only matters where several statements are shown
   together. Stored as `mention.link_status` / `link_method` (title check against
   the anchor, `catalogue/linking.py`).

Today `evaluate_recording` puts every mention with an uncertain key on
`candidate` / `matrix_uncertain`, whatever the titles say. So the status mostly
reports question 1 but is labelled as question 2.

On the person page the status means nothing to the reader. A row is there
because the person was recognised in that statement's own credits (GND, BnF or
Discogs ID). Whether another source's statement was grouped with it does not
change that the person is on the disc.

## Decisions

| Place | What it shows |
|---|---|
| Person page | No status column. The summary "confirmed 34 / incl. unconfirmed 35 recordings, plus 3 single entries" becomes "35 recordings, plus 3 single entries". The toggle "show/hide unconfirmed links" goes away. |
| Search results | No status column. If the anchor's matrix number is read uncertainly, the matrix chip gets a discreet mark (e.g. dashed outline) with a tooltip, DE "Lesart nicht nach recherchiertem Labelschema", EN "Reading not based on a researched label scheme". |
| Recording page, source table | Question 2 belongs here: per source row "matches the title" / "different title" (DE "passt zum Titel" / "abweichender Titel") instead of a general "link". The anchor row needs no verdict (it is what the others are compared with). Question 1 again only as the mark on the chip. |
| Recording page header | The status pill next to the large chip goes; the chip carries the uncertainty mark. |

**Linking rule change** (`catalogue/linking.py`, `evaluate_recording`): a mention
with an uncertain key counts as confirmed when at least two different sources
support the key with matching titles. Proposed precise form, to be pinned down
by tests:

- Among the mentions of a recording with an uncertain key, a mention is
  confirmed if its title reaches `TITLE_THRESHOLD` (0.15) against the anchor and
  the anchor comes from a different source. A new method value, e.g.
  `matrix_uncertain+title`, with its own confidence (e.g. 0.80, between
  `matrix_exact` 0.70 and `matrix_exact+title` 0.95).
- A lone mention with an uncertain key, or one whose title does not match,
  stays `candidate` / `matrix_uncertain`.
- The anchor itself: with an uncertain key it is confirmed only if at least one
  other source's mention matches it by title (otherwise nothing supports the
  key).
- Hand decisions keep precedence (`manual`).

After the change all recordings must be relinked (`relink_recordings` over all
IDs; about 27 minutes on the full local data) and `python -m catalogue.figures`
run again.

## Open for the implementer

- The search filter `confirmed` (`/search?confirmed=...`) and the person query
  counts use `link_status = 'confirmed'`. Decide whether the filter stays (it
  then means "grouping confirmed") or goes; keep the website and its tests
  consistent.
- The `ANCHOR_ORDER` SQL in `catalogue/web/queries/recordings.py` must keep
  matching `choose_anchor` (a test checks this).
- German strings go into `catalogue/web/translations/de/LC_MESSAGES/messages.po`
  (see README "Translations"); a test fails on missing translations.
- The import report (`docs/catalogue-import-report.md`) gets the before/after
  counts per status and method.
