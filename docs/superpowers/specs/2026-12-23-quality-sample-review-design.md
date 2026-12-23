# Quality sample: hand review page (#261, restart)

## Intent

#261 measures catalogue-wide quality beside the launch gate (#100): a stratified random sample of
recordings, checked by hand, gives error rates per measure. The launch criterion is at most 5 % per
measure (point estimate decides, interval reported beside it). The figures stay internal.

The first attempt (PR #288, reverted by #292; PR #291 closed) failed on the review itself: verdicts
in a CSV, a tool-made extract instead of the raw record, internal values instead of what the site
shows, unlinked names not checkable. The owner's main finding type when browsing EERC is the
obvious thing that is **not** linked, so missed links weigh at least as much as wrong ones.

This design keeps the hand review to the layout the owner accepted on recording 75256 ("Willst du
das süße Mädel sein") on 2026-12-23. Errors that a query can find are counted by query, not by hand
(#293).

## Goals

- One page per sampled recording that a person can check with clicks, about 3-5 minutes each.
- Rates per measure, wrong and missed apart, with 95 % Wilson intervals.
- A rerun on a later build checks only what changed.

## Non-goals

- Missed or split entries (a source record on another recording or on none, e.g. 254616/254617 or
  Discogs 14731002). Counted by query in #293.
- Disc pages that mix two discs. Not checked.
- Any write to the catalogue database, any migration, any pipeline job.
- Publishing the rates anywhere public.

## Anti-goals (what would make this a failure even if it works)

- A row the owner cannot judge without opening other tools: every row must carry the source field,
  what EERC shows, and (for unlinked names) the candidates.
- Internal codes or values on the page (`composer_exact`, `vocal`, `local`): only source wording
  and what the website renders.
- New kinds of blocks beyond those in the accepted mockup without the owner's OK first.

## Accepted layout (mockup `review-v1.html`, case 1, with the changes below)

Header: recording ID, title, matrix, label; batch and position (e.g. "Batch 1 · 7 / 40"); prev/next.

Top, side by side:

- **Left: the source records as stored**, one panel per record on the recording, each with a link to
  the record at the source. MARC sources (DNB, BnF, SBN) as field lines (`245 $a … $b … $c …`), all
  fields; JSON sources (Discogs, SLUB) as indented key/value lines. Every name and title that a row
  below refers to is highlighted and labelled (P1, W1, E1 …).
- **Right: what the EERC recording page shows**: title line, performers, work, "Issued on", People
  with roles as the site labels them ("Voice", "Lyricist"), with a link to the real page. Names the
  page shows without a link are marked (red dashed underline).

Below, one block per question, one row per item, buttons on the right. A "wrong" click opens an
optional reason field. Every click is saved at once.

1. **Entries**: one row per source entry on the recording ("Does this source entry belong to this
   matrix?", takes are an attribute). Buttons: Belongs / Doesn't belong / Unsure. No candidate search
   (dropped, see #293).
2. **Works**: one row per title in the sources.
   - Linked: the work and why it is linked in plain words (e.g. "same GND work title", "no GND work
     found; EERC made this work from title + composer"). Buttons: Right work / Wrong work / Unsure.
   - Not linked: the EERC works with that title as candidates. Buttons: Should be <work> (one per
     candidate) / Work missing in EERC / No work is right / Unsure.
3. **People**: one row per name in the sources, with the field it stands in (`245 $c "Musik: Fritz
   Weber"`).
   - Linked: person with dates, IDs, number of credits, and the role and name as the page shows them.
     Buttons: Right person / Wrong person / Right, but the page mixes several people / Unsure. Info
     ticks (not part of the launch criterion): role as shown right, name as shown right.
   - Not linked: what the page shows instead, and the EERC persons with that name (dates, IDs, number
     of credits). Buttons: Should be <person> (one per candidate) / Person missing in EERC / Unlinked
     is right / Unsure. A tick "these candidates are the same person" when there are two or more.

Work and person rows, linked or not, also offer "Not on this recording". It is for a title or credit
that belongs to another side or disc, e.g. the performers of side B copied onto side A. This is a
parser error, not a wrong link (owner, 2026-12-23).

Footer: "Rest right" (all rows without a verdict on this recording become right), "Next recording".

Removed from the mockup: block 4 "pages that may mix things" (folded into the person row), the
disc-mix question, and the "possibly missing entries" part of block 1.

## Measures

| Measure | Wrong | Missed | Denominator |
|---|---|---|---|
| Entry (matrix) | entry doesn't belong | (#293) | recordings with entries |
| Work | wrong work | title should be linked (to a candidate or a work missing in EERC) | recordings with at least one title |
| Person | wrong person | name should be linked (to a candidate or a person missing in EERC) | recordings with at least one name |
| Mixed person page | page mixes several people | — | recordings with a linked person |
| Foreign data | a title or credit is not on this recording | — | recordings with a title or a name |
| Role, shown name (info) | tick removed | — | recordings with a linked person |

A recording counts as wrong (or missed) in a measure if any of its rows is. Unsure rows are left out
of the denominator and reported as a count. Duplicate ticks are counted and listed, not rated.
A "not on this recording" row is neither wrong nor missed in the work and person measures, and it is
left out of the mixed-page measure and the info ticks.

## Approaches

Considered for the page:

- **A. Local review app (chosen):** a small local web page (127.0.0.1, read-only database
  connection) that renders each recording from the database and saves verdicts to a file. Raw
  records and the EERC side always match the current build.
- B. Static HTML pages exported once, verdicts saved in the browser and exported. No server, but
  saving and the rerun get fragile, and the first attempt showed static pages drift from the site.
- C. Review inside the EERC website behind a flag. Shows the real page, but mixes an internal tool
  into the public app and its security headers.

For missed entries, the hand review (entry rows, then a disc × side grid) was tried in mockups and
rejected by the owner as not readable; counting by query (#293) was chosen instead.

## Decided by the owner

- Layout of case 1 in the mockup, as amended above (2026-12-23).
- Missed links count, rated apart from wrong links; missed entries by query (#293).
- Stratified sample: time × label family × source, proportional, fixed seed, 120 recordings in
  3 batches of 40 (from the first attempt, kept).
- Point estimate decides (≤ 5 % per measure), interval beside it; rates go to #100, not public.
- Read-only local tooling.
- Foreign data is a measure of its own with the same 5 % criterion (2026-12-23). Discogs suffixes such
  as "(3)" and GND qualifiers such as "(Musikgruppe)" in a shown name count as name errors.

## Builder's calls (marked as mine, the owner may correct)

- English UI, like the rest of the project.
- The right column is the real EERC page: the review app mounts the website app under `/eerc` and
  shows the recording page in an iframe (the site's CSP `frame-ancestors 'none'` is relaxed to
  `'self'` only inside the local review app). Role and name in the rows use the site's own labels.
- Mockup of the accepted layout: `2026-12-23-quality-sample-review-mockup.html` (case 1; case 2 and
  block 4 there are superseded by this document).
- Highlighting: a name or title is marked where its credited text occurs in the rendered raw record;
  where it cannot be found, the row shows the stored source line instead and no mark.
- A free text field per recording, "Something else is missing or wrong", for names the parser never
  extracted (they have no row).
- Verdicts in one JSON file per sample run under `D:\catalogue-data\reference\sample\`, keyed by
  recording ID and a stable item key (source, record ID, field/credit text, linked ID), so a rerun
  keeps verdicts for unchanged rows and lists changed or new rows as "to check".
- Sample draw and Wilson intervals reuse the logic of the reverted commit 57ff9c2.

## Left to the builder

Module layout, the item-key format, how candidates are looked up (by normalised name or title,
limited to a handful, sorted by number of credits), tests.
