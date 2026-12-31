# Agent instructions

Instructions for AI coding assistants (GitHub Copilot, Claude Code, Codex, Cursor, ...) working in this repository.

## Project

EERC, a catalogue of early recordings (package `catalogue/`): importers for the harvested sources, PostgreSQL storage with SQL migrations (`catalogue/db/`), and a read-only Flask website (`catalogue/web/`). Locally everything runs in Docker via `compose.yaml` (Compose project `eerc`; `docker compose up -d --build`, website at http://localhost:5001). Tests: run only the targeted tests a change needs (see "Which tests when" below); the full suite runs in CI. See `README.md` for setup, import commands, configuration and URLs, and its section "Azure: staging" plus `docs/operations.md` for the Azure environment. Never start Azure workflows, Terraform applies or anything else that creates resources or costs money without the user's OK.

- The local `catalogue` database holds a full build (several GB; a rebuild takes about 3 hours). Never run `docker compose down -v`, `docker volume prune` or anything else that removes the volume `eerc_db-data` without the user's explicit OK.

- Project language is English: code, comments, commit messages and docs.
- Reply to the user in the language they write in.
- Configuration comes from environment variables (`APP_ENV`, `CATALOGUE_DATABASE_URL`, `HOST`, `PORT`). Do not hard-code environment-specific values.
- Branches: `main` is the trunk; work happens on feature branches merged into `main`. There is no `staging` branch; staging is an environment.

## Data runs, external data and the database

Lessons from the person normalisation (see `docs/retros/2026-12-03-person-normalisation.md`).

- **Where data is processed.** Rules (parsers, linkers, normalisers) are code and are developed locally against samples and the hand-checked review sets. Full-data runs happen in the pipeline (staging, later prod), not on the laptop. Do not start a full run on the local `catalogue` database without the user's OK; say how long it will take first.
- **Runtime before full runs.** Every data step gets a runtime estimate before it runs on all data: run it on a sample (about 10,000 rows), extrapolate, and put the numbers in the plan. A pipeline job must stay below half of the 6-hour limit; split it otherwise. Write only rows that changed, so a repeat run is cheap.
- **Migrations change the schema only.** No mass `update`/backfill in a migration: migrations run in every deploy and lock tables. Backfills are separate, batched, resumable jobs. Keep migrations backward compatible (add first, remove later).
- **Long steps report progress.** A step that can run longer than a few minutes logs progress with `catalogue.progress.Progress` (done/total, time left).
- **External data is an input, not a live call.** Do not add per-run lookups against external services (lobid, Wikidata, ...) to a normalisation step. Fetch reference data in its own step into a cache or snapshot that every environment can read, and let normalisation read only that. Before redesigning around an assumption about the data (e.g. "the names are in the raw records"), count it with a query.
- **One heavy database user at a time.** Before a long write or a heavy query on the local `catalogue` database, check `pg_stat_activity` for other long-running queries and ask the user if there are any. Exploratory queries from agents set `statement_timeout` (e.g. `set statement_timeout = '60s'`) and are cancelled when no longer needed.
- **Tests in parallel sessions.** Several sessions share `db-test` under the Compose project `eerc` and break each other's runs. In a worktree or a parallel session, run the tests under an own project name: `docker compose -p eerc-<worktree> run --rm test` (the test service only needs `db-test`, so this never touches the `catalogue` database).
- **The full suite runs in CI, not on the laptop.** Locally it takes about 2 hours, CI runs the same suite on every push in 5-7 minutes (#338). Which tests to run locally: see "Which tests when".

## Changing data rules

For every change to parsers, normalisers, linkers or merging that shifts build results (always "normal", see "Change size"). Learned on 2026-12-26 with #109, #278, #364 and #365.

1. **Numbers before code.** The issue has "Done when" criteria with numbers before the first line of code.
2. **Measure offline first.** Run the rule on extracts of the current build, not in a build and not with heavy queries (#366). For person rules this is the report of `python -m rebuild lab-persons`, for disc rules that of `lab-discs`, for the works of recordings and disc sides that of `lab-works` ("Rule lab" in `docs/pipeline.md`). The design states what is gained, changed and lost, and what the build is expected to show.
3. **Check it against known answers.** Measure the agreement on cases whose answer is known but hidden from the rule. Then a fresh agent that did not work on the rule checks 100 random changes against the raw records; at most 3 may be wrong, unless the issue sets another limit.
4. **Name the place in the build.** The design says which later steps use the result, and which earlier steps would have needed it.
5. **Several rules, one build.** Each rule is measured on its own; the build starts when all planned rules are merged.
6. **Stop after the build.** Evaluate it with the checklist in `docs/pipeline.md` before the next rule starts. Compare with the forecast from step 2; the result decides what comes next.

## Which tests when

The full suite (`docker compose run --rm test` without arguments) takes about 2 hours locally and is **never** run locally without the user's OK. CI runs it on every push to a pull request in 5-7 minutes; that run is the "full suite" for every change (#348).

| Step | What to run |
|---|---|
| While working (TDD red/green, after each edit) | The one test file you are changing, or one test with `-k`. |
| Before a commit or "done" | The targeted test files of the touched area (table below), once. |
| Before the PR is merged | Nothing locally: push and wait for green CI. |
| Review fixes | Only the test files the fix touches. |

This also covers the test runs the superpowers skills ask for (`test-driven-development`, `verification-before-completion`, `subagent-driven-development`, reviewer agents): "run the tests" there means the targeted tests above, never the full suite. A subagent gets the exact test command in its prompt.

How to run them:

- DB-free unit tests, without Docker: `.venv/Scripts/pytest tests/unit/catalogue/test_x.py` (macOS/Linux: `.venv/bin/pytest`).
- DB and browser tests, in Docker: `docker compose run --rm test pytest tests/integration/catalogue/test_x.py`. First check `docker ps` for another session's `db-test` and wait or ask if one is running; in a worktree use `-p eerc-<worktree>`.

Changed area to test files (start narrow; widen only if the change crosses areas):

| Changed | Tests |
|---|---|
| Parsers, normalisers, linkers (`catalogue/*.py` logic) | Matching file in `tests/unit/catalogue/` (and `tests/unit/test_matrix*.py` for matrices); the DB test of the job that uses it, if any, in `tests/integration/catalogue/` |
| Works logic | `tests/unit/catalogue/works/`, then the touched file in `tests/integration/catalogue/works/` |
| Website routes, queries, templates (`catalogue/web/`) | `tests/unit/catalogue/web/`, then the page's file in `tests/integration/catalogue/web/` (e.g. `test_web_person_page.py`) |
| Browser behaviour (JS, layout, keyboard) | The touched test in `tests/e2e/catalogue/test_web_browser.py` with `-k` |
| Migrations (`catalogue/db/`) | `tests/integration/catalogue/test_migrations.py` plus the DB tests of the touched tables |
| Build pipeline, rebuild stages | Matching file in `tests/rebuild/` and `tests/integration/catalogue/test_pipeline.py` |
| Workflows, infra, config | `tests/unit/test_workflows.py`, `test_deploy_workflows.py`, `test_infra_*.py`, `test_gunicorn_config.py` |
| Docs only | No tests. |

## Change size: small or normal

Every change is classified before any code is touched. The first reply on an issue starts with one line, e.g. `Classification #123: small, because it is a one-line template fix with an obvious cause.` (in the user's language). The user corrects it with one word if needed. When in doubt, classify as normal and say why.

**Small** means all of these hold:

- The cause is clear and there is one obvious way to fix it, with no decision for the owner.
- At most about 50 lines of production code in at most 3 files (tests do not count).
- No migration, no new dependency, no new page or route.
- No change to data rules (parsers, normalisers, linkers, merging) that shifts build results. Those need counts first and are always normal.
- Easy to revert.

Everything else is **normal**.

| | small | normal |
|---|---|---|
| Design and plan | none; 2-3 sentences in an issue comment on what and why | counts if data is involved, design doc (`superpowers:brainstorming`, `docs/superpowers/specs/`), plan (`superpowers:writing-plans`, `docs/superpowers/plans/`), then **wait for the owner's OK** before code |
| Review | none | fresh reviewer agent (`superpowers:requesting-code-review`) before the PR |
| Tests | targeted tests only ("Which tests when"); CI runs the full suite | targeted tests while working; the full suite **once** before the PR, as the green CI run on the final commit |

The length of the design doc scales with the change: a few paragraphs are fine for a modest change. A detailed briefing from the owner is input for the design, not the approval.

## Backlog and ticket references

The backlog lives in GitHub issues of `rkogelheide-ops/eerc`, not in the repository. Every issue has an area label (`area: matrix`, `area: persons`, `area: works`, `area: discs`, `area: sources` for the importers and source-specific parsing, `area: web`, `area: infra`, `area: observability`) and a type label (`bug` for wrong data or behaviour, `enhancement` for something new or better, `question` for a decision or an open question to investigate); `owner decision` marks issues that wait for the owner. Every issue also has exactly one track label for the direction it serves: `track: sources` (new catalogues and fuller harvests of existing sources), `track: features` (what users see and can do: website, search, API, AI), `track: quality` (normalisation, linking, merging) or `track: ops` (infrastructure, build, performance, operations, docs).

- **Every change has an issue.** Before starting work, find the issue (`gh api 'repos/rkogelheide-ops/eerc/issues?state=open&per_page=100'`) or create one with a short English title, a description of the goal and the matching labels. Ask the user if it is unclear which issue a task belongs to.
- **Issue descriptions follow the templates** in `.github/ISSUE_TEMPLATE/`: a task has `Goal`, `Context`, `Approach`, `Done when`; a decision has `Goal`, `Options`, `First step`, `Decided`. Sections that do not apply are left out.
- **Group and link with GitHub's own features, not only prose.** A larger goal that is split into several issues becomes the parent with sub-issues (e.g. #100 for the normalisation work measured against the reference questions). An issue that cannot start before another one is done gets a "blocked by" dependency (`gh api -X POST repos/rkogelheide-ops/eerc/issues/<n>/dependencies/blocked_by -F issue_id=<id of the blocking issue>`). Milestones mark stages such as "Production launch". Related issues that are neither are linked in the text.
- **Commits** name the issue in the message, e.g. `Parse Columbia US run-out matrices` plus a line `Refs #54`. **Pull requests** name it in the description: `Closes #54` when the PR finishes the issue (GitHub closes it on merge), `Refs #54` otherwise. The workflow `ticket-reference.yml` fails a pull request whose description or commits (merge commits excepted) name no issue. Locally, `git config core.hooksPath .githooks` enables the same check for commits.
- **No open to-dos in Markdown.** Follow-ups, open questions and ideas go into new issues, not into plans, specs, reports or handoff notes. Specs and reports may say what was decided and link the issues that carry the rest. Checkboxes in plans under `docs/superpowers/plans/` are step lists for the implementer, not the backlog.
- Progress, findings and decisions that matter later go into an issue comment, so the issue tells the whole story.

## Workflow: sync with GitHub

The user works on this project from several devices. When the user says "sync", "save and upload", "hochladen", "speichern", "aktualisieren", "neuesten Stand holen", or similar, bring the current branch in line with GitHub in both directions:

1. **Check the state**
   - Run `git status --short --branch` and `git remote -v`.
   - If there is no `origin` remote, stop and tell the user.
   - If a merge or rebase is already in progress, stop and explain. Do not continue it on your own.

2. **Commit local changes (if any)**
   - Review what changed: `git status --short`, `git diff`, `git diff --cached`.
   - Never commit secrets or local data: `.env`, `*.db`, `*.tfvars`, `*.tfstate` (Terraform variable files and state can contain secrets and IDs), credentials, tokens, `.venv/`. They are in `.gitignore`. If such a file shows up anyway, leave it out and tell the user.
   - Stage with `git add -A` (after the check above), then commit with a short English message in imperative mood that says what changed, e.g. `Add delete confirmation to item list`, and a line `Refs #<n>` for the issue the work belongs to (see "Backlog and ticket references"; ask the user if no issue fits). One commit for the whole batch is fine.

3. **Get the latest state**
   - Run `git pull --rebase`.
   - On conflicts: run `git rebase --abort` so nothing is lost, and tell the user which files conflict. Do not resolve conflicts silently.

4. **Upload**
   - Run `git push`. If the branch has no upstream yet, use `git push -u origin <branch>`.
   - Never use `--force`.

5. **Report**
   - One or two lines: what was committed (or "nothing to commit"), whether new changes came from GitHub, and whether the push succeeded.
   - If `requirements.txt` changed in the pulled commits, remind the user to run `.venv\Scripts\pip install -r requirements.txt` (macOS/Linux: `.venv/bin/pip install -r requirements.txt`).

Sync only the branch that is checked out. If Git asks for a login, tell the user to run `gh auth login`.
