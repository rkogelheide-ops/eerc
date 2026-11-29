# Handoff: shellac catalogue (state 2026-11-29 evening)

Read first: `docs/BRIEFING_schellack-katalog.md` (goal, principles, data model draft)
and `docs/schellack-phase0-report.md` (all measurements so far).

## Goal in one line

A website where you enter a shellac recording (label + matrix number, title, person)
and see everything the open sources know about it, with links to listen. Value comes
from linking scattered sources, not from own cataloguing.

## State

- Branch `feature/schellack-katalog` in this repo (not committed yet). Own repo to be
  decided before the website goes live.
- `schellack/matrix.py`: `normalize_matrix(label, raw)` splits matrix numbers into
  prefix/number/suffix/take and builds a matching key. 103 unit tests in
  `tests/unit/test_matrix.py`. Three bugs were found by running it on real data.
- Preview page (private artifact, hand-picked examples, shows the intended detail page):
  https://claude.ai/artifact/GDeYtbGfeHRBxzVhFKN6Eh

## Sources (all metadata CC0 or open licence; audio only linked, never copied)

| Source | Size | Matrix | Persons | Audio |
|---|---|---|---|---|
| SLUB via DDB API v2 | ~14,100 discs | ~95 % | GND IDs in full records | 100 % (MP3 via DDB) |
| DNB SRU | ~100,000 originals (estimate) | ~90 % | free text only | ~4,400 digitised |
| BnF SRU | ~87,000 discs | 35 % | BnF authority + ISNI | ~17 % via Gallica |
| Discogs dump (CC0) | 481,000 shellac releases | 67 % | Discogs artist IDs | none |

Overlap is small between libraries (SLUB/DNB 2–3 %, SLUB/BnF ~0 %); Discogs is the
bridge between them (9.6 % of SLUB keys, ~24 % of DNB and ~14 % of BnF sample keys
also occur at Discogs). Discogs matrix values are messy (run-out text): 408k values
not yet parsed. A title check is needed as second signal; ~3 of 23 sampled
matrix matches were wrong. Authority data: Wikidata maps GND ↔ ISNI ↔ VIAF ↔ MusicBrainz ↔
Discogs (tested with Richard Tauber, GND 118620967 → Q78632).

## Data on disk

`D:\schellack-daten\` (re-downloadable, not in Git):
- `slub_index.json` (search index), `slub_persons.jsonl` (persons + GND per item)
- `dnb_records.jsonl`, `bnf_records.jsonl` (MARC/UNIMARC fields as JSON)
- `discogs_shellac.jsonl` (481k shellac releases from the November 2026 dump)

Harvests were running in the first session at handoff time; do not start them again.

## Frontend: what is known so far

- Briefing phase 4: search by label + matrix, catalogue number, person, title; detail
  page per recording with all statements and their source, all listenable copies as
  links, authority IDs; server-side rendered and indexable (schema.org `MusicRecording`).
- Stack of this repo: Flask, psycopg (no ORM), plain HTML/CSS/JS, PostgreSQL, Azure
  Container Apps (staging/prod). Keycloak planned, not needed for a public catalogue.
- The preview page shows the intended detail layout: one card per recording, one row
  per source with label, matrix as written, what the source adds, and a listen or
  catalogue link. Uncertain matches are labelled "Kandidat"; a review view is needed
  to confirm or reject them (briefing section 8).
- Open questions for the frontend: start page and search UX, how to show uncertain
  matches publicly (hide or mark), person pages, URL scheme for recordings, language
  (German UI first?), review view for the user only.
