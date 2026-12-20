# Stable public IDs across rebuilds (design)

Issue: #199. Status: design, for the owner's approval.

## Intent

Every build produces the whole catalogue again from the raw harvests (#195), and today every build hands out its IDs afresh. The website's URLs are those IDs (`/disc/<id>`, `/recording/<id>`, `/person/<id>`, `/work/<id>`), so a link to an EERC page, and later a citation or a DOI, would point at something else after the next build. Production is not live yet and staging is behind a login, so there are no public links today. This is the moment to make IDs stable before the first public link exists.

## Goals

- Two builds in a row from the same raw data give every disc, recording, person and work the same ID.
- After a rule change, a group keeps its ID as long as it is recognisably the same group, even if it gained or lost members.
- An ID whose group is gone redirects to the group that took most of its members. An ID with no successor at all says so with "410 Gone" instead of a bare 404.
- No number is ever handed out twice.
- Every build reports per kind how many IDs it carried over, how many are new, redirected or gone.

## Non-goals

- Carrying over today's IDs is not required (#199 context). The first build with the registry keeps the IDs of the schema that is live at that time, because that is cheap (see "First build").
- The same IDs in staging and production: each environment keeps its own registry (owner, 2026-12-20). Production's registry is the one that counts publicly. Staging tests the mechanism. A staging link may lead to another page in production.
- Stable IDs for record pages: `/entry/<source>/<external_id>` is already a natural key.
- Hand decisions (link_decision, work_link_decision) stay out of scope here, as in the rebuild (#195).

## Anti-goals

- A second kind of ID next to the internal one (a `public_id` column): every query, link, the prerender and the search would need to know which one to use, for years.
- A registry that keeps the same ID only when a group is unchanged. Discs gain records with every harvest, persons gain authority IDs with every Wikidata refresh, local work keys change with every normalisation rule. An exact-anchor-only registry would turn ordinary growth into broken links.
- A slow build: the new step must stay well inside the job limits (AGENTS.md: half of 6 hours per job; the staging build parts take 15/25/13 min today).

## Constraints

- The website reads the schema `live`. A build writes into `build_<n>` of the same database and is swapped live at the end (`rebuild/db.py`). The previous live schema is readable during the whole build.
- Migrations change the schema only (AGENTS.md). The new step works inside the build schema and in `core`. `core` already holds `build_state` and survives every swap.
- Natural keys exist for every member: record `"<source>:<external_id>"`, mention `"<record>#<n>"`, credit `"<mention>/<position>"` (`rebuild/keys.py`). They are the same in every build.
- Sizes on the local full build 13: mention_person 5.0 M, mention 1.56 M, mention_work 1.41 M, discs 946 k rows (732 k holding records), recordings 850 k, works 751 k (348 k with GND, 403 k with a local work key), persons 213 k.
- The laptop's Docker has about 3.8 GB RAM, so in-memory work happens one kind at a time.

## Approaches

Three ways to bring registry numbers into a build were considered (owner picked 1, 2026-12-20):

1. **Renumber at the end of stage B (picked).** A new step matches every group of the build with the registry and writes the registry's ID into the primary keys and every column that refers to them. The website, prerender, search and figures stay unchanged. The cost is mass updates, up to 5 M rows. They are cheap because they run before the deferred indexes are built, and they are measured on a sample first.
2. **A separate `public_id` column.** No primary key is rewritten, but the whole website moves to a second ID: two notions of ID forever (anti-goal).
3. **Take the ID from the registry when a group is created.** Groups are final only late: persons merge in B2, recordings across label families in B4, discs form in B5. Every step would need to know the registry.

**Matching.** The prototype's sketch matched by an exact anchor stored in the registry (`docs/rebuild-prototype-report.md`, "Sketch: persistent ID registry"). This design keeps the anchor where it is stable (matrix key, GND ID, work key, authority IDs) and adds matching by shared members (records, mentions, credits) for everything the anchor misses. The members of the IDs handed out last time are read from the previous build, which is still the live schema while the next build runs. So the registry does not need to store millions of member rows.

## Design

### Where the IDs live

In schema `core` (created on demand, like `core.snapshot_*`):

- `core.id_registry (scope text, kind text, id bigint, first_build int, last_build int, redirect_to bigint null, primary key (scope, kind, id))`. `kind` is one of `disc`, `recording`, `person`, `work`. An ID is **active** if `last_build` is the scope's current build (`id_state`). It is **redirected** if `redirect_to` is set, and **gone** if neither applies. `redirect_to` keeps the target it was given, as history. Chains are resolved when redirects are written (step 7).
- `core.id_counter (scope text, kind text, next_id bigint, primary key (scope, kind))`: the high-water mark per kind. Numbers below it are never handed out again.
- `core.id_state (scope text primary key, build int)`: the build whose IDs the registry reflects, i.e. the last build of the scope that was swapped live.
- `core.id_plan (scope text, build int, kind text, id bigint, action text, redirect_to bigint null)`: the registry changes a build has worked out but that are not live yet (see "When the registry changes").

`scope` is `all` for full builds (`--all`) and the sample's name for a sample build, as in `core.build_state` (`<stem>@<n>`). A sample build can never touch the IDs of the full catalogue (see "Sample builds").

Every environment's database has its own `core`, so every environment has its own registry.

### The build marker

`create_build_schema` writes a one-row table `build_info (scope text, build int)` into every new build schema. It travels with the schema through the swap, so `live.build_info` and `previous.build_info` always say which build they are, including after a manual rollback by renaming schemas (docs/operations.md). A live schema from before this change has no `build_info`. It counts as a full build with number 0.

### Which rows get an ID

A **public group** of a kind is every row of `disc`, `recording`, `person` or `work` in the build that is not the `old_id` of a row in its own redirect table. These are the rows that can have a page of their own. Rows that exist only inside a build are no public groups. Examples: the one disc per record that stage A creates before B5 groups them, and persons merged away in B2.

### The new step `ids`

The step runs after B5 and before `indexes` in `rebuild/build.py` (`STEPS = (..., "B5", "ids", "indexes", ...)`). Like every step, it is recorded in `core.build_state` and resumable. It runs one kind at a time:

1. **Members of the old and new groups, by natural key.** In SQL, joining the build schema and `live` on the natural keys:
   - disc: record keys (`source_record.disc_id`)
   - recording: mention keys (`mention.recording_id`)
   - work: mention keys of links that are not rejected (`mention_work`, `status <> 'rejected'`)
   - person: credit keys (`mention_person.person_id`)

   The result is a list of candidate pairs (old ID, new group, shared members, members of old, members of new). Only the IDs that are active in the registry count as old IDs.
2. **Anchor pairs.** These are added as candidates of the highest rank:
   - recording: equal `matrix_key`
   - work: equal GND ID, else equal `work_key`
   - person: at least one equal authority ID (gnd, wikidata, bnf, discogs, sbn, viaf, musicbrainz, one of the ISNIs)

   Discs have no anchor beyond their members.
3. **Assignment** (in Python, a pure function so it can be unit-tested). Pairs are sorted by anchor match first, then shared members (descending), then old ID (ascending, so the older number wins). They are assigned greedily one to one: every old ID goes to at most one new group, and every new group takes at most one old ID. A pair without an anchor qualifies only if the shared members are more than half of the old group's members or more than half of the new group's. This keeps a disc that lost one of ten records, and lets a large group that absorbed a small one keep the large one's number.
4. **New groups** that took no old ID keep their build ID. It is already a fresh number (see "Sequences").
5. **Old IDs left over** redirect to the new group that holds most of their members, with ties going to the lower new ID. Without any shared member they are **gone**.
6. **Renumbering in the build schema.** A mapping table (build ID → registry ID) holds only the carried-over groups. Every column that holds an ID of the kind is updated from it. The column list comes from the foreign keys in `pg_constraint` plus a short fixed list of columns without a foreign key: the `old_id` of the redirect tables, `person_conflict.person_ids` (array), `link_decision.recording_id`, `work_link_decision.work_id` and `work_recheck.work_ids` (array). The foreign keys that point at the table are dropped for the update and created again from their saved definitions.
7. **Redirects.** These rows go into the build's redirect tables:
   - every redirect from step 5
   - every redirect the registry already holds from earlier builds, with each target resolved to its current active ID (a chain 5 → 7 → 9 is written as 5 → 9). If the chain ends at an ID that is gone now, the old ID is gone too (410), not redirected to a dead end.

   The build's own internal redirect rows (from stage A discs and merged recordings) stay as they are.
8. **Gone IDs.** A new table `id_gone (kind text, id bigint, primary key (kind, id))` in every catalogue schema (migration, schema only) receives the gone IDs of all builds so far. The website's `resolve_id` path answers 410 with a short page ("This entry was removed from the catalogue") instead of 404 when the ID is in `id_gone`.
9. **Registry plan.** In the same transaction as the renumbering, the step writes its registry changes to `core.id_plan` (scope, build n), replacing any earlier plan of the scope:
   - carried-over IDs: `last_build = n`
   - new IDs: a new row with `first_build = last_build = n`
   - redirected IDs: `redirect_to` set
   - gone IDs: left as they are

   `id_counter` moves at once, not with the plan, to the highest ID any row of the kind has in the build, internal rows included. So no number seen in any build comes back, swapped or not.
10. **Report.** The step returns and logs per kind: groups, carried by anchor, carried by members, new, redirected, gone, and the carry-over rate (carried / active IDs before). This lands in the build's result JSON next to the other steps.

### When the registry changes

The registry changes only when a build goes live. `swap()` applies the build's `id_plan` to `id_registry` and sets `id_state` to the build, in the same transaction as the schema renames (all in the same database). A build that stops after `ids` and is never swapped leaves the registry as it was. The next build of the scope overwrites its plan. Its numbers stay burnt through `id_counter`, but they were never public. `--resume` of a build whose `ids` step is done keeps its plan as it is.

### Sequences

When `create_build_schema` creates `build_<n>`, the sequences of `disc`, `recording`, `person` and `work` are set to start at the scope's `id_counter.next_id` of their kind. Every ID the build hands out is then above every registry ID. Renumbering a group down to its registry ID can never collide with another row, and a new group's build ID is already a fresh public number.

A build schema created before this change has no `build_info` and sequences that started at 1. Step `ids` refuses it with a message to start a new build number.

### First build

The first registration happens in `create_build_schema`, before stage A, so the sequences can start above it. If the scope's registry is empty and a `live` schema of the same scope exists (for `all`: also a live schema without `build_info`), it registers every public group of `live` with its present ID (`first_build = last_build =` live's build number, 0 for a schema from before this change). It sets `id_state` to that build and the counters above live's highest IDs. Then the build runs as usual. Locally and on staging the first registry build therefore keeps today's IDs. On a database without `live` (a new production), the counters start at 1 and the build's own IDs become the registry.

### Rollback

`id_state` names the build the registry reflects. If `live.build_info` names another build of the scope (someone renamed `previous` back to `live`), step `ids` logs a warning and matches against `live` as it is. IDs that only the rolled-back build had are then redirected where their members went, or gone. No number is reused.

### Sample builds

A sample build keeps its own registry under its own scope. Step `ids` matches against `live` only if `live.build_info` is a build of the same scope. Otherwise it registers fresh IDs for the sample. A full build refuses step `ids` if `live` is a sample build (someone swapped a sample into the catalogue database): the message says to swap a full build back first. The full catalogue's registry cannot be emptied by a sample run. The runtime measurement (two sample builds in a row) runs in a `*_test` database, as `rebuild_url` allows.

### Tests

- Unit: the assignment function. Cases: equal input; a group gains or loses members; a split, where the larger part keeps the ID; a merge, where the older number wins and the other redirects; a group without any successor, which becomes gone; anchor beats overlap.
- Integration (test database, existing rebuild test samples): two builds in a row from the same sample give equal IDs for every group and carry-over 1.0. A build after a simulated rule change (e.g. a record removed from the sample) keeps the surviving IDs, redirects the vanished ones and serves 410 for a gone ID.

### Runtime

Before the full run, the plan measures the step on a sample of about 10,000 records (two builds in a row) and extrapolates it to all data (AGENTS.md). Expectation: matching joins about 5 M credit keys once; the updates touch about 9 M rows without secondary indexes. That should take minutes locally, but the measured numbers decide. If the step is too slow for one staging job part, it is split by kind with `--until`.

## Left to the builder

- The exact SQL for members and candidate pairs, and whether the join runs in one statement per kind or in batches (memory on the laptop).
- How the foreign keys are dropped and created again, and in which order the tables are updated.
- Progress logging (`catalogue.progress.Progress`) where a kind takes longer than a few minutes.
- Wording and template of the 410 page, in all website languages.
- Documentation: a short section in `docs/operations.md` ("Build the catalogue") on the registry, the report and the rollback warning.
