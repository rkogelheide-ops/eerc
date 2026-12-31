# Data model

What the catalogue database holds and how the tables connect. The diagrams are Mermaid and render on GitHub. Tables and columns are defined in the migrations under `catalogue/db/migrations/`. Read them for details; this page only explains the model.

Terms: a **record** (German *Tonträger*) is a physical carrier, a disc or a cylinder, called `disc` in code. A **recording** (*Aufnahme*) is one matrix. A **catalogue entry** is what one source says about one record (`source_record`).

## A record has two sides

This is the guideline for the model. A shellac record is a physical object with exactly two sides, side A and side B. Each side normally carries one piece, since a side holds under three minutes. Libraries and Discogs both describe records this way, and the model follows them. A side exists whether or not its matrix is known. An unrecorded side is the rare exception.

The matrix is the strongest evidence about a side. It also links sides across records, for reissues and other couplings (`recording`). But a side does not need a matrix to exist. A side is identified by its record and its letter: `disc` plus A or B.

**Which title and names a side gets.** A BnF or SBN entry often lists two matrices and two titles without saying which belong together. The importers pair them in the order of the entry, SBN by the title written at the matrix (071 `$c`) where there is one. Build step `A2` then compares the pair with the titles of DNB, Discogs and SLUB on the same matrices, and with DNB's names, and exchanges the two sides where these show the opposite. Without such evidence the order stays, which is right in about three of four cases (#278). A name in a BnF entry goes to the side whose title statement holds it, and stays on both sides where the entry does not tell.

A long piece spread over several sides is a question for works (part 1, part 2), not for sides. Albums of several records and LPs with several pieces per side are edge cases. They must not shape the core model.

Where today's tables fall short of this, the work is tracked in #251: one mention per side for entries without matrix numbers (#253), and attaching a matrix to a side from evidence (#258).

## The core in one picture

```mermaid
erDiagram
    source ||--o{ source_record : "delivers"
    disc ||--o{ source_record : "groups"
    source_record ||--o{ mention : "states, per side"
    recording ||--o{ mention : "is stated by"
    mention ||--o{ mention_person : "credits"
    person ||--o{ mention_person : "is credited in"
    mention ||--o{ mention_work : "contains"
    work ||--o{ mention_work : "is contained in"
    mention ||--o{ copy : "held as"

    source {
        smallint id PK
        text code "slub, dnb, bnf, discogs, sbn"
        boolean publishable
    }
    source_record {
        bigint id PK
        smallint source_id FK
        text external_id "the source's own id"
        jsonb payload "raw record, never deleted"
        bigint disc_id FK
    }
    disc {
        bigint id PK "public: /disc/id"
    }
    mention {
        bigint id PK
        bigint source_record_id FK
        bigint recording_id FK
        text matrix_raw
        text side
        smallint take
        smallint year_from
    }
    recording {
        bigint id PK "public: /recording/id"
        text matrix_key "normalised matrix"
        text family "label family"
    }
    person {
        bigint id PK "public: /person/id"
        text name
        text gnd
        text wikidata
    }
    mention_person {
        bigint mention_id FK
        bigint person_id FK
        text name_as_credited
        text role
    }
    work {
        bigint id PK "public: /work/id"
        text title
        bigint composer_person_id FK
        text gnd
    }
    mention_work {
        bigint mention_id FK
        bigint work_id FK
        text method
        numeric confidence
    }
    copy {
        bigint id PK
        bigint mention_id FK
        text institution
        text listen_url
    }
```

How to read it, from left to right:

- **source**: one row per harvested source (SLUB, DNB, BnF, Discogs, SBN), with its licence and whether it may be shown publicly.
- **source_record**: one catalogue entry as the source delivered it (`payload`). It is never deleted; `withdrawn_at` is set when a source stops delivering it. `disc_id` says which record it describes. An entry always describes a record or one side of it, never a recording: Discogs, BnF and SBN catalogue the whole record in one entry, DNB and SLUB mostly one entry per side.
- **disc**: a record. It joins the entries that describe the same record: the side entries of one DNB or SLUB record, and the entries of different sources for the same record (see "Why records are merged" below).
- **mention**: what one catalogue entry says about one side or matrix: matrix as written, side, take, date, title. It is the unit the normalisation works on. An entry without matrix numbers (most of BnF, about half of SBN) currently gets a single mention for the whole record, without a side. Following "A record has two sides", it should get one mention for side A and one for side B (#253).
- **recording**: a recording, i.e. one normalised matrix key. All mentions with the same key point to the same recording, across sources and records. Takes are an attribute of the mention, not a recording of their own (#79).
- **person** and **mention_person**: who is credited on a side. `mention_person` keeps the name as credited and the role; `person_id` is the normalised person, linked to GND, Wikidata, VIAF and others. `link_method` says how the person was found; `disc_side` means that the credit was open and a copy of the same disc credits the person on the same side (#381). Such a link is evidence for no other link.
- **mention_disc_side**: which entries share a side of a joined record: `side_id` (the lowest mention ID of the side) and `how` the entry belongs there, by its `matrix` or by its `title`. Only sides with two or more entries have rows. The side letter alone never decides, because the sources letter the sides differently (#254, #381).
- **work** and **mention_work**: which musical work is on a side, with how it was found (`method`) and how sure the match is (`confidence`). The entries of one recording, or of one side of a joined record, that name the same piece share one work: an entry that moved to it has a link with the method `recording` if the entry it follows is on its own recording, else `disc_side`; `recording_weak` and `disc_side_weak` mean that the work's own links there were matched without the composer (#365, #381). The status `rejected` means a hand decision or, next to such a link, the link the entry had before the move; rejected links count nowhere.
- **copy**: a physical copy held by an institution, with shelfmark and, if digitised, a listening link. Only holding sources deliver copies.

## Works

```mermaid
erDiagram
    work ||--o{ work_title : "is known as"
    work ||--o{ work_relation : "from"
    work ||--o{ work_relation : "to"
    work ||--o{ work_person : "has"
    person ||--o{ work_person : "is"
    person ||--o{ work : "composed"

    work {
        bigint id PK
        text title
        text origin "anchor (authority id) or local"
        text work_key "finds local works again"
    }
    work_title {
        bigint work_id FK
        text title
        text normalized
        text language
    }
    work_relation {
        bigint from_work_id FK
        bigint to_work_id FK
        text type "so far only part_of"
    }
    work_person {
        bigint work_id FK
        bigint person_id FK
        text role "lyricist, librettist, arranger"
    }
```

- **work**: a piece of music. *Anchor* works carry an authority ID (GND, BnF, CCE); *local* works are formed from the catalogue entries and found again by `work_key`.
- **work_title**: every title a work is known by, used for matching.
- **work_relation**: typed relations between works, e.g. an aria that is part of an opera (types follow MusicBrainz).
- **work_person**: further persons of a work besides the composer.

## Labels and catalogue numbers

```mermaid
erDiagram
    source_record ||--o{ record_issue : "states"
    label ||--o{ record_issue : "issued under"
    label ||--o{ label_alias : "is spelled"
    label ||--o{ label : "parent of"
    source_record ||--o{ disc_candidate : "pair a / b"
    source_record ||--o| record_year_estimate : "dated by"

    label {
        bigint id PK "from labels.csv, never reused"
        text name
        text family
        bigint parent_label_id FK
    }
    record_issue {
        bigint source_record_id FK
        text label_raw
        text catalog_raw
        bigint label_id FK
        text catalog_key "normalised label + number"
    }
    label_alias {
        text alias_norm PK
        bigint label_id FK
    }
    disc_candidate {
        bigint record_a FK
        bigint record_b FK
        text catalog_key
        text status
    }
    record_year_estimate {
        bigint source_record_id FK
        integer year
        integer neighbours
    }
```

- **label** and **label_alias**: the label registry and the cleaned spellings that map to it. Labels belong to a family and can have a parent label.
- **record_issue**: each label and catalogue number a catalogue entry states, raw and normalised (`catalog_key`). A side pair like "111495/111496" gives two rows.
- **disc_candidate**: pairs of catalogue entries from different sources with the same catalogue key, scored by matrix, title and person (`confirmed`, `candidate`, or `rejected` by hand). A report and work list: the merge itself does not read the status but applies its own stricter rule (below).
- **record_year_estimate**: an estimated year for an undated record, from dated records with nearby catalogue numbers of the same label. It is kept apart from the dates the sources state.

### Why records are merged

Within one source, which entries belong to one record is stated in the data: DNB links the other side through MARC 777 "Erscheint mit", SLUB gives both sides the same shelfmark, and a Discogs release is one record. Following these links is stage 1 of the disc merge (`catalogue/disc_merge.py`).

Across sources there is no such link. The same record is often catalogued by DNB, BnF and Discogs, and none of them refers to the others; they share only label, catalogue number, matrices and titles. Stage 2 therefore joins two entries, also of one source, when they share a catalogue key **and both sides agree** (#254). It asks in this order:

1. **Matrices.** If every side has one, they decide alone. A shared side with a different second side means two records that share a recording, so they stay apart.
2. **Spellings.** The DNB often gives one side two spellings of its matrix. They count as one side.
3. **Titles.** Where a matrix is missing, the title says which side is which, straight or crosswise, because sources do not always agree on A and B. Titles that differ in their numbers ("no. 3" / "no. 5") do not match, and both sides must be told apart by their titles.

Joins by spelling or title never bring entries together that contradict each other: if an entry without matrices fits two records whose matrices differ, it stays alone. Persons are not read; they are the independent check of the rule (figures in `docs/superpowers/specs/2026-12-31-disc-sides-254.md`). Entries with only one known side and albums stay alone.

Such a join gives a side no matrix of its own (#258). The record page places an entry without a matrix on the side with its title, and by its letter only when the titles do not decide.

Recordings do not depend on this: all mentions of one matrix meet on one recording whether or not their records are merged.

## Helper tables

Not part of the model itself, but needed to keep IDs stable, record hand decisions and keep the website fast.

| Group | Tables | What they do |
|---|---|---|
| Stable IDs | `disc_redirect`, `recording_redirect`, `person_redirect`, `work_redirect`, `id_gone`, `recording_split` | Merged entities keep resolving (old ID → surviving ID, HTTP 301); removed IDs answer 410; a split recording points to its new part. |
| Merges | `recording_link`, `person_conflict` | Which recording was merged into which, and why (`evidence` or `decision`); deleting the row undoes the merge. Persons whose IDs contradict each other are logged, not merged. |
| Hand decisions | `link_decision`, `disc_match_decision`, `work_link_decision` | Decisions made by hand, keyed by the source's own identifiers so they survive every re-import. |
| Work matching state | `mention_no_work`, `mention_work_state`, `work_recheck` | Sides without a musical work (speech, sound effects); what the last build saw per side, so a repeat build skips unchanged ones; records whose work links must be checked again. |
| Figures | `public_figures`, `person_figures`, `work_figures` | Counts shown on the website, computed by the pipeline so the website only reads them. |
| Website | `page_cache` | Prerendered person and work pages. Always safe to empty. |
| Bookkeeping | `import_run`, `build_info`, `schema_migrations` | One row per import run; which build this schema is; which migrations ran. |

Columns that only make sense with these tables: `mention.own_recording_id` and `source_record.own_disc_id` hold the recording or record an entry had before a merge moved it. `mention.link_status`, `link_method` and `link_confidence` say how the mention was linked to its recording.

## Schemas: live, previous, core

A build writes a complete new schema and then swaps it in (`rebuild/db.py`):

```mermaid
flowchart LR
    build["new build schema"] -->|swap| live
    live -->|renamed| previous
    previous -->|next swap| dropped["dropped"]
    core["core: ID registry, build state"] -.-> build
```

- **live**: the catalogue the website reads. All tables above live here.
- **previous**: the last build before the current one, kept for comparison and as a fallback. It has the same tables.
- **core**: what outlives every build. `id_registry` holds every public ID ever handed out (active, redirected or gone), `id_counter` the highest number per kind, `id_state` and `id_plan` which build the registry reflects and what the next swap changes (#199). `build_state` records each build step with start, end, rows and database size.
