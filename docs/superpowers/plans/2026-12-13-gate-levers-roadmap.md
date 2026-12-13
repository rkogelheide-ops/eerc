# Launch-gate levers: roadmap for the open data-quality issues

> **For agentic workers:** this is a roadmap across several subsystems, not a task-by-task implementation plan. Each package below gets its own spec and plan (superpowers:brainstorming, then superpowers:writing-plans) in its own worktree when it starts; #102 already has one. Checkboxes mark the order of work for the implementer, not the backlog.

**Goal:** Fix as many as possible of the issues behind the three weak spots of the launch gate (#100, #174): hits on the wrong work, too few rows found, performers not linked, without colliding with #77 and #67, which run in other sessions.

**Issues in scope:** #126, #140, #171, #172, #120 (works); #131, #60 (matrix); #153, #154, #155 (sources); #102, #120 (roles).

**Baseline:** gate run of 2026-12-13 on works-5, local (`python -m catalogue.gate`, results in `D:\catalogue-data\reference\gate\run-2026-12-13\`). The figures 38 % / 34 % / 51 % come from the first baseline of 2026-12-11; the gate now measures A1 (Tab. 8) at 72 % on the piece, 52 % performer linked and 23 % missed although held.

## Findings that change the plan

Read from `rows.csv` of the gate run and from samples of the local database (2026-12-13).

1. **"Performer not linked" is mostly person linking, not roles.** Of 151 found rows, 78 have no linked performer. In almost all of them the side has **no linked person at all**, not a wrongly classified one. DNB performer credits come from free text without authority IDs ("Mr. Affre, Tenor der Großen Oper", "Bernhard Bötel mit Orchesterbegleitung") and are never linked:

   | DNB credits (1 % sample) | linked |
   |---|---|
   | `performer` | 47 % |
   | `vocal` | 64 % |
   | `ensemble` | 0 % (Berliner Philharmoniker 1,478 credits, none linked) |

   43 % of BnF mentions carry no credit at all (performers only in the statement of responsibility). Discogs credits are linked to 100 %.
   So #102 and #120 do **not** move the performer measure much. They matter for E (composer as performer, already 5 of 6) and for R4/R7/R8. The real levers are #136 (persons without authority ID to the GND), #64 (ensembles as entities) and #122 (BnF credit phrases), none of them in the screenshot. **Owner decision:** add them to this roadmap (package G) or not.

2. **"Wrong work" is mostly the parent opera.** Of 40 found rows off the piece, about 17 land on the opera (Rigoletto 7844, Madama Butterfly 70529, Die Dollarprinzessin 75995) via `parent_only`. Titles such as "Rigoletto : Comme la plume au vent", "Eines Tages sehen wir : Madame Butterfly" or "Un di, se ben rammentomi : Rigoletto" find the opera but not the aria, because the aria title is a translation or a variant the GND part does not carry. That is #140 point 3 and #70, not #126 (#126 is only about how the website shows parts). About 8 rows are false merges by matrix key (Affre "Comme la plume au vent" → "Mighty lak' a rose", Prince's Band), so the matrix package helps here too. Others are local duplicates ("La plume au vent", #140 point 1) and GND duplicates (#172).

3. **"Too few found" is mostly holdings.** Of 333 missed rows, 254 have no candidate in our data (not held, so only new records help: #153–#155). 24 are held but missed; their keys show the matrix problems: suffix letters and catalogue-number shapes on HMV/Gramophone (`1630b`, `2863 R`, `2-52696`, `X-1555`), Odeon/Lindström prefixes (`xB 4578`, `xBo 2177`, `Mo 511`), labels as their own family (`label:29`, `generic:lyraphon`). That is #131 and #60.

## Constraints from the parallel sessions

- **#77 (Discogs sides)** changes `catalogue/importers/discogs.py`, adds migration 021 and the job `rederive-sides`, then re-derives credits and rebuilds works. Anything that reads Discogs titles or credits (#140 point 2, #171, #120 backfill) runs **after** #77's local run, so it counts on the new sides. #171 is postponed until after #77 by owner decision.
- **#67 (works test list)** may touch the matching in `catalogue/works/` (#180, #182). Packages B, D and E ask that session which files it changes before they start.
- **One heavy database user at a time.** The local runs below queue behind #77's run in the stated order; check `pg_stat_activity` before each.
- **Tests per worktree** under their own Compose project (`docker compose -p eerc-<worktree> run --rm test`), not while an `eerc-catalogue-run-*` container runs.
- **Runtime before full runs:** each package measures its run on a sample of about 10,000 rows and posts the estimate on its issue before the full run.

## Packages and order

| Package | Issues | Code can start | Local run | Gate measure it moves |
|---|---|---|---|---|
| A Matrix | #131, #60 | now | after #77 run | missed although held, false merges (on piece, performer) |
| B GND duplicate works | #172 | now | after A | on piece (one work instead of two), F3 |
| C Roles | #120, then #102 | now | after #77 run (credits re-derived there) | E, R8; performer only slightly |
| D Aria instead of opera | #140 pt 3, #126 | now (count first) | with E | on piece (largest single lever) |
| E Title variants | #140 pt 1–2, #171 | after #77 merged | one works rebuild with D | on piece, local duplicates |
| F Sources | #154, #155 (#153 parent) | now | harvest only; import on staging | found (recall) |
| G Person linking (proposed) | #136, #64, #122 | owner decision | after C | performer linked |

Packages A, B, C, D and F can run in parallel sessions as far as code goes; their local runs are serialised.

### Package A: Matrix catalogue-number shapes and family spellings (#131, #60)

- [ ] For the 24 held-but-missed gate rows, put the table key and the keys of the held mention side by side (read-only script, as a comment on #131); group them by cause (suffix letter, catalogue-number shape, Lindström prefix, label as family).
- [ ] Per family (Gramophone/HMV, Columbia, Odeon/Lindström, Capitol): count the shapes on the local database, and show cases with real rows for the owner (per feedback: record, candidates, effect of the rule).
- [ ] Spec + plan, then rules in `catalogue/matrix/` with unit tests from the gate rows (e.g. `2-52696` is a Gramophone catalogue number, not a matrix; `Odéon` maps to the Odeon family; a "Side A" prefix is stripped).
- [ ] Sample run, runtime estimate, owner OK, local re-key (only changed recordings, redirects for merged ones), gate run, counts on #131/#60.

### Package B: Merge duplicate GND works (#172)

- [ ] Review sample from each group of the #172 table (same parent / no parent / one parent / different parents, generic or not), with real rows; owner decides whether "only one has a parent" merges.
- [ ] Spec + plan: own step after `load-works` that calls `merge_works` and writes only new `work_redirect` rows; "Vorspiel" and similar section names into the generic titles if the sample confirms it.
- [ ] Tests for the six cases named in #172; Vesti la giubba 104372/237400 resolve to one work.
- [ ] Sample run, estimate, owner OK, local run, gate run, counts on #172.

### Package C: Roles (#120, then #102)

- [ ] #120: count the raw role combinations per source (`Accompanied By, Composed By`, `Conductor, Written-By`, ...) and let the owner choose the model (one row per role vs. a second category column); spec + plan.
- [ ] #102: check the existing plan `docs/superpowers/plans/2026-12-11-composer-credit-roles.md` against works-5 and the Mattinata case; it needs the composer part from #120 to find the work.
- [ ] One branch for both; `build-works` ignores inferred credits (from #102's spec).
- [ ] Backfill after #77's local run, so it sees the new Discogs track credits; estimate, owner OK, run, rebuild works for the affected mentions, gate run (E, F) and counts on #120/#102.

### Package D: Aria instead of opera (#140 point 3, #126)

- [ ] Count: `parent_only` links (9,921 on works-5) by whether the parent has GND parts, and how many of the side titles' part segments reach a part of that parent by exact, translated (GND variant titles of the part) or fuzzy title. Measure on the gate rows (Rigoletto, Madama Butterfly, Dollarprinzessin) first.
- [ ] Rule (spec + plan, owner OK): a side linked to a parent links to the part of **that parent** whose title or variant matches the part segment; matching only inside the parent's parts allows a looser comparison than across all works. Own method, confidence below `parent_part`.
- [ ] #126: work lists show the type and "from: <parent>" for part works; check the 32 records on Berliner Luft's parent work.
- [ ] Rebuild only affected mentions together with package E.

### Package E: Title variants (#140 points 1–2, #171), after #77

- [ ] Recount #140 and #171 on the database after #77's run (the "A / B" titles change the segments).
- [ ] #140 point 1: strip translations in brackets or after a slash, also with unbalanced brackets; point 2: recording evidence for misspelt local works (own method, lower confidence); #170 (U+034F) fits here as a cheap addition.
- [ ] #171: `X: Y` without a leading space as a separator, then the `composer_prefix` rule (start of title, same composer key, no generic titles, no works with parts); review set of 50 for the owner.
- [ ] One works rebuild for D and E, only affected mentions, old local works redirect via `work_redirect`; gate run; counts on each issue.

### Package F: Re-harvest from the existing sources (#154, #155)

- [ ] #154 BnF: sample the difference `"78 t"` minus `"78 t, aig."`, count the `126` codes and 215 variants, define the rule; harvest only records not in `bnf_records.jsonl` (about 2 hours at 5 s crawl delay, estimate first); stop on an empty page.
- [ ] #155 DNB: count `007`/`300`/`340`/`344` variants including records without a speed; follow `776 $w` to the originals; estimate, harvest.
- [ ] Raw data to `D:\catalogue-data\` (drive C: is nearly full); imports run on staging, not locally.
- [ ] Rules and counts on the issues; #153 closes when the sub-issues are done (SLUB and Discogs cylinders stay open there).

### Package G (proposed): Person linking (#136, #64, #122)

Only if the owner adds it. Without it the performer target (≥ 80 %) stays out of reach, see finding 1.

- [ ] #136: count persons without authority ID by public credits (DNB free-text names such as Affre, Bötel, Scaramberg first); fetch step into the authority store, link only on exactly one fitting GND person.
- [ ] #64: ensembles as entities, at least the top DNB ensembles (Berliner Philharmoniker, Odeon-Orchester, ...).
- [ ] #122: split BnF credit phrases ("accompag. dall'autore ...").

## Local run order and staging

1. #77 `rederive-sides` (other session)
2. A matrix re-key
3. B GND duplicate merge
4. C roles backfill
5. D + E works rebuild
6. Gate run after each step; numbers on #100

Staging follows the same order after each PR is merged; the page-cache prerender runs once after the last deploy that changes `catalogue/` code or HTML.

## Done when

- Each package's issues are closed or carry their measured counts, and the gate run after step 5 is posted on #100 next to the run of 2026-12-13.
