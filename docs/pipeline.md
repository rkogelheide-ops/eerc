# Pipeline jobs: what runs when, and in which order

Every step that writes to the catalogue database is a pipeline command, run on staging as a job (`catalogue-job.yml`, `python -m catalogue.jobs <command>`) and locally as `docker compose run --rm catalogue python -m catalogue.jobs <command>` (or the module directly). Only one writing command runs at a time (pipeline lock). One-time rollouts with their own steps are in `docs/operations.md`.

## The jobs

Runtimes are local, full data, as measured (staging is usually 2-5 times slower).

| Job | What it does | Needs before | Runtime (local) |
|---|---|---|---|
| `migrate` | applies new SQL migrations (schema only) | – | seconds |
| `import <source> <date> [--complete]` | reads one harvest (`slub`, `dnb`, `bnf`, `discogs`), writes records, mentions, recordings, credits, issue rows; then persons, name links of the touched records, figures | `migrate` | DNB about 1 h, see `docs/catalogue-import-report.md` |
| `persons` | creates persons from authority IDs and links credits (also part of every import) | import | minutes |
| `fetch-authorities` | the only job that asks lobid and Wikidata; fills the authority store (Blob Storage) | import (new IDs) | minutes after an import; hours the first time |
| `wikidata` | adds authority IDs and life dates to persons from the store | `fetch-authorities` | minutes |
| `person-names` | sets person names from GND/Wikidata, then re-evaluates all name links (`recording_context`, `unique_name`) | `wikidata`; also `renormalize` (the context of a name link is the recording) | about 4 min |
| `rederive-credits <source>` | derives the credits of stored records again after a credit-parser change, then persons, name links, figures | import | about 1 h 15 min (DNB + Discogs) |
| `rederive-sides` | derives stored Discogs records again and splits whole-release mentions into sides (#77; one-time rollout, see `docs/operations.md` "Discogs sides"), notes their local works in `work_recheck`, then persons, name links, figures | `migrate` (021) | measure with `--dry-run --limit 10000` first |
| `catalog-keys` | mirrors `labels.csv` into the label tables, writes the label + catalogue-number rows (`record_issue`) of stale records | import; again after every `labels.csv` change | 16 min when all records are stale |
| `renormalize` | recomputes matrix keys of stale mentions (rule or `labels.csv` change), merges and splits recordings, undoes cross-label merges it touches | `catalog-keys` (refuses to start while issue rows are stale) | 24 min when all mentions are stale |
| `link-unparsed` | gives a raw-key recording to mentions with a matrix value but no recording (one-time; imports do this themselves) | import | about 10 min |
| `fetch-gnd-works` | the only job that asks lobid for GND works; writes the works snapshot | – | 3 min |
| `load-works` | loads the works snapshot into the work tables, then refreshes the figures (work pages show its titles and links, so the data version changes) | `fetch-gnd-works` | 6-10 min |
| `build-works` | links every side to its work(s), forms local works; only changed sides | `load-works`, `person-names` | first run 65 min, repeat minutes |
| `merge-recordings` | merges recordings with the same matrix in different label scopes on strong evidence (title + performer or work), undoes merges whose evidence is gone | `renormalize`, `person-names`, `build-works` (its evidence are person links and works) | 3 min |
| `disc-candidates` | rebuilds the scored record pairs with equal label + catalogue key | `catalog-keys` | 4-10 min |
| `merge-discs` | puts the sides and copies of one disc on one disc | `merge-recordings` (it compares recordings), `catalog-keys` | 5-10 min |
| `backfill-discs` | one disc per record for records from before migration 009 (one-time) | `migrate` | see `docs/operations.md` |
| `figures` | refreshes the stored figures: start and sources pages, and the person and work counts the search orders by (`person_figures`, `work_figures`, only changed rows); every job that changes credits, person or work links, discs or withdrawals ends with this refresh, the command fills the snapshot the first time and repairs it (also after changing `source.publishable` by hand) | `migrate` | first fill 5 min 20 s (persons 135 s, works 145 s) |
| `prerender [--limit N]` | renders page 1 of the heaviest person and work pages (persons with at least 300 public credits, works with at least 100 public discs) into `page_cache`, which the website serves (#111, `docs/operations.md` "Page cache"); only pages whose data or code changed; `--limit N` renders the first N persons and works and keeps the other stored pages | `figures` (the last job of a sequence) | full run 14 min for 1,943 pages (`en`; 3 pages over 10 s, the slowest 47 s), repeat run without changes 30 s (#111) |
| `db-health` | read-only report for the Diagnose workflow | – | seconds |

## Dependencies

```
migrate
  └─ import (each source)
       ├─ fetch-authorities ─ wikidata ─ person-names ─┐
       ├─ catalog-keys ─ renormalize ──────────────────┤ (person-names after renormalize)
       │                                               ├─ build-works ─┐
       │        fetch-gnd-works ─ load-works ──────────┘               │
       │                                                               ├─ merge-recordings ─ merge-discs
       └─ catalog-keys ─ disc-candidates                               │
                                                  renormalize ─────────┘
```

Rules behind the arrows:

- `renormalize` takes cross-label merges apart where it touches them: **after every `renormalize`, run `merge-recordings`**.
- Name links use the mention's own recording as context, so they change when `renormalize` changes recordings, not when `merge-recordings` merges them: `person-names` after `renormalize`, before `merge-recordings`.
- `merge-recordings` reads person links and works as evidence: run it after `person-names` and `build-works`, or merges that new evidence would allow wait for the next run.
- `merge-discs` compares the recordings of the sides: run it after `merge-recordings`.
- The stored figures (`figures`) follow every job that changes credits, person or work links, discs or withdrawals: `import`, `persons`, `wikidata` (it merges persons), `person-names`, `renormalize`, `rederive-credits`, `rederive-sides`, `link-unparsed`, `backfill-discs`, `build-works`, `merge-recordings`, `merge-discs` and `load-works` end with the refresh, so no extra step is needed. Until the first refresh after migration 018, the search counts persons' credits and works' discs live.
- `prerender` runs **at the end of every sequence below** (and after `figures` run by hand): the website keeps serving the pages stored before the sequence until it has run.

## Standard sequences

After new harvests (the usual case):

1. `import` per source, in the order `slub`, `dnb`, `bnf`, `discogs` (`--complete` for a finished harvest)
2. `fetch-authorities` -> `wikidata` -> `person-names`
3. `build-works`
4. `merge-recordings`
5. `disc-candidates` -> `merge-discs`
6. `prerender`

After a change of the matrix rules (new normaliser version):

1. `renormalize`
2. `person-names`
3. `build-works`
4. `merge-recordings`
5. `disc-candidates` -> `merge-discs`
6. `prerender`

After a change of `catalogue/data/labels.csv`: `catalog-keys` first, then the sequence for a matrix rule change.

After a change of the credit parsing: `rederive-credits dnb discogs`, then `build-works`, `merge-recordings`, `merge-discs`, `prerender`.

After a change of the Discogs side split (`discogs.derive()`): `rederive-sides`, then `merge-recordings`, `disc-candidates` -> `merge-discs`, `build-works` (a full build: it works through `work_recheck`), `prerender`.

About once a quarter: `fetch-gnd-works` -> `load-works` -> `build-works` (all sides again) -> `merge-recordings` -> `merge-discs` -> `prerender`.

## Local calls that differ from the job

The jobs that read Blob Storage (`import`, `fetch-authorities`, `wikidata`, `person-names`, `fetch-gnd-works`, `load-works`) need `HARVEST_ACCOUNT_URL` and an Azure login. Locally, call the modules with a local folder instead:

- `python -m catalogue.importers <source> D:/catalogue-data [--complete]`
- `python -m catalogue.authorities pull` (downloads the store to `.cache/authorities`, needs `az login`), then `python -m catalogue.wikidata .cache/authorities` and `python -m catalogue.person_names .cache/authorities`
- `python -m catalogue.works load <dir>`; `fetch` asks lobid and needs the owner's OK

All other jobs run locally as `python -m catalogue.jobs <command>`.
