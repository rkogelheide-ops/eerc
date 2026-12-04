# Recordings for unparsed matrix numbers

Date: 2026-12-04. Owner approved in chat; comes before the work level.

## Why
Every source statement should show as a recording; the matrix key only decides merging (agreed 2026-12-02). Today a mention gets a recording only when its matrix parses: 205k mentions with a matrix the rules cannot read (Discogs 172k, DNB 30k, BnF 2.5k, SLUB 1k on the local DB) have none, so their sides on record pages link nowhere (e.g. Homocord "T. M 52462"). It looked like Discogs was treated differently; the cause is missing label rules.

## Decisions (owner)
- Unparsed matrix: the mention gets a recording, keyed by the cleaned raw value within its label scope, marked uncertain.
- No matrix at all (260k, mostly whole-record statements with "A / B" titles, never a side): no recording; shown on the record page only. Splitting "A / B" titles into sides is a later normalisation rule (owner OK per rule).
- When a later label rule parses such a matrix, `renormalize` merges the provisional recording into the right one; the old URL redirects (existing mechanism).

## Approaches
- Use the existing raw fallback key of `normalize_matrix` (`<scope>|raw:<value>`) as a real recording key. Picked: import, renormalize, linking and redirects already work by key.
- A separate table for provisional recordings: rejected, pages and queries would need two kinds of recording.
- One recording per mention, never merged: rejected, the same matrix written alike by two sources would stay apart.

## Design
- Raw key: NFC, all whitespace and "." removed, case kept: "T. M 52462" and "T.M.52462" share `generic:homocord|raw:TM52462`. Only a value with at least one digit gets a recording ("-", "" do not).
- Import and `renormalize` treat such a key like a parsed one. Recording rows get `number = ''`.
- Existing data: a new job `link-unparsed` gives every mention with a matrix but no recording (and not hand-rejected) its raw-key recording, in batches of 10,000 with one commit each, progress line, resumable; then relinks the touched recordings and refreshes the figures. No normaliser version bump (no raw-key recordings exist yet).
- Runtime: measured on 10,000 mentions locally before the staging run; numbers go into the plan and docs/operations.md.

## Non-goals
Label rules (Homocord etc.), splitting "A / B" titles, merging records.

## Left to the builder
Batch boundaries and SQL shape of the job; test names.
