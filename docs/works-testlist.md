# Work level: the owner's test list

The work level is done when at least **90 %** of the expected sides on this list link to their
piece (spec `docs/superpowers/specs/2026-12-02-work-level-design.md`, "Measuring success").

## What goes in

20 to 30 pieces whose recordings you know: opera arias, Lieder, a march, a Schlager, a
pseudonym case, ideally some with translated titles ("Lache, Bajazzo" for "Vesti la giubba").
For each piece, every side in the catalogue that carries it, one row per side.

## Format

A CSV file, kept outside Git (locally `D:\catalogue-data\works\testlist.csv`), UTF-8, with a
header row. Example: `tests/fixtures/catalogue/works/testlist_example.csv`.

| Column | Meaning |
|---|---|
| `piece` | your label for the piece, the same on all its rows (`babbino`) |
| `work_hint` | title and composer, for people reading the report |
| `source` | `dnb`, `discogs`, `bnf` or `slub` |
| `external_id` | the record's id at the source (DNB IDN, Discogs release id, BnF ARK, SLUB id); shown on the record page |
| `matrix_raw` | the matrix as the source writes it, when the record has several sides; empty otherwise |

## Report

    python -m catalogue.works report recall D:/catalogue-data/works/testlist.csv

Per piece: the work most of its sides link to, how many sides link to it (or to its parent or
a part of it), and every missed side with its title and credits. Precision samples per link
method, with the real rows to judge:

    python -m catalogue.works report sample composer_fuzzy --n 30
    python -m catalogue.works report sample title_only
    python -m catalogue.works report sample parent_only
    python -m catalogue.works report sample local
