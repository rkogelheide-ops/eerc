# Operations: staging in Azure

How the staging environment behaves, and what to do when something gets in the way. Overview and commands: README, section "Azure: staging". Production gets its own part when it exists (phase 3).

Which job runs when, in which order and what it depends on: `docs/pipeline.md`. The sections below are one-time rollouts.

## Daily use

- "Start staging" runs every morning at 05:00 UTC (06:00 CET, 07:00 CEST; GitHub may start it late). To start at another time: `gh workflow run staging-up.yml`. It starts the database server (a few minutes) and deploys `main`'s newest commit, also when staging runs it already (see "Deploy").
- "Check drift" runs at 20:00 UTC (see "Deploy"). A red run means Azure differs from `infra/environment`.
- At night "Stop staging" stops the server again. To stop earlier: `gh workflow run staging-down.yml`.
- "Run catalogue job" runs from `main` only. If staging runs an older image (a push to `main` while staging was stopped deploys nothing), the job deploys `main` first (see "Deploy"; needs green CI for that commit), so a job never runs old code.
- Imports: "Run catalogue job", one source after the other: `slub`, `dnb`, `bnf`, `discogs` (each with `complete=true` for a finished harvest), then `fetch-authorities`, `wikidata`, `person-names`. A job on a stopped environment starts the server first.
- `fetch-authorities` is the only job that asks lobid and Wikidata. After an import it asks only the new persons' IDs (minutes). It saves to the authority store every 10 minutes; if it ends early (6-hour limit, error), start it again and it continues. GND IDs that lobid keeps answering with errors (49 on 2026-12-03) are marked in `gnd-failures` and asked again only after 7 days, so they do not cost minutes of retries in every run; `person-names` reports them as not in the store. Option `fetch_kinds` runs single steps (`gnd bnf isni discogs names labels`), `fetch_limit` caps the IDs per step for a runtime measurement. `wikidata` and `person-names` read the store and report IDs that are not in it yet.
- `person-names` always comes after `wikidata`: it sets the GND or Wikidata names and then re-evaluates the name links, whose decisions depend on the authority IDs `wikidata` adds (a surname-only author links only to a person with a GND or Wikidata ID). After a `persons` run on its own, run `person-names` again for the same reason.
- The website turns a person's name into direct order ("Cleva, Fausto" -> "Fausto Cleva") only when `person.name_source` says it is a GND name. `person-names` sets that column; until it has run after migration 008, every name shows as stored.

## Deploy

Every deploy runs `infra/scripts/deploy.sh <environment> <image>` (CI job `deploy-staging` on every push to `main` while staging runs, and "Start staging" every morning). Each step only after the previous one succeeded; a failing step turns the run red:

1. `ensure_image.sh`: build and push `catalogue:<sha>` unless the registry has it.
2. `terraform apply` of `infra/environment`: settings, secrets and resources. Image changes happen in step 4, outside Terraform.
3. `migrate` as a job execution with the new image. A failing migration stops before the website changes.
4. Switch the website to the image; wait until the new revision is ready.
5. `/health` answers 200 (the app runs; no database).
6. `/health/smoke` answers `ok` (`infra/scripts/smoke.py`, up to 4 tries 30 s apart; each statement of the route may take 4 s, so the route stays below gunicorn's 30 s worker timeout, and a first try on a cold cache may time out). The route (`catalogue/web/smoke.py`) runs in the website container and answers one word per check, no data:

| Check | `fail` means |
|---|---|
| `settings` | a setting Terraform passes to the web container is missing or empty (`CATALOGUE_DATABASE_URL`, `CATALOGUE_LANGUAGES`, `PLATFORM_NAME`, `STATEMENT_TIMEOUT_MS`, `RATE_LIMIT_DEFAULT`, `RATE_LIMIT_SEARCH`; in production also `IMPRINT_*`) |
| `read_only_role` | the website connects with a role that may write (the web secret does not point at `eerc_web`, see "Database roles") |
| `search` | the search for "Sembach" (a name with a few dozen discs, light enough for a cold cache, #160) finds no disc although the catalogue has records, or the query failed (timeout, missing table) |
| `person_page` | the first person of that search does not render with 200 |

`empty` (search and person page) means the catalogue has no records: a new environment before its first import. The deploy accepts that only with `--allow-empty` ("Start staging" passes it when it created staging). The reason of a failed check is in the website's log (Log Analytics, `ContainerAppConsoleLogs_CL`, "smoke check ... failed"); the route itself never says it. Check by hand from a browser signed in to staging: `https://<host>/health/smoke`.

### Failed runs

When "Start staging", "Stop staging", "Run catalogue job", "Check drift" or CI's `deploy-staging` fails, the workflow `report-failure.yml` opens the issue "Workflow failed: <workflow>" (labels `bug`, `area: infra`) with the run's link; GitHub mails it to the repository's watchers. While that issue is open, further failures of the same workflow add a comment instead of a new issue. Close it once the cause is fixed. A run that was cancelled (for example a waiting run replaced in its concurrency group) is not a failure and opens nothing.

### Drift check

"Check drift" (`drift-check.yml`) runs every evening at 20:00 UTC, before "Stop staging", and by hand (`gh workflow run drift-check.yml`). Not in the morning: "Start staging" applies Terraform at 05:00 and so reverts portal changes of the day before without reporting them. It has its own concurrency group (`drift-staging`), so it never replaces a waiting run of `azure-staging`; the plan waits for a running apply through the Terraform state lock. It plans `infra/environment` against staging with the website's current image and changes nothing. Red means Azure differs from the code: a setting changed in the portal, or an apply that broke off. The run's summary lists the resources Terraform would change. Fix it by changing the code (if the portal change should stay) or by applying (`gh workflow run staging-up.yml`, which reapplies). Fields Azure fills in by itself (`workload_profile_name`, the environment's `workload_profile`) are ignored in Terraform so they do not show up. When staging is stopped the check is skipped (green, notice).

## Label and catalogue-number keys (migrations 010 and 011)

Migration 010 adds the label registry tables (`label`, `label_alias`), `record_issue` and `source_record.issues_version`; migration 011 adds `disc_candidate` and `disc_match_decision`. Neither changes rows.

Order after the deploy: `migrate` (010, 011) -> `catalog-keys` -> `disc-candidates`.

1. `migrate`: runs by itself with the deploy of `main`. New and changed records get their issue rows from every import from then on. The search finds catalogue numbers only through these rows: until step 2 has run, searching a catalogue number gives no exact hits (fuzzy hits on the raw number still work).
2. `catalog-keys`, right after the deploy: mirrors `catalogue/data/labels.csv` into the label tables, then writes the issue rows of every record without current ones, in batches of 5,000 with one commit each and a progress line. Resumable: start it again if it stops.
3. `disc-candidates` (migration 011) after `catalog-keys`: rebuilds `disc_candidate`, the scored record pairs of different sources with an equal label + catalogue key, applies the hand decisions (`disc_match_decision`) and logs a report (pairs per source pair and status, conflict examples). Nothing on the website changes; the pairs are input for the disc-merge design.
4. Run `catalog-keys` again after **every change of `catalogue/data/labels.csv`** (and of the catalogue rules): the version stored per record contains the file's digest, so every record becomes stale and is written again. Then `renormalize` (matrix keys depend on the registry too, next section), `merge-recordings`, `disc-candidates` and `merge-discs` again (the merge reads the labels of the records' issues).

## One-time rollout: matrix keys from the label registry (issue #104)

Matrix keys (normaliser version 6) take their scope from `labels.csv`, ignore the record's own catalogue number and key combined run-outs by the one matrix left (`docs/catalogue-matrix-notes.md`, "Context rules"). No migration. The mention version contains the `labels.csv` digest, so this deploy and every later `labels.csv` change make all mentions stale.

Order after the deploy: `catalog-keys` -> `renormalize` -> `merge-recordings` -> `disc-candidates` -> `merge-discs`. Standing rule: after every `renormalize`, run `merge-recordings`.

1. `catalog-keys`: brings `record_issue` up to date. `renormalize` reads each mention's registry label from these rows and refuses to start while any is stale.
2. `renormalize`: re-keys every stale mention in batches (2,000 recordings per commit, progress line), merges recordings that now share a key (redirects), splits off mentions whose key changed (`recording_split`), unlinks mentions whose value is only the catalogue number, relinks and refreshes the figures. Resumable: start it again if it stops. `--dry-run --limit N` rolls every batch back (runtime estimate; it counts only merges inside one batch). Local full run 2026-12-12: see #104. `python -m catalogue.matrix_keys_report OUT_DIR` shows read-only what a rule change would do. Recordings merged across labels (`recording_link`) whose mentions are stale are taken apart first (the link rows stay, `unmerged` in the output): **after every `renormalize`, run `merge-recordings`**, which merges them again with the same IDs.
3. `merge-recordings` (needs migration 016 `016_recording_link.sql` first, applied by `migrate`: it adds `recording_link` and `mention.own_recording_id` and validates the new foreign key over all `mention` rows, about 1.3M, which holds an exclusive lock on `mention` for some seconds (about 4 s locally), so pages that read mentions wait that long; staging: `gh workflow run catalogue-job.yml -f command=merge-recordings -f dry_run=true` for the dry run, `-f dry_run=false` for the real run, since `dry_run` defaults to true; local: `python -m catalogue.jobs merge-recordings [--dry-run] [--limit N]`): merges recordings with the same matrix in different label scopes on strong evidence (design `docs/superpowers/specs/2026-12-12-matrix-series-design.md`, rules in `docs/catalogue-matrix-notes.md`), undoes merges whose evidence is gone, writes only the difference, resumable. `--dry-run --limit N` rolls every batch back for a runtime estimate. The job only counts weak pairs (`weak` in its output); the review files come from the read-only report `python -m catalogue.merge_recordings_report --out DIR` (`weak_pairs.csv`, `strong_sample.csv`, `conflicting_keys.csv`; for the owner's review under `D:\catalogue-data\reference\issue-104\`). Weak pairs wait for a review (#128).
4. `disc-candidates` and `merge-discs`: the side identities compare matrix keys (without their scope), so the discs follow the new keys.

## One-time rollout: disc merge v1 (migration 013)

DNB and SLUB catalogue one record per disc side; `merge-discs` puts the two side records of one physical disc on one disc. Design: `docs/superpowers/specs/2026-12-05-disc-merge-design.md`. Migration 013 adds `source_record.own_disc_id` (the disc a record had before any merge) and changes no rows.

Order after the deploy: `migrate` (013) -> `merge-discs --dry-run` -> owner review -> `merge-discs`.

1. `migrate`: runs by itself with the deploy of `main`.
2. `merge-discs --dry-run` (`gh workflow run catalogue-job.yml -f command=merge-discs -f dry_run=true`; `dry_run` defaults to true, so a start without the input is a dry run): computes everything and writes nothing (it holds the pipeline lock all the same). It logs and prints a report: counts, merged discs per source, groups that stay apart by reason (`size`: not two records; `cross_label`: the two sides of a DNB pair name different registered labels, a hand `confirmed` decision overrides it; `decision`: a hand rejection) with up to 20 real rows each, and a seeded sample of merged discs with number, title, matrix and shelfmark. The owner reads the sample and the unmerged groups before step 3. `--limit N` (only with `--dry-run`) reads the first N records by id, for a runtime estimate; a real run refuses it, since groups cut at the limit would be merged or undone wrongly. Every batch commit includes the redirects of the discs it touched, so old disc URLs keep resolving during the run.
3. `merge-discs` (`gh workflow run catalogue-job.yml -f command=merge-discs -f dry_run=false`): moves the second side of each pair onto the disc of the first, in batches of 10,000 with one commit each and a progress line. Writes only records whose disc changes, so a repeat run takes minutes; resumable. Each batch writes the `disc_redirect` rows of the discs it touched in the same transaction (the old disc id of a merged-away side answers 301 with the surviving disc); a final repair pass fixes any rest, then the public figures are refreshed on every real run, also when nothing moved. A disc that is merged away is never deleted.

When to run again: after every import (new side records), after `catalog-keys` and after a change of the side-link rules. Discs stay stable: a group keeps the disc id it already has (see "Survivor stability" in the spec), and a withdrawn side keeps its pair merged.

Undo a merge by hand: `record_disc_decision(conn, record_a, record_b, "rejected", "<who>", "<why>")` from `catalogue.disc_candidates` (it stores a row in `disc_match_decision`, kept across re-imports), then run `merge-discs`. A rejection between the two records of a v1 pair sends both back to their own discs (`own_disc_id` becomes null) and deletes the redirect row. Since v2 the job has two stages (next section): a rejection between two records of one v2 group (copies joined across stage-1 units) keeps that whole v2 group apart, while the v1 pairs inside it stay merged, so their records go back to their v1 pair's disc, not to their own. A `"confirmed"` decision joins two records of one source that no side link connects (stage 1); a `"confirmed"` decision between records of two different units, across sources or of one source (for example one record of each of two v1 pairs), joins those units in stage 2 without the rule. Stage 1 ignores such a bridging same-source confirmation, so the report still counts it under the stage-1 reason `decision` although stage 2 acts on it. Decisions also feed `disc-candidates`.

## One-time rollout: disc merge v2

v2 adds a second stage to `merge-discs`: copies of one disc (within a source and across DNB, SLUB, BnF and Discogs) that share a disc key and whose sides agree completely become one disc. Design: `docs/superpowers/specs/2026-12-05-disc-merge-v2-design.md`. No migration; the job is the same (`merge-discs`, same workflow inputs), it now reads the records of all sources.

Order: local dry run -> PR -> staging dry run -> staging real run -> local real run. Each run only after the owner's OK.

1. Local dry run: `docker compose run --rm catalogue python -m catalogue.jobs merge-discs --dry-run`. The report goes into `docs/catalogue-disc-merge-v2-report.md`.
2. PR, review, merge; the deploy of `main` brings the code to staging.
3. Staging dry run: `gh workflow run catalogue-job.yml -f command=merge-discs -f dry_run=true`.
4. Staging real run: `gh workflow run catalogue-job.yml -f command=merge-discs -f dry_run=false`. Writes only records whose disc changes, in batches of 10,000, resumable, then refreshes the public figures (as v1).
5. Local real run: `docker compose run --rm catalogue python -m catalogue.jobs merge-discs`.

What to check in each dry-run report before the next step:

- The reference cases section: each case as the spec's table "Reference cases" expects (DA 1488 one disc except the `DAN|1488|` copies; Odeon 165049 one disc; Decca F 43098 and Columbia `|39750|` apart; Odeon O 4745 / Odeon 281175 / Parlophon R 2372 three discs; the v1 cases: 12366 -> 685 and 13216 unchanged; the SLUB pairs 7233 and 9755 are copies of the Battistini Prologo pair on disc 1409 (same side numbers 052305/052306, same recordings), so v2 joins all three on 1409).
- The stage-1 unmerged reasons (`size`, `cross_label`, `decision`) as after v1 (the v1 groups do not change; "Merged discs per source" mixes both stages).
- Stage 2: merged discs by source mix (`dnb+discogs`, ...) and the section "Sample of merged discs across copies" (seeded, up to 20 per source mix): read each sampled disc; the unmerged pairs by reason (`not_comparable`, `one_side`, `different`, `side_count`, `decision`, `several_numbers`, `key_too_large`) with their examples. On the sample below `not_comparable` (a side without a recording) is by far the largest reason; `key_too_large` should be empty (the largest key, `gramophone#DQ|102|`, holds 40 records; the limit is 200 units).
- The section "Joins to check by hand": merged discs with a join where at least one side agrees only on a matrix key that holds the disc's catalogue number (`number_in_matrix`, e.g. `|39750|A` under `columbia#|39750|`) or only on raw-keyed recordings (`raw_only`; `raw_or_number` for both), so the join may rest on one side only; count and up to 20 examples each. Check the examples; a wrong one gets a hand rejection (above). The rule does not change.
- Staging numbers close to the local ones (same data, other import dates).

`--limit N` (dry run only) reads the first N records by id of all sources. Ids follow the import order (local: SLUB 1-14,118, DNB to 341,884, BnF to 428,758, Discogs to 909,772), so a small limit samples SLUB and DNB only and stage 2 sees almost no cross-source copies. The link and disc-key scans read the whole tables also with a limit, so a limited run is not proportionally shorter (locally 10,000 records (first run, cold cache): 37 s; 50,000: 26 s).

Runtime estimate (measured 2026-12-06 on the local full DB, 909,772 records, 826,519 disc-key rows, 1,339,042 mentions; read-only samples, extrapolated):

| Step | Sample | Full data, local |
|---|---|---|
| Read records (`load_sides`), scales with records | 100,000 records in 3-5 s warm, 50,000 in 15 s cold | 30 s warm, up to 4.5 min cold |
| Side links (`load_links`), full DNB/SLUB scans as in v1 | - | 15-35 s |
| Disc keys (`KEYS_SQL`), full scan of `record_issue` | - | 5-15 s |
| Sides of the units with a shared key (`MENTIONS_SQL`), scales with those units | 10 % of the keys (47,808 records): 10 s | about 100 s (upper bound; about 457,000 records hold a shared key) |
| Comparison (`group_copies`), scales with pairs per key | 10 % of the keys: 1 s, 50,000 pairs | about 10 s (about 540,000 pairs; keys: 115,903 with 2 records, 60,641 with 3-5, 5,749 with 6-20, 28 with 21-200, none larger) |
| Report and redirects | - | under 1 min |

- Local dry run: about 4-8 min. Local real run: dry run plus the writes; after v1 only the stage-2 moves are new (sample: about 2,300 merged discs per 10 % of the keys, so roughly 20,000-25,000 discs and some 50,000 records), about 1-2 min more, so about 5-10 min. v1 took about 3 min locally for 163,357 moves.
- Staging: v1 took 433 s dry and 866 s real there, about 2.4 times local (range 2-5 times). v2, local times 2-5: about 8-40 min dry, 10-50 min real, far below half of the 6-hour limit.
- Memory: peak RSS of the job process estimated at about 2 GB (records about 0.9 KB each, 0.8 GB for all; disc-key rows and the key index about 0.5 GB; units, sides, the unmerged pair lists and the desired discs a few hundred MB). The staging job container has 4 GiB. The limited dry runs peaked at 111 MB (10,000) and 156 MB (50,000). Record the real peak during the owner-approved local dry run (step 1), for example with the run wrapped so it prints the peak in MB at the end (the image has no `/usr/bin/time`): `docker compose run --rm catalogue python -c "import resource, subprocess, sys; subprocess.run([sys.executable, '-m', 'catalogue.jobs', 'merge-discs', '--dry-run']); print('peak MB', resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024)"`. Write it here before the staging run. Measured 2026-12-06 (local full dry run): 265 s, peak RSS 1,315 MB; report in `docs/catalogue-disc-merge-v2-report.md`.

## One-time rollout: disc level (migration 009)

For an existing full import. Migration 009 only adds tables, columns, an index and the trigger that gives every new record its own disc; it changes no rows.

1. `migrate`: runs by itself with the deploy of `main`. Until step 2 has run, records imported before the migration have no disc: they are missing from search and person lists, and their old `/entry/...` URLs answer 404.
2. `backfill-discs`, right after the deploy: one disc and the title per existing record, in batches of 10,000 with one commit each and a progress line. Resumable: if it stops, start it again; records that have a disc are skipped. At the end it refreshes the public figures (disc count on the start page). Until it has run, person pages of people credited only on old records answer 404 too. Runtime: see the disc level spec, "Risks and checks".
3. Later (separate change, once every environment ran step 2): a migration sets `source_record.disc_id not null`.

## One-time rollout: recordings for unparsed matrix values

Since 2026-12-04 every mention with a matrix number gets a recording; a value the label rules cannot parse is keyed by its compact raw text (`<label scope>|raw:TM52462`) and marked uncertain. New imports do this by themselves. Mentions imported before need the job once; no migration, no normaliser version change.

1. Deploy `main` as usual.
2. `link-unparsed`: links every mention that has a matrix number but no recording (hand-rejected ones stay unlinked), recomputes the links of the touched recordings and refreshes the public figures. Batches of 10,000, one commit each, progress line; resumable, a repeat run finds nothing new. Runtime measured locally on 2026-12-04: 28 s per 10,000 mentions plus about 45 s for the figures; about 205,000 mentions on a full import, so about 10 minutes (expect up to twice that on the staging database).
3. Check: `select count(*) from mention where recording_id is null and matrix_raw ~ '[0-9]' and link_status is distinct from 'rejected'` returns 0.

## One-time rollout: person normalisation (migrations 007 and 008)

For an existing full import (staging now, production later). Runtimes from the local dress rehearsal are in `docs/catalogue-import-report.md`, "Person normalisation on the full import"; staging (1 vCore) will be slower.

1. `migrate`: runs by itself with the deploy of `main`. Migration 007 adds the role and link columns and sets `link_method` on every linked `mention_person` row; it rewrites those rows under an exclusive lock, so pages that read credits block for a few minutes (about 2.5 min locally). Migration 008 only adds the nullable column `person.name_source`.
2. `wikidata` (if it has not run since the last import).
3. `person-names`: names from the DNB records, lobid and Wikidata, then `link_by_name` over the whole catalogue (about 15 min locally).
4. `rederive-credits` with `rederive_sources` = `dnb discogs`: both sources in one execution, so persons, roles, name links and figures are done once. Locally about 1 h 15 min in all; if the 6-hour limit gets close on staging, run `dnb` and `discogs` as two executions instead. The command is resumable: if it is stopped or killed, start it again; batches that were already written compare equal and are not written again.
5. Check the links against the hand-labelled sample, from the laptop (`az login`), in the staging website's container, which has the code, the sample file and the database URL (read-only queries):
   ```
   az containerapp exec -n eerc-web-staging -g rg-eerc-staging --command "python -m catalogue.check_credit_sample tests/fixtures/catalogue/dnb_credit_sample.jsonl"
   ```
   Expected: 0 wrong links (exit code 1 otherwise). Local result: 394 rows compared, 0 wrong, 10 missed.
6. Compare the link counts with the local baseline (DNB: `recording_context` 109,731, `unique_name` 321,921; Discogs: `recording_context` 6,342, `unique_name` 2,255):
   ```
   select s.code, mp.link_method, count(*) from mention_person mp join mention m on m.id = mp.mention_id
   join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id
   where s.code in ('dnb', 'discogs') group by 1, 2 order by 1, 2;
   ```
   Staging imported other harvest dates than the local database, so small differences are expected; a large gap (or zero) is not.
7. `VACUUM (ANALYZE) mention_person;` once (migration 007 and the re-derive rewrote most of the table), e.g. with `psql` from the Azure Cloud Shell or the portal's query editor.

## One-time rollout: Discogs sides (#77, migration 021)

Discogs releases whose matrix identifiers do not name a side became one whole-release mention without the tracks' credits. The new `discogs.derive()` yields one mention per side, and `rederive-sides` converts the stored records. Design: `docs/superpowers/specs/2026-12-13-discogs-sides-design.md`. Migration 021 adds `mention.side_uncertain`, the table `work_recheck`, and replaces the unique key `(source_record_id, matrix_raw)` with `(source_record_id, matrix_raw, side)`.

Order after the deploy: `migrate` (021) -> `rederive-sides --dry-run --limit 10000` -> `rederive-sides` -> `VACUUM (ANALYZE)` -> `merge-recordings` -> `disc-candidates` -> `merge-discs` (dry run first) -> `build-works` -> `prerender`. Each run on staging only after the owner's OK.

1. `migrate`: runs by itself with the deploy of `main`. Building the new unique constraint holds a lock on `mention` (pages that read mentions wait); lock time: 4.6 s on the local full database (about 1.5 million mentions). The new key is weaker than the old one, so code from before the migration keeps working.
2. `rederive-sides` dry run (`gh workflow run catalogue-job.yml -f command=rederive-sides -f dry_run=true -f fetch_limit=10000`; local: `docker compose run --rm catalogue python -m catalogue.jobs rederive-sides --dry-run --limit 10000`): derives the first 10,000 records, rolls every batch back and reports the runtime, so extrapolate to all 481k records. The dry run does not time the steps after the rewrite (persons and credits, roles, the full `link_by_name`, the figures refresh): add them to the estimate (a full figures refresh takes about 5 min locally, see `docs/pipeline.md`; time the full name linking on the local run). The job must stay below half of the 6-hour limit; otherwise split by record ID range first. With `--limit` it also prints the emptied recordings extrapolated to all non-withdrawn Discogs records. Every run prints the count of rewritten records whose identifier sides are not track sides (`identifier sides not in tracks`, e.g. "Runout 1" on tracks A and B: those mentions get side "1" with the release title and credits).
3. `rederive-sides` (`gh workflow run catalogue-job.yml -f command=rederive-sides -f dry_run=false`; local: `docker compose run --rm catalogue python -m catalogue.jobs rederive-sides`): derives every stored, non-withdrawn Discogs record again and rewrites only the records whose mentions differ (delete, insert like an import, relink the touched recordings), one commit per batch with a progress line. Before deleting, it notes the local works of those mentions in `work_recheck`. A repeat run finds nothing; a stopped run resumes. It ends like an import (persons, credits, roles, name links, figures). It stops with an error when a work decision (`work_link_decision`) exists on a Discogs record with `matrix_raw = ''`, because the key would apply to every side of it: ask the owner. A recording that held a deleted mention and now holds none is redirected (`recording_redirect`, as in `renormalize`) to its successor: the one recording of the record's new mentions whose `matrix_raw` or `matrix_variants` hold a raw value that pointed at it (typically an unparsed value that is now a variant of the side's parsable value); the job prints them as `recordings redirected`. Only recordings without a single successor count as `recordings emptied`. The gate for the real run is the extrapolated count of those from the dry run (`recordings emptied (extrapolated to N records)`): above 500 the job warns "recordings left without mentions and without a single successor"; stop and ask the owner before the real run. The dry run's count is a lower bound, since each batch is rolled back and later batches do not see the earlier ones.
4. `VACUUM (ANALYZE) mention, mention_person;` once after the real run (it rewrote a large part of both tables), as after the person rollout, e.g. with `psql` from the Azure Cloud Shell or the portal's query editor.
5. `merge-recordings`, `disc-candidates`, `merge-discs` (dry run first: `gh workflow run catalogue-job.yml -f command=merge-discs -f dry_run=true`; read the report as for disc merge v2, then `-f dry_run=false`): Discogs records now have real sides, so they can join library copies in stage 2.
6. `build-works`: processes the rewritten sides (about 300k, first-run time) and the `work_recheck` rows: it re-clusters their keys and redirects each local work that lost its sides to the one work that the record's new sides carrying its title now link to. It prints `emptied_without_successor`: local works left with neither link nor redirect (they stay as today). It keeps the `work_recheck` rows of those works, so a later full `build-works` retries them; the other rows are removed.
7. `prerender` (see "Page cache").

Counts to compare before and after, on the local run and on staging, and to post on #77: Discogs mentions without side on releases with at least two tracks (244,345 before locally), mentions with a composer credit (expected up by roughly 100k), local works without composer, local works left empty without successor (`emptied_without_successor`), recordings left without mentions, and the reference questions in #100.

## One-time rollout: authority store

Replaces the old caches (`gnd/ bnf/ isni/ discogs/ person-names/` in the `wikidata-cache` container, `D:\catalogue-data\wikidata_cache`, `.cache\person-names`) with the store under `authorities/` (design: `docs/superpowers/specs/2026-12-03-authority-store-design.md`). Until steps 2 and 3 have run, `wikidata` and `person-names` stop with "authority store ... is empty".

1. Merge; the deploy brings the new image.
2. On the laptop, with the owner's OK (writes to the shared container), signed in with `az login` and `HARVEST_ACCOUNT_URL` set: take the old caches over.
   ```
   .venv\Scripts\python -m catalogue.authorities takeover --container D:\catalogue-data\wikidata_cache .cache\person-names
   ```
   It prints the entries taken over per kind. "No item" answers cannot be taken over; the first fetch asks them again (mostly Discogs IDs: about 145,000).
3. Measure before the big runs (AGENTS.md): `fetch-authorities` with `fetch_kinds=gnd`, `fetch_limit=2000`. Read the runtime from the job log (progress lines) and extrapolate per step with the counts of missing IDs. Then run one execution per step (`gnd`, `bnf`, `isni`, `discogs`, then `names labels`); start a step again if its execution ends before it is done.
4. `wikidata`, then `person-names`. Their "not in the authority store yet" counts should be 0 or close to it.
5. Later, once 2-4 went well: delete the old blobs `gnd/ bnf/ isni/ discogs/ person-names/` in the `wikidata-cache` container, and the local old caches.

## One-time rollout: SBN source (migration 019)

Migration 019 adds the source `sbn` (OPAC SBN, ICCU; CC BY 3.0 IT) and the column `person.sbn` (SBN authority ID in the Wikidata P396 form, e.g. `DDSV025927`). Design: `docs/superpowers/specs/2026-12-13-sbn-import-design.md`; issue #151. Each job below needs the owner's OK.

1. Merge; the deploy brings the new image and runs `migrate` (019).
2. Upload the SBN harvest under its own date: `bash infra/scripts/upload_harvest.sh <storage account> D:/catalogue-data/sbn/<YYYY-MM-DD> <YYYY-MM-DD> sbn` (a fresh harvest goes into its own folder, see `catalogue/harvest/README.md`).
3. `import sbn <YYYY-MM-DD> --complete`. The job refuses `--complete` without `sbn_done.json`. On a repeat import, check the withdrawn count in the log: if it is above 1 % of the SBN records, stop and ask the owner before the next steps (a label list or SBN change, not a broken harvest, must explain it).
4. `persons`: the import writes credits with SBN hints, this job creates the persons and links the credits.
5. `fetch-authorities` with `fetch_kinds=sbn` (Wikidata items for the persons' SBN IDs; store file `wikidata-by-sbn.json`), then `wikidata`, then `person-names`.
6. `catalog-keys`, then `disc-candidates`; post the overlap with the other sources on #151.
7. `build-works`, then `prerender` (end of every sequence).

First run on staging, 2026-12-13/14 (harvest 2026-12-13, 36,412 records): all steps took 5 h 10 min, including `renormalize` and `merge-recordings` for the `labels.csv` change of #185. Per step: import 27 min, persons 18 min, fetch-authorities 15 min, wikidata 9 min, person-names 15 min, catalog-keys 20 min, disc-candidates 15 min, build-works 41 min, prerender 54 min. Figures are on #151.

## One-time rollout: work level v1 (migration 012)

Migration 012 adds the work tables (`work`, `work_title`, `work_relation`, `work_person`, `mention_work`, `work_link_decision`, `work_redirect`, `mention_no_work`, `mention_work_state`); it changes no rows and the website does not read them yet. Design: `docs/superpowers/specs/2026-12-02-work-level-design.md`; local numbers: `docs/catalogue-works-v1-report.md`.

Order after the deploy: `migrate` (012) -> `fetch-gnd-works` -> `load-works` -> `build-works`.

1. `migrate`: runs by itself with the deploy of `main`.
2. `fetch-gnd-works`: the only work step that makes network requests. Streams all GND musical works from lobid (347,802 on 2026-12-05; locally 3 min, 54 MB gzip) into `works/gnd-musical-works.jsonl.gz` in the `wikidata-cache` container; the marker `works/gnd-musical-works.done.json` is uploaded last, so a broken fetch leaves the old snapshot usable. A stream counts as broken (and is retried, up to 3 times) on a cut or invalid line or when it holds fewer records than lobid's `totalItems` minus 0.5 %. Writes nothing to the database.
3. `load-works`: loads the snapshot into the work tables, writing only works whose row or titles changed (locally 10 min on an empty table, about 6 min for an unchanged repeat; expect 20-25 min on staging). Fails at once if the snapshot or its marker is missing.
4. `build-works`: links every public side to its work(s) and forms local works, in batches of 10,000 with one commit each and a progress line. Resumable: a side whose inputs did not change since its last build is skipped (digest in `mention_work_state`). First run locally about 65 min (2.9 ms per side, 744 MB); expect 1.5-2.2 h on staging. `build-works --sample 10000 --dry-run` measures without writing; a dry run holds the pipeline lock too, since its one long transaction locks the rows it writes until the end. A merged work (`merge_works`) keeps its row and gets a `work_redirect` row: readers show the work it redirects to, and reloads and rebuilds resolve it to that work.

When to run again:

- `build-works` after every import, `rederive-credits` and `person-names` (only changed sides are processed, so it takes minutes).
- `fetch-gnd-works` and `load-works` about once a quarter (GND grows); `build-works` afterwards processes every side again, because the work index changed (first-run time).
- Hand decisions (`work_link_decision`, keyed by source record and matrix) survive re-imports and rebuilds.
- A new build version (`BUILD_VERSION` in `catalogue/works/build.py`) makes `build-works` process every side again (first-run time). `works-5` (#163, #121: composer keys, person match, genre titles) comes with a change to the DNB author-line parser: run `rederive-credits` with `rederive_sources` = `dnb` first, then `build-works`, then `prerender`.

## First full build on staging (#195)

The rebuild (`rebuild/`, `python -m catalogue.jobs rebuild`) builds the whole catalogue from the harvests into the database `eerc_rebuild` on the staging server, next to `catalogue`. The website keeps reading `catalogue`; switching it to the build is a separate decision. Plan, runtime and cost: #195 (comment of 2026-12-19). Every step below that starts something in Azure needs the owner's OK.

Inputs, checked on 2026-12-19: the harvest folders `2026-11-30` (slub, dnb, bnf, discogs) and `2026-12-13` (sbn), the authority store and the GND works snapshot in Blob Storage hold the same data as the local build 12 (the snapshot lists its records in another order). So the staging build must group exactly like build 12, except for the works that depend on that order (#208) (`rebuild/snapshot-all-b12` on the local data disk).

1. After "Start staging", within one day window (the drift check runs at 20:00 UTC, "Stop staging" at 21:00 UTC): check the database size and free storage in the portal (the build adds about 6.5 GB).
2. Make sure staging runs the image of main's newest commit (the website's image equals `<registry>/catalogue:<sha of main>`); if not, run a short job first, e.g. `migrate`. A job that finds an older image deploys main first, and that Terraform apply puts the server back on B1ms. Merge nothing to main until step 6. Then scale the server to General Purpose D2ds_v5 (restart, a few minutes without website): `az postgres flexible-server update -g rg-eerc-staging -n <server> --tier GeneralPurpose --sku-name Standard_D2ds_v5 --yes` (`--yes` skips the restart prompt, which fails outside an interactive shell).
3. Part 1: `gh workflow run catalogue-job.yml -f command=rebuild -f rebuild_args="--build 1 --harvest 2026-11-30 --sbn-harvest 2026-12-13 --until B1"`. Local: 31 min; estimated 0.8-1.3 h. Extrapolate from the step times in the log before going on; well above 1.3 h points at the disk's IOPS (portal metric `disk_iops_consumed_percentage`).
4. Part 2: the same with `--until B3 --resume` (local 43 min), part 3 with `--resume` only (local 30 min). The build goes live in `eerc_rebuild` (schema `live`) at the end of part 3. A part that fails is started again with `--resume`; it goes on at the failed step (a new container reads the harvests again if stage A is not done yet).
5. `gh workflow run catalogue-job.yml -f command=rebuild-export -f rebuild_args="--build 1"` uploads the grouping to the store container under `rebuild/staging/build-1/`. Download it and compare locally: `python -m rebuild compare-exports /data/rebuild/snapshot-all-b12 /data/rebuild/staging-b1` (in the `catalogue` container with `REBUILD_DATABASE_URL` set to the local `eerc_rebuild`). Expected: no member differs.
6. Scale back to B1ms **before 20:00 UTC**: `az postgres flexible-server update -g rg-eerc-staging -n <server> --tier Burstable --sku-name Standard_B1ms --yes`. It can be done right after the export in step 5; the comparison runs locally. Terraform holds B1ms, so a server left on D2ds_v5 turns the drift check red.

## Page cache

Heavy person and work pages (Puccini, Čajkovskij, the most recorded works) take seconds or hit the website's 10 s statement timeout under job load or on a cold database. So their page 1 is pre-rendered by the pipeline and served from the table `page_cache` (#111, design `docs/superpowers/specs/2026-12-13-page-cache-design.md`).

- **What is cached.** Page 1 without query string (`/<lang>/person/<id>`, `/<lang>/work/<id>`) of persons with at least 300 public credits and works with at least 100 public discs, in every site language. The job `prerender` writes the rows (`catalogue/prerender.py`); the website only reads them and stays read-only. Any query string (`?page=2`, also `?page=1`) renders live.
- **When a row is served.** When its render version equals the website's (a hash over the code of the `catalogue` package and the settings that shape the HTML: `APP_ENV`, `PLATFORM_NAME`, `CATALOGUE_LANGUAGES`, `IMPRINT_*`) and the person or work still exists and is not redirected. A deploy or a settings change makes all rows unusable at once: the pages render live until `prerender` has run, so **run `prerender` after every deploy** ("Run catalogue job", command `prerender`; `fetch_limit` renders only the first N persons and works). Terraform feeds the HTML settings to the website and the job from one local (`html_settings` in `infra/environment/web.tf`), so they cannot drift.
- **How stale it can be.** Up to one job sequence: a row is served whatever its data version until `prerender` replaces it at the end of the sequence (owner decision, 2026-12-13: a page a few hours old is better than a timeout).
- **A page that fails to render** (5xx, e.g. over the job's 60 s timeout, #161) keeps its older stored page; the job counts it as `failed`. Redirected or deleted persons and works lose their stored page (`skipped`).
- **Check it.** `select path, data_version, render_version, rendered_at, render_ms from page_cache order by render_ms desc limit 20;`
- **Empty it.** `truncate page_cache;` is always safe: the pages then render live until the next `prerender`.
- **After hand fixes in SQL or a change of `source.publishable`:** run `figures`, then `prerender`.
- **HTTP headers.** Person and work pages: `Cache-Control: public, max-age=600`, a weak `ETag` from data version, render version and URL, `304` on a matching `If-None-Match`. Other HTML pages: `public, max-age=600` without ETag (disc and recording pages print today's date in the citation). Search: `no-store`. Health checks, `robots.txt`, redirects and error pages: no `Cache-Control`.
- **Cloudflare (prod, not set up yet).** A cache rule for `eerc.eu`: cache HTML ("eligible for cache"), respect the origin's `Cache-Control` (edge TTL from the origin), bypass the cache for `/*/search` and `/health*`.

## The website shows "Something went wrong"

The error page means a request failed inside the website, almost always at the database. Find out why with the read-only workflow **Diagnose** (`diagnose.yml`): it changes nothing except starting the small job `eerc-diag-staging`, which runs `python -m catalogue.jobs db-health`. It never starts or stops the server and never waits for other Azure workflows.

```
gh workflow run diagnose.yml -f environment=staging
gh workflow run diagnose.yml -f environment=staging -f since=2026-12-09T14:00Z -f hours=2   # a past incident
gh run download <run id> -n diagnose-report                                                # read it (agents)
```

The report is also in the run's summary (readable in the GitHub app). It takes 2-5 minutes without the database part and up to about 20 minutes with it, mostly waiting for the job and for Log Analytics. Live state (sessions, locks) only exists while the problem lasts: the nightly stop and every start clear it; for a past incident only metrics, resource health, the activity log and the logs remain.

How to read it, and the known causes:

| Sign in the report | Cause | What to do |
|---|---|---|
| State `Stopped`; website errors `ConnectionTimeout` / `OperationalError` | the server is stopped (night, or never started) | "Start staging" |
| State `Starting`/`Updating`; resource health not `Available` | the server is starting, or Azure maintenance | wait; check again |
| `cpu_credits_remaining` near 0, `cpu_percent` at 100 | burstable server throttled to its baseline | wait or stop the running job; long term a larger tier |
| `disk_iops_consumed_percentage` near 100, `disk_queue_depth` high | IO cap of the storage size | as above |
| Sessions with long `in_query` and `blocked_by`; locks not granted; "lock wait" in a section | a session blocks the others | find the blocking pid (Sessions, Idle in transaction); cancel it with the owner's OK |
| Sessions idle in transaction for minutes | a client holds a transaction open | as above |
| Large `changed_since_analyze`, old `last_autoanalyze` after a big write | stale statistics, bad query plans | `analyze` of the table, with the owner's OK |
| Running vacuum on a large table | autovacuum after a big write | wait |
| Website errors `QueryCanceled`, start page timings in seconds | the database is slow for one of the reasons above | look at the rows above |
| "pipeline lock: held" and a job execution `Running` | an import or another pipeline job runs | expected during jobs; pages may be slow |
| "no stored figures" | `public_figures` is empty; the start page computes figures live (minutes) | run a job that refreshes the figures (e.g. `link-unparsed`), with the owner's OK |

Write each new cause into this table once it is understood.

The section "Resource health of the database server" needs the resource provider `Microsoft.ResourceHealth` registered in the subscription. It is in `infra/bootstrap` (`resource_providers_to_register`), which is applied by hand from the laptop (see "The login redirect URI must be added after the first start", step 3, for the commands). Until then the section shows `AuthError ... Make sure the resource provider has been registered`; the rest of the report is not affected.

## Stumbling blocks

### A stopped server starts again after 7 days

Azure starts a stopped PostgreSQL flexible server by itself after 7 days (maintenance). The nightly "Stop staging" stops it again the same evening. If the nightly runs are disabled, the server keeps running and costing; check the cost view.

### The Azure sign-in in workflows expires after about 10 minutes

`azure/login` signs in with a GitHub OIDC token that Azure only accepts for a short time; afterwards the `az` CLI can no longer refresh its access. Long steps therefore call `infra/scripts/az_relogin.sh`, which asks GitHub for a fresh token and signs in again (`run_job.sh` does this every 8 minutes while it waits). A job that needs `az` after a long step must call it too.

### The login redirect URI must be added after the first start

The staging website's address contains a generated host name, which only exists after the first "Start staging". Until the redirect URI is registered, the Microsoft login fails with "redirect URI mismatch". Once:

1. Read the host name from the summary of "Start staging" (or `az containerapp show -n eerc-web-staging -g rg-eerc-staging --query properties.configuration.ingress.fqdn -o tsv`).
2. In `infra\bootstrap\terraform.tfvars` set
   `staging_login_redirect_uris = ["https://<host>/.auth/login/aad/callback"]`.
3. `terraform apply` in `infra\bootstrap` (from the laptop, `az login`, `$env:ARM_SUBSCRIPTION_ID = (az account show --query id -o tsv)`, `terraform init -backend-config="storage_account_name=<TFSTATE_STORAGE_ACCOUNT>"`). Expected: 1 in-place change of `eerc-staging-login`.

The host name stays the same as long as staging is not recreated.

### Harvest folders are write-once

`upload_harvest.sh` refuses a date folder that already exists, so staging and production always import the same files under the same name. A corrected harvest gets a new date. If an upload broke off halfway, the folder is incomplete: the import job refuses it (it checks all files before downloading), so delete the partial folder in the portal and upload again.

### A job that runs longer than the workflow

GitHub ends a workflow after 6 hours; `run_job.sh` gives up after 5 h 45 min and ends red. The execution itself keeps running in Azure up to its own 6-hour limit. `run_job.sh` asks for the status every 15 s for the first 5 minutes, then every 60 s, and retries a failed status request (Azure answers 429 "Too Many Requests" after about an hour of 15-second polls) four times with growing pauses before it gives up. Long steps (`rederive-credits`, `person-names`, name linking) log a progress line with an estimate of the time left about once a minute; read it in Log Analytics. Check the status before starting another job:

```
az containerapp job execution list -n eerc-job-staging -g rg-eerc-staging -o table
```

### Job overrides drop the container settings

`az containerapp job start --image ... --args ...` does not patch the job: it starts a new container without the job's command, environment variables and secret (the first staging migrate failed with `exec: "migrate": executable file not found`). `run_job.sh` therefore sets image and arguments with `az containerapp job update` and then starts the job unchanged. Do the same when starting a job by hand.

### PostgreSQL extensions must be allow-listed

Azure only allows `create extension` for extensions listed in the server parameter `azure.extensions`. Terraform sets it (`pg_trgm,unaccent`); a migration that needs another extension must add it there first, otherwise `migrate` fails with "extension ... is not allow-listed".

### Only one Azure workflow can wait

All Azure workflows that change something (Start/Stop staging, Run catalogue job, `deploy-staging` in CI) share the concurrency group `azure-staging`: one runs, the others wait. But GitHub keeps only **one** waiting run per group; when another one is queued, the waiting one is cancelled without ever starting (status "cancelled"). Seen on 2026-12-01: a Wikidata job waited behind "Start staging", then merging two PRs queued `deploy-staging`, which cancelled the Wikidata job.

So: start an Azure workflow only when no other one is waiting, and do not merge into `main` right after dispatching a job while something else still runs. Check with `gh run list -L 5` that nothing is "queued" or "pending".

Inside the database the pipeline lock lets only one writer run (imports, `migrate`, `persons`, `wikidata`, `person-names`, `renormalize`, `rederive-credits`, `rederive-sides`, `backfill-discs`, `link-unparsed`, `catalog-keys`, `merge-recordings`, `disc-candidates`, `merge-discs`); a second job started by hand in the portal fails at once with "another pipeline run ... is in progress".

## Database roles

Each environment's database has two logins, each in its own key vault secret:

| Role | Secret | Used by | May |
|---|---|---|---|
| admin (`postgres_admin` password) | `catalogue-database-url` | the job (`migrate`, imports and all other pipeline commands) | everything |
| `eerc_web` (`web-db-password`) | `web-database-url` | the website | log in and `SELECT` from schema `public` |

Terraform creates both passwords and secrets; the role `eerc_web` itself is created by `migrate` (`catalogue/db/web_role.py`), which reads its password from `CATALOGUE_WEB_DB_PASSWORD` and logs `web role ok`. `migrate` also grants `SELECT` on all tables and sets default privileges, so tables that later migrations create are readable without another grant.

- **New environment (production):** `deploy.sh <env> <image> --allow-empty` (Terraform apply → `migrate`, check `web role ok` in the job log → website deploy → smoke test, which reports the empty catalogue). The website's secret points at the role, so it cannot connect before `migrate` has run.
- **Rotate the website's password:** `terraform apply -replace=random_password.web_db` (new password in `web-db-password` and `web-database-url`), then `migrate`, which sets the new password on the role, then restart the website's revision so it reads the new secret (`az containerapp revision restart`). Between `migrate` and the restart the website cannot open new connections: do the three steps together and check afterwards that the pages load.
- **Locally** Compose connects the website as the owner `eerc`; the read-only role exists only where `CATALOGUE_WEB_DB_PASSWORD` is set.

## Domains

`eerc.eu` (main) and `eerc.app` (reserve) are registered at INWX since 2026-12-01, on INWX's own name servers; DNS records are managed in the INWX account. Both still point at INWX's parking page. The custom domain is attached to the production website only (phase 3). The website runs on Azure Container Apps, so the domain is added as a Container Apps custom domain with a free managed certificate (`azurerm_container_app_custom_domain` plus a managed certificate on the Container Apps environment). DNS at INWX then needs:

- `www.eerc.eu`: a CNAME to the production app's address (`eerc-web-prod.<environment>.swedencentral.azurecontainerapps.io`) and a TXT record `asuid.www` with the domain verification ID of the Container Apps environment;
- the apex `eerc.eu`: an A record to the environment's static IP and a TXT record `asuid` with the same verification ID (an apex cannot be a CNAME).

Staging keeps its generated `azurecontainerapps.io` address. Check once a year that auto-renew is on.

## Recovery (staging)

Staging's data can always be re-imported from the harvest folders. For a broken migration or import that should not be repeated from scratch, the server has 7 days of point-in-time restore (Azure portal: the server → Restore → to a new server; then point the key vault secrets `catalogue-database-url` and `web-database-url` at it; the restored server keeps the role `eerc_web`). The production runbook follows with phase 3.
