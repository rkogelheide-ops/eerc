# Person kinds: ensembles and placeholders (#64, #162)

## Intent

Ensembles are performers. The research questions about them are much the same as about
persons, so they stay in the `person` table and go through the same steps: page, search,
counts, the duplicate rule of #62. They differ only in having no life dates and no gender
(owner, 2026-12-22). The website should say what an entry is: "Ensemble" rather than
"Person".

Placeholders such as "unbekannter Urheber" are no one at all. Today they are persons with
the largest page in the catalogue (40,599 public credits). Owner's decision (#162,
2026-12-22): they stay linked, but they get no page and are counted nowhere. The credit text
stays visible on the record.

## Goals

- Every person row has a kind: `person`, `ensemble` or `placeholder`, set by each build.
- Ensembles are labelled "Ensemble" on their page and in the glossary, and are typed
  `MusicGroup` in the recording's JSON-LD.
- Placeholders have no page, no search hit and no count. Their credits show the credit text
  without a link.
- A report lets the owner check the ensemble rule on a sample before the build.

## Non-goals

- A separate ensemble table or data model (owner: treat ensembles like persons).
- Linking the 133,767 ensemble credits that have no person row: #266.
- Pseudonyms and name variants (split from #64): #265.
- Song titles and bare surnames posing as persons ("Pjesma Iz Srbije", "Kahn"): #267.
- The GND type (person or corporate body) from lobid: comes with #116 and can later
  confirm or overrule the rule below.
- Members, conductors or gender of ensembles.
- Placeholder composers as evidence in the works build (stage B3): #268.

## Anti-goals

- Hiding a real person because their name contains an ensemble word ("Les Baxter, His
  Chorus and Orchestra" has a GND record): a person with life dates stays a person.
- Losing credit text: a placeholder's credit still shows what the source wrote.

## Size, measured on the local database (2026-12-22, read-only)

- Credits with role category `ensemble`: 260,081, of which 133,767 have no person row.
- Ensemble rule below: 20,773 rows become `ensemble`:
  - 19,449 by name only;
  - 508 by name and by credit roles;
  - 816 by credit roles only, e.g. "Orchestr ESTA", Cyrillic orchestra names, "Conjunto
    Bajan".
- 18 rows match the rule but are kept as persons because they have life dates, e.g.
  "Pitz, Wilhelm", "Sodero, Cesare", "Vi Burnside & Orchestra".
- Placeholders with the most credits: "unbekannter Urheber" (Wikidata Q56678558, 40,599),
  "verschiedene Interpreten" (Q3108914, 6,555), "überliefert" (Q56260622, 4,398), "anonym"
  (Q59755918, 370), plus Discogs entries such as "Anonymous Artists".
- Loading all persons and their role counts took 21 s on the laptop. The rule itself takes
  seconds.

## Approaches

1. **A kind column on the person row, set in the build (chosen by the owner).** One rule in
   stage B2 fills it; the website reads it.
2. Detect the kind at display time, without a column. Rejected: the rule would sit in every
   query, and search, counts and pre-rendered pages would hardly stay consistent.
3. Wait for the GND type from #116. Rejected for now: it misses the roughly 8,000 ensembles
   without a GND or Wikidata ID and needs the new lobid fetch first. It can refine
   approach 1 later.

## The rule

Each build sets `person.kind` for every row, in this order:

1. **Placeholder** if any authority ID of the row is listed in
   `catalogue/data/placeholder_persons.csv`.
2. **Person** if the row has a birth or death date (`birth_text` or `death_text`).
3. **Ensemble** if either:
   - the name is an ensemble name: `catalogue.name_linking.is_pseudo(name)`, which looks
     for the ensemble words orchestra, chor, choir, band, quartet, trio, kapelle and their
     forms; or
   - the row has at least 3 credits and more than half of them have role category
     `ensemble`. Credits are counted as `mention_person` rows linked to the person, all of
     them, public or not. A row without `role_category` counts toward the total but not as
     `ensemble`. This is how the numbers below were measured.
4. **Person** otherwise.

"Unknown Artist" also matches `is_pseudo`. Rule 1 comes first, so a listed ID makes it a
placeholder rather than an ensemble.

### Placeholder file

`catalogue/data/placeholder_persons.csv` has the columns `id`, `name` and `reason`. `id`
is an authority ID such as `wikidata:Q56678558` or `discogs:355`. `name` is for humans and
is not matched. The first version lists the Wikidata and Discogs IDs of:

- unknown author ("unbekannter Urheber", "Unknown Artist", "anonym", "Anonymous Artists",
  "N.N.");
- various artists ("verschiedene Interpreten", "Various");
- traditional ("überliefert", "Traditional").

The builder compiles the IDs with a query over the names above, checks each row, and the
owner reviews the file in the pull request. "Traditional" counts as a placeholder: it names
no one, and the credit text stays visible (decided in the design, owner may object).

## Where it runs

- **Schema:** migration `027_person_kind.sql` adds
  `person.kind text not null default 'person'` with a check on the three values. Schema
  only, with a constant default, so no table rewrite. Existing rows read as `person` until
  the next build.
- **Build:** stage B2 (`rebuild/stage_b_persons.run_persons`) gets a new timed step
  "kinds" at the end, after "name links". Then it sees the same credits as the report does
  on live: name links add credits, which changes a row's ensemble share. Stage B3 runs
  after B2 and can read the kind. The step writes only rows whose kind changes and adds
  counts per kind to the B2 counts.
- **Import path** (`python -m catalogue.persons`): unchanged. Kinds come with the next
  build, as for #62.
- **Search figures** (`catalogue/figures.py`, `PERSON_FIGURES_SQL`): placeholders are left
  out, so they get no figure. With no figure a row is no search hit and is not pre-rendered
  (`catalogue/prerender.py` reads `person_figures`).

## Website

- **Person page** (`views.person`, `person.html`):
  - kicker "Ensemble" for ensembles. `macros.kicker` gets the word, with the person icon
    and its own glossary anchor `term-ensemble`.
  - A placeholder answers **410 Gone**, like an ID removed from the catalogue, because the
    page existed publicly before.
- **Glossary** (`sources.html`): a new term "Ensemble": "An orchestra, choir, band or other
  group the sources credit on a record."
- **Credits** (`queries/common.credits_by_mention`, `credits.credit_entries`): a credit
  linked to a placeholder is shown like an unlinked credit: credit text, no link.
- **Works with a placeholder composer** (`work.composer_person_id`): the work page
  (`work.html`), work lists and work search (`queries/works.py`) show the composer text
  (`work.composer_text`, else the placeholder's name) without a link to the person page.
  Whether the works build may use a placeholder as shared composer evidence is #268.
- **Search** (`queries/search._persons`): placeholders never appear. The live-count path
  (no stored figures) also leaves them out. The block keeps its heading; an ensemble hit
  shows "Ensemble" next to its name.
- **JSON-LD** (`views.recording`): `@type` is `MusicGroup` for ensembles and `Person` for
  persons. Placeholders are left out of `byArtist`.
- **Translations:** German strings for the new texts ("Ensemble" stays "Ensemble").

## Report for the owner's check

`python -m catalogue.person_kinds report DIR` is read-only against live and uses the same
decision function as the build. It writes:

- `ensembles.csv`: every row the rule makes an ensemble, with id, name, IDs, credits,
  ensemble share and which part of the rule matched (name, roles, both).
- `kept_persons.csv`: rows the rule would make ensembles but life dates keep as persons.
- `placeholders.csv`: rows matched by the placeholder file, with credits.
- `sample.csv`: 50 random ensembles (seed 64), at least 15 from "roles only". The 50
  ensembles with the most credits are a separate file, `top.csv`.

## Done when

- The owner has checked `sample.csv`: at most 2 wrong in 50. The owner has also checked the
  placeholder file in the pull request.
- Kind step in B2 with unit tests for each rule and an integration test of the step.
- Website: ensemble kicker, glossary term, placeholder 410, placeholder credits without a
  link, no placeholder in search, `MusicGroup` in JSON-LD. Tests for each.
- Numbers per kind are posted in #64 from the next build, which starts only with the
  owner's OK.

## Calls made in the design (owner to check)

- Life dates win over the name: a row with birth or death date stays a person.
- A placeholder page answers 410, not 404.
- "Traditional" / "überliefert" is a placeholder.
- The search block heading stays as it is; ensembles are marked per hit.
- Sample threshold: at most 2 wrong in 50, as for #62.
- Role share over all credits per credit row, measured at the end of B2 (after name links).

## Left to the builder

- Module layout. A suggestion: a pure decision function in `catalogue/person_kinds.py`,
  shared by B2 and the report.
- How B2 reads the role shares: one aggregate over `mention_person`.
- The exact Discogs and Wikidata IDs in the placeholder file, from a query.
- The icon for ensembles: the person icon, unless a group icon is trivial to add.
