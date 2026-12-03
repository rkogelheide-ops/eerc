# Authority store: external reference data as an input

Status: draft for owner review, 2026-12-03 (builder check done). Follows the retro `docs/retros/2026-12-03-person-normalisation.md`
(PR #26) and its rule "External data is an input, not a live call" in `AGENTS.md`.

## Intent

Normalisation must not depend on external services while it runs. Today two pipeline steps
ask lobid and Wikidata live:

- `wikidata` (`catalogue/wikidata.py`): for the persons' GND, BnF, ISNI and Discogs IDs it
  asks Wikidata for the matching item, its other IDs and life dates, then merges them into
  `person` (`persons.apply_authority_rows`). About 168,600 Discogs IDs alone.
- `person-names` (`catalogue/person_names.py`): GND preferred names from lobid (after the
  names found in our own DNB records), Wikidata labels for the rest, then `link_by_name`.

What went wrong: runs took hours and depended on lobid's mood that evening; staging started
with an empty cache; the local cache (`D:\catalogue-data\wikidata_cache`, `.cache/...`) and
the Azure cache (Blob container `wikidata-cache`) know nothing of each other; and the
Wikidata cache stores whole batches of 200 IDs keyed by the SHA-1 of the batch, so one new
ID after an import shifts every later batch and almost everything is asked again (the
likely cause of the 5 h 45 min `wikidata` run on 2026-12-01).

The goal: one store of authority answers that every environment reads, filled by one step
that asks only for what is missing, so normalisation is fast, repeatable and offline.

## Goals

- One **authority store**: per ID, the authority's answer and the date it was fetched.
  Shared by staging, production and the laptop.
- One **fetch step** (`fetch-authorities`) that is the only code talking to lobid and
  Wikidata. It asks only for IDs missing from the store, plus entries older than a maximum
  age (owner decision: a growing store, refreshed by age, not dated full snapshots).
- `wikidata` and `person-names` become **read-only** on the store: no network. An ID not in
  the store counts as "not known yet" and is picked up after the next fetch.
- A one-time **takeover** of the existing caches (local and Azure), so the first fetch does
  not ask again what was already asked, as far as the old batch files allow.
- Runtime budget: a fetch after a normal import finishes in minutes. The one-time first
  fetch after the takeover may take several hours in all, but it runs per kind, saves every
  10 minutes and resumes, so no single execution needs more than 3 hours (half the job
  limit).

## Non-goals

- No GND bulk dump. With only new IDs asked, a fetch after an import is a few hundred lobid
  requests; downloading and parsing a multi-GB dump is not worth it. (Can be revisited if
  the store ever needs all of GND.)
- No Wikidata dump (over 100 GB).
- No automatic chaining of jobs (import → fetch → wikidata → person-names). The order stays
  in the runbook; the job workflow starts one command at a time, as today.
- No change to the linking or merge rules themselves.

## Anti-goals

- A normalisation job that silently falls back to a live request when the store lacks an ID.
- Each environment filling its own copy (that is approach 2 below, rejected).
- A store that two writers can overwrite with each other's older state.

## Approaches

1. **Shared map files in Blob Storage (chosen by the owner).** One file per kind of answer,
   keyed by ID, in the shared storage account. Only `fetch-authorities` writes; every other
   job downloads the few files and works in memory. Staging, production and the laptop read
   the same files. Risk: two writers at once; handled by a conditional upload (below).
2. **A table per database** (`authority_record`), filled by the same fetch step. SQL joins
   are convenient, but every environment, the laptop included, asks the services again.
   Rejected: it is what the retro wants to remove.
3. **Dated full snapshots** (like harvest folders). Fully traceable, but every refresh asks
   everything again. Rejected by the owner in favour of a growing store with refresh by age.

## Design

### Store layout

In the existing shared container `wikidata-cache` (rename not needed; the jobs already have
write access there), under a new prefix `authorities/`:

| File | Key | Value |
|---|---|---|
| `authorities/wikidata-by-gnd.json` | GND ID | list of matching items, `[]` if none |
| `authorities/wikidata-by-bnf.json` | BnF ID | same |
| `authorities/wikidata-by-isni.json` | ISNI (normalised, no spaces) | same |
| `authorities/wikidata-by-discogs.json` | Discogs artist ID | same |
| `authorities/gnd-names.json` | GND ID | lobid preferred name, `null` if lobid does not know it |
| `authorities/wikidata-labels.json` | QID | German label, else English, `null` if none |
| `authorities/gnd-failures.json` | GND ID | the last lobid error; the ID is asked again after 7 days (added 2026-12-03 after the staging rollout) |

Each entry: `{"v": <value>, "at": "YYYY-MM-DD"}` (date fetched). An item in the
`wikidata-by-*` lists holds the item's raw values: QID, every value of each scalar ID
property (GND, BnF, VIAF, MusicBrainz, Discogs), the ISNI list (normalised, no spaces) and
birth/death. Ambiguity is no longer dropped at fetch time but decided when the store is read
(see "Ambiguity" below).

One JSON object per file (like today's `gnd-names.json`), not one file per ID: thousands of
small blobs took minutes to list and sync. Expected sizes: a few MB for Discogs, the rest
far smaller.

Locally the files live in one folder (default `.cache/authorities/`, overridable), so the
same code reads them in a job and on the laptop.

### Fetch step: `fetch-authorities`

New command `python -m catalogue.authorities fetch` and job command `fetch-authorities`
(added to `catalogue/jobs.py` and the job workflow's options).

1. Download the store files (and remember their ETags).
2. Read the persons' IDs from the database (read only; end the transaction before any
   request, as `person_names` does). It holds no pipeline lock, so it can run while nothing
   else needs the database to be quiet; it never writes to the database.
3. Wikidata by ID, for GND, BnF, ISNI, Discogs: ask, in batches of 200, the IDs that are
   missing or older than the maximum age. Store the answer per ID, including `[]` for IDs
   with no item.
4. GND names: the GND IDs from the database **and** those that appear in the
   `wikidata-by-*` answers (the `wikidata` step will add them to persons later), minus the
   GND IDs whose name is in our own DNB records (that part of `person_names` stays and needs
   no store). Missing or old ones go to lobid as today (search in batches of 100, single
   requests for the rest). An ID that still fails after the retries is not stored, so the
   next fetch asks again (today's behaviour).
5. Wikidata labels: the QIDs of persons, and QIDs from the `wikidata-by-*` answers, that have
   no GND name. Missing or old ones in SPARQL batches of 200.
6. **Save during the run, not only at the end.** In a job the local copy is a temporary
   folder that is gone when the execution ends, times out (6 h) or is killed. So the fetch
   uploads each changed file every 10 minutes and at the end, each time only if its ETag is
   unchanged since the last download or upload (conditional upload, `if_match`). A killed or
   timed-out fetch loses at most 10 minutes of answers, and starting it again continues
   where it stopped, because everything stored is no longer missing.
   **On a conflict** (another writer changed the file): download it again, merge per ID
   keeping the entry with the newer `at`, and retry the upload; give up with a clear message
   after 3 conflicts in a row. (Builder check question; my call.)
7. Progress lines (`catalogue.progress.Progress`) per part, and a summary: asked, stored,
   failed, per kind.

**Maximum age:** entries older than 180 days are asked again (owner's example: "older than
6 months"). To keep the runtime bounded, at most a fixed number of old entries is refreshed
per run (my call: 20,000 per run, oldest first; missing IDs always come first and are not
capped). Both values are parameters.

**Where it runs:** in the pipeline (staging, later production). On the laptop the command
works too, but by the AGENTS.md rule a fetch from the laptop needs the owner's OK; the normal
laptop path is `pull` (below).

### Read-only consumers

- `wikidata` reads `wikidata-by-*` from the store instead of calling `wikidata.lookup`.
  IDs missing from the store are counted and reported ("not in store: n, run
  fetch-authorities"), not asked.

**Ambiguity.** Today `parse_bindings` drops a value when two items in the same SPARQL batch
share it, on every property. That depends on how IDs happened to fall into batches. With a
store there are no batches, so the rule becomes: a value of a property (GND, BnF, ISNI,
VIAF, MusicBrainz, Discogs) that occurs on two or more different items **among all items the
`wikidata` step reads in one run** is dropped from those items and reported as ambiguous, as
today. This is at least as strict as today (a superset of the batch scope) and no longer
depends on batching. (Builder check question; my call. It slightly changes behaviour, so the
test "same database result as today" compares against today's code run with one batch
holding all IDs, where both rules agree.)
- `person-names` reads `gnd-names` and `wikidata-labels` from the store; names from our DNB
  records stay as they are. Missing IDs are counted and reported like above.
- Neither job imports anything that opens a network connection to lobid or Wikidata. A test
  enforces this (e.g. the fetch functions raise inside these jobs).
- In Azure both jobs download `authorities/` before they start and upload nothing to it.

### Laptop: `pull`

`python -m catalogue.authorities pull [folder]` downloads `authorities/` from the shared
container into the local folder (the owner already has Blob Data Contributor on the shared
account and signs in with `az login`). Local `wikidata` and `person-names` runs read that
folder. This replaces the separate local caches.

### Takeover of the existing caches (one time)

A command `python -m catalogue.authorities takeover <old cache folders...>` builds the store
from:

- the Azure container's current content: the `wikidata` job's batch files
  (`<type>/<type>-<sha1>.json`), `person-names/gnd-names.json`, the per-ID files of the
  first person-names version (`person-names/gnd-<id>.json`, about 17,000) and
  `person-names/wikidata-<qid>.json`, and the label batches `person-names/labels-*.json`;
- the local caches (`D:\catalogue-data\wikidata_cache\{gnd,bnf,isni,discogs}`, about
  2,000 batch files, and the local person-names cache folder). The takeover runs on the
  laptop (`takeover --container <folders>`), where the owner can read the container and the
  local folders alike; no upload folder is needed (changed in the implementation plan).

What can be taken over:

- **Names and labels:** fully, they are per ID already (`null` = unknown included).
  Label batches yield the labels found; QIDs without a label are left missing.
- **Wikidata "found" answers:** the batch files do not contain the searched ID (the query
  selects `?item` and its properties, not `?key`). An item is filed under every value of
  the looked-up property it carries (all its GND values for `wikidata-by-gnd`, all
  normalised ISNI values for `wikidata-by-isni`, and so on).
- **Wikidata "no item" answers (`[]`):** not taken over. They cannot be read from a batch
  file (its name is only a hash of the batch), rebuilding the batches fails because each
  past run changed its own ID lists, and deriving them from `person.wikidata is null`
  would be wrong for persons created after the last run (`person` has no creation date).
  The first fetch asks them again. (Builder check question; my call.)

The takeover reports per kind how many IDs it took over. The fetch date of taken-over
entries is the file's date (blob or file modification time).

**First fetch after the takeover** therefore re-asks most "no item" IDs, above all about
145,000 Discogs IDs without a Wikidata item (168,625 Discogs IDs, 23,509 with Wikidata,
import report). That is a few hours, the size of the full `wikidata` run on 2026-12-01.
Because the fetch saves every 10 minutes and continues where it stopped, this is handled by
running it per kind (`fetch-authorities --kinds discogs`, etc.) and starting it again if an
execution ends before it is done; no execution has to finish everything.

The old files stay in the container until the new path has run once on staging; deleting
them is a later manual step in the runbook.

### Runtime budget and measurement

Per the AGENTS.md rule, the plan includes before any full run:

- the takeover's recovery counts (they decide how much the first fetch asks);
- a fetch on a sample (e.g. 2,000 IDs per kind) to measure requests per minute for lobid
  and Wikidata, and from that the first full fetch's runtime. If it exceeds 3 hours, split
  it by kind (one execution per kind) or raise the per-run cap step by step.

Steady state after an import: only the new persons' IDs are asked; expected minutes.

### Pipeline order (runbook)

After an import: `persons` → `fetch-authorities` → `wikidata` → `person-names` (→ other
steps as today). `docs/operations.md` and the job workflow's option list are updated; the
job workflow gets `fetch-authorities`.

### Tests

- Store: load/save, entry age, conditional upload (with the existing `tests/fake_blob.py`,
  extended for ETags if needed), merge after a conflicting upload.
- Fetch: only missing and old IDs are asked; cap on old entries; failed IDs not stored;
  GND IDs from Wikidata answers included; DNB-record names not asked.
- Consumers: `wikidata` and `person-names` produce the same database result from the store
  as today's code from the same answers; no network access; missing IDs reported.
- Takeover: found answers filed under every value of the looked-up property (ISNI
  normalised); names, labels and per-ID files taken over; no `[]` invented.
- Fetch persistence: periodic conditional upload; a restarted fetch skips what is stored;
  merge after a conflict keeps the newer entry per ID.

## Dependencies

- PR #26 (retro, `catalogue.progress.Progress`, the AGENTS.md data-run rules) is merged into
  `main` before implementation starts; the plan builds on that `main`. The owner merges #26
  once the person normalisation run on staging is done.

## Left to the builder

- Module layout (`catalogue/authorities.py` or a small package), and how `wikidata.py` and
  `person_names.py` are split into "fetch" and "apply" parts.
- How the ambiguous-ID information is kept in the store entries.
- How the conditional upload is done with the Azure SDK (`if_match` on `upload_blob`) and
  how `fake_blob.py` models it.
- Whether `pull` and the job download share one helper with `harvest_store.sync_down`.

## Calls I made (for the owner to check)

- Store in the existing `wikidata-cache` container under `authorities/`, not a new container.
- Maximum age 180 days, at most 20,000 old entries refreshed per run.
- `fetch-authorities` holds no pipeline lock and never writes to the database.
- Fetch from the laptop only with the owner's OK; the laptop normally only pulls.
- No GND dump.
- The fetch uploads every 10 minutes with a conditional check; on a conflict it merges
  (newer entry per ID wins) and retries, up to 3 times.
- Ambiguity is decided over all items read in one run, not per batch.
- The takeover does not recover "no item" answers; the first fetch asks them again, split
  per kind and resumable.
- New option `--kinds` on `fetch-authorities` to run one kind per execution.
