# Retro: person normalisation, pass 1 (2026-12-01 to 2026-12-03)

Design: `docs/superpowers/specs/2026-12-01-person-normalization-design.md`. Code: PR #23, fix PR #24.
The rules that came out of this retro are in `AGENTS.md`, section "Data runs, external data and the database".

## Outcome

The result is good: 0 wrong links in 394 hand-checked credits, and 62 % of the DNB-only
recordings now have at least one linked person (before: 0). Getting there took two days,
and almost all of the time went into infrastructure and process, not into the rules.

## Timeline (CET)

| When | What happened |
|---|---|
| 12-01 17:30 | Design and plan approved: 9 tasks, subagent-driven, each task reviewed by a fresh reviewer |
| night | DNB credit parser needed 5 fix rounds; the usage limit stopped work around 03:20 |
| 12-02 13:41 | Owner asks why external services are queried at all, since the raw data is there. Task 9 is rebuilt to read GND names from DNB records. It turned out that only 17 names come from DNB records and 17,078 still from lobid |
| 15:14-17:20 | Dress rehearsal on the full local database: about 75 min re-derive, laptop saturated (Docker DB with 3.8 GB RAM); agents' exploratory queries ran at the same time, one hung |
| 17:05 | First runtime review, after the full run: six optimisations, e.g. all 3 million credits were rewritten instead of only the changed ones |
| 18:31 / 18:40 | PR #23 opened and merged 9 minutes later, although a local timing run was meant to come first |
| parallel | The timing session ran without its cache (Git Bash rewrote the cache path) and clashed with other sessions on the local database |
| 19:50 | GitHub Actions outage: no CI run for the merge commit, so the deploy gate refused; two commits went to `main` without a PR |
| 20:12 | The deploy ran migration 007, which rewrote hundreds of thousands of `mention_person` rows and locked credit pages, on a 1-vCore server |
| 20:25 | `person-names` failed after 1 min: the migrate job had rolled back 007/008 since PR #21 although the deploy was green (fixed in PR #24) |
| 21:04-22:06 | `person-names` on staging ran without a cache against a flaky lobid (HTTP 500) and without progress output. After about an hour Azure throttled the status polls (429): the workflow went red while the job kept running, and the concurrency lock was released |
| 12-03 07:19 | The local name cache (17,126 files) uploaded to Azure by hand; `person-names` restarted. `rederive-credits` still to come |

## What went wrong, and what we do instead

### Where data is processed
The same full run happened three times: as a local dress rehearsal, as a local timing run
and on staging. The owner's intent was: develop features locally, work with the data in
the pipeline.

From now on, rules are developed locally against samples and the hand-checked review sets.
Full-data runs happen only in the pipeline, and staging is the dress rehearsal for prod. If a
full local database is needed, it comes from a staging dump (open item: a dump job to Blob
Storage) instead of a local re-run.

### External data
lobid and Wikidata were queried live on every run and in every environment, with a cache
that lived only in that environment. Staging therefore started cold and depended on how
lobid behaved that evening (empty-cache name fetch: 851 s in the morning, 2,652 s in the
evening). The Wikidata job on 12-01 ran into the same problem (more than 5 h 45 min). The
redesign around "the names are in the raw records" was made before anyone counted.

From now on, external reference data is an input like a harvest. It is fetched in its own
step into a snapshot that every environment reads (preferably from bulk dumps, e.g. the
GND dump of the DNB), refreshed on a schedule and not per deploy or per run. Normalisation
reads only the snapshot. Assumptions about the data are counted before a redesign.
Next step: a small design for this snapshot before the next normalisation.

### Database load during tests and runs
Parallel sessions shared `db-test` and broke each other's test runs. Agents ran heavy
queries on the full database while a big run was writing; one query hung and could not be
cancelled from the agent. Azure has a pipeline lock; locally there was nothing.

From now on: own Compose project per worktree or session for tests (`-p`), a
`statement_timeout` on agents' exploratory queries, and a look at `pg_stat_activity`
before a heavy run.

### Deploy and job duration
A mass update sat in a migration and so in the deploy. The migrate rollback bug was found
only on staging, because no test checked that the migrations were still there after the
lock was released. Runtime was measured and optimised only after a full run. The GitHub
workflow acted as the watchdog of a multi-hour job and failed itself.

From now on: migrations change the schema only, and backfills are batched, resumable jobs.
A runtime estimate from a 10,000-row sample goes into the plan, and a job stays below half
of the 6-hour limit. Long steps log progress. `run_job.sh` polls less often and retries
throttled status requests.

### Process
- Too big a batch: parser, linking, re-derive, website and display names went into one PR.
  The owner's "coarse first, refine later" came at the end of day two. A v1 with only the
  DNB parser and authority links would have reached staging in half a day.
- Review depth was the same everywhere (5 rounds on the parser). Review depth should follow
  the risk: thorough on linking, because wrong links do harm, and lighter on display.
- Progress was not visible: about ten "status?" questions, "I've lost the overview", and
  contradicting statements about the bottleneck. Long runs report on their own.
- Intentions got lost: the merge came before the timing run, and there were direct pushes
  to `main` during the outage. Acceptable in an emergency, but say so explicitly.

## What worked
- The hand-checked review sample as the acceptance test.
- Re-deriving credits from stored payloads, without a new harvest or import.
- Resumable, batched writes.
- The rollout runbook in `operations.md`.
