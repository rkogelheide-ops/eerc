# Product Marketing Context

**Document version:** v1
**Last updated:** 2026-12-01

This file is EERC's product vision and voice guide in one. The copywriting,
copy-editing and product-marketing skills in `.claude/skills/` read it first.
EERC is not a commercial product: read "customer" as "user" and ignore
pricing, sales and ads guidance in those skills.

## Product Overview
**One-liner:** The history of recorded music. Normalized.
**What it does:** EERC (Early European Recordings Catalogue) brings together library holdings and discographies of early European shellac recordings. It normalizes their messy metadata (matrix numbers, titles, works, persons, roles), cross-references the catalogues and makes the result searchable, with every statement traceable to its source.
**Product category:** Research data platform / discography for early recorded music.
**Product type:** Free, open web platform (read-only for visitors), CC BY 4.0 data.
**Business model:** None. Run privately by the owner.

### Vision
EERC makes insights into early European sound recording visible, based on data.

- **Foundation:** normalization on every level, plus cross-referencing of the catalogues and their metadata:
  - matrix number (the shared key between catalogues);
  - title (translations, spellings, excerpts such as "aus: Carmen");
  - work (original, arrangement, excerpt, potpourri);
  - person (spellings and transliterations mapped to one identity via GND, ISNI, Wikidata);
  - role (composer, arranger, performer, conductor).
- **Continuous improvement:** data quality improves over time, and enrichment opens new research questions.
- **AI, used twice, always verifiable:**
  1. *Normalization.* Rules and AI propose mappings. Above a published, dated confidence threshold a proposal counts as confirmed automatically; below it stays a candidate. The status is always visible. A hand decision by the owner always wins.
  2. *Analysis.* Users ask a chatbot questions about the normalized data. The chatbot answers only through the EERC API and invents nothing. Every answer shows the records, sources and link status it rests on. If something is only a candidate, it says so; if it doesn't know, it says so.
- **Traceability:** raw source data stays unchanged, is stored and links back to the source (DNB, BnF, SLUB, Discogs). Every interpretation by EERC (rule, AI proposal or hand decision) carries its own provenance: what, when, based on what, with which status.
- **Citability (prerequisite):** stable URLs that never break (merged records redirect), dated data releases with a DOI (e.g. Zenodo), a citation suggestion on every page and under every chatbot answer.
- **Curation:** by the owner only. No contributor platform.

### Status (2026-12-01): what exists vs. what is coming
Copy may only claim what exists. Everything else is "coming soon", clearly marked.

| Exists | Coming |
|--------|--------|
| Search by title, performer, matrix | Work level (works, parts, arrangements) |
| Matrix normalization per label, cross-referencing across 4 sources | Composer search on equal footing with performers |
| Link status (confirmed / candidate / hand decision) | Role normalization in the data layer |
| Person pages with GND/ISNI/Wikidata identities | JSON API |
| Links to digitised copies ("listen") | Chatbot |
| German and English interface | DOI data releases |

## Target Audience
**Primary use case:** find and compare early recordings across catalogues that were never connected, with evidence for every statement.
**Jobs to be done:**
- Find out which recordings of a work, singer or matrix exist, and which sources document them.
- Get numbers about early recording (who recorded what, when, how often) that can be cited in research.
- Identify a disc in hand and find where to listen to it.

**Priority:** when the groups' needs conflict, research wins (discographers, musicologists). Enthusiasts and performers benefit from reliable data too.

## Personas
| Persona | Cares about | Typical question | Value we promise |
|---------|-------------|------------------|------------------|
| Discographer | Completeness, exact matrix and catalogue numbers, source comparison | "Which matrices of this series are missing, and which source documents which?" | All major catalogues cross-referenced by matrix, gaps visible |
| Musicologist | Works and persons, counts, citable evidence | "Which Wagner works were recorded 1905–1914, how often and by whom?" | Numbers with sources behind them, citable |
| Enthusiast / collector | Identifying a disc, listening | "I have Odeon O-1234. What is it and where can I hear it?" | Start from the disc in hand, find a digitised copy |
| Performer | Comparable recordings of a piece | "How did singers around 1910 sing this aria?" | All recordings of a piece side by side, with listening links |

## Problems & Pain Points
**Core problem:** the knowledge about early recordings is spread across national library catalogues and discographies that were never harmonized. Each spells titles, composers and matrix numbers differently, and roles are mixed up.
**Why alternatives fall short:**
- Library catalogues (DNB, BnF, SLUB) each show only their own holdings.
- Discogs is huge but community-entered and not built for research questions.
- Specialist discographies are often print-only, access-restricted or US-focused.
**What it costs them:** days of manual cross-checking per research question; results that cannot be reproduced.
**Emotional tension:** owner's own experience from a dissertation (University of Hamburg, 2017): the questions were there, the connected data was not.

## Competitive Landscape
*Owner's call still open; this is a first draft.*
**Direct:** DAHR (Discography of American Historical Recordings): research-grade, but focused on American labels.
**Secondary:** CHARM and specialist discographies: deep, but partly print-only or access-restricted.
**Indirect:** Discogs, Europeana, the national library catalogues themselves: broad, but not cross-referenced or normalized.

## Differentiation
**Key differentiators:**
- Cross-references several national catalogues and a discography through normalized matrix numbers.
- Every statement traceable to its source; every interpretation has its own provenance and status.
- Open data (CC BY 4.0), citable.
**Why that's better:** a research question across catalogues becomes one search instead of days of cross-checking, and the answer can be cited.

## Objections
| Objection | Response |
|-----------|----------|
| "AI-normalized data isn't reliable enough for research." | Every mapping shows its status and provenance; raw data stays unchanged and linked. Thresholds are published and dated. |
| "Is this complete?" | No. EERC shows what the sources document, not everything ever recorded, and says so. |
| "Will my citation still work next year?" | Stable URLs and dated data releases. |

**Anti-persona:** people looking for a shop, price guide or streaming service.

## Customer Language
**How they describe the problem** (owner's words, 2026-12-01):
- "Titel in unterschiedlichen Übersetzungen, Bearbeitungen von Werken, Ausschnitte … unterschiedliche Schreibweisen von Komponisten … die Rollen der Contributors"
- "riesige Herausforderungen bei nicht harmonisierten Datenquellen"
**Words to use:** normalized, cross-referenced, insights, data point, source, evidence, matrix.
**Words to avoid:** pathos and space-opera tone ("journey", "infinite", "treasure", "discover the magic"); unbacked superlatives; claims about features that don't exist yet.

**Glossary** (use consistently, in this form):
| EN | DE | Meaning |
|----|----|---------|
| recording | Aufnahme | One recorded performance (one side, one take) |
| matrix | Matrize / Matrizennummer | The recording company's number for a recording; EERC's shared key |
| take | Take | Numbered attempt of the same matrix |
| label | Label | Record company brand |
| catalogue no. | Katalognummer | Number under which a disc was sold |
| source | Quelle | A catalogue or discography EERC imports |
| statement | Angabe | What one source says about one recording |
| candidate | Kandidat | A link or mapping not yet confirmed |
| confirmed | bestätigt | Link or mapping above the threshold or hand-decided |
| digitised copy | Digitalisat | A copy you can listen to |

## Brand Voice
Business intelligence language brought into the humanities. Dry audience, lively voice.

| Attribute | Means | Doesn't mean | Example line |
|-----------|-------|--------------|--------------|
| Data-driven | Lead with numbers and evidence; BI vocabulary (normalized, insights, cross-referenced) | Buzzwords without a fact behind them | "45,122 recordings documented in two or more sources." |
| Confident | Short, declarative, Silicon Valley energy | Hype, superlatives, exclamation marks | "The history of recorded music. Normalized." |
| Honest | Says what is missing, what is a candidate, what is coming | Self-deprecation or hedging every line | "Coming soon: ask the data in plain language." |
| Direct | Addresses the reader | Chummy or jokey | "Find every recording of your aria." |

**Language rules:**
- The site is bilingual: English source strings, German via `messages.po`.
- German addresses the reader with **du** (lowercase), consistently.
- The claim "The history of recorded music. Normalized." stays English in both languages.
- In German, BI buzzwords stay English: normalized, cross-referenced, insights, data point. Write them lowercase in running text unless they start a sentence. Prefer keeping a whole English phrase together ("Early European music recordings aus Bibliotheken …") over half-translated mixes ("frühe europäische Music Recordings").
- English-only rules in the skills that don't carry over to German: "please"/"bitte" is not filler in German; Flesch-style readability targets don't apply; German compounds are fine.

**Tone by context:**
- Start page / hero: boldest, one punchline at most.
- Search results and record pages: plain, precise, no marketing.
- Errors and empty states: plain and helpful, say what to try next.
- Coming-soon features: clearly marked, never presented as available.

**Terms we own:** "normalized", "cross-referenced", "every data point traceable to its source".
**Never use (and why):** "the world's largest / complete" (not true, sources only document part of what was recorded); "AI-powered" as a selling point (AI is a tool here, verifiability is the point).

## Proof Points
**Metrics** (local full import, 2026-12-01; re-check before publishing, figures change with every import):
- 684,824 recordings with at least one public statement
- 4 publishable sources: DNB 374,525 statements, BnF 109,070, SLUB 15,643 (library holdings); Discogs 839,804 (discography)
- 45,122 recordings (6.6 %) documented in two or more sources; 40,649 of them with confirmed links in two or more
- about 35,000 digitised copies (SLUB 15,643, BnF 13,384, DNB 5,974)

**Value themes:**
| Theme | Proof |
|-------|-------|
| Connected catalogues | 4 sources, 45,122 recordings cross-referenced |
| Traceable | Every statement links to its source record |
| Listenable | ~35,000 digitised copies |

## Goals
**Goal:** EERC becomes a standard reference for research on early European recordings.
**Success measures:**
1. Usage: visitors and returning visitors, searches, chatbot questions, measured server-side without tracking cookies. Unanswered chatbot questions show where normalization is needed next.
2. Citations: how often EERC is cited in publications (counted via DOIs of the data releases, DataCite, Google Scholar).
**Primary action on the start page:** search.

**Anti-goals** (failure even if everything technically works):
- An AI statement ends up in a publication and cannot be traced back to a source or decision.
- The chatbot sounds convincing and is wrong.
- Cited URLs or statements change silently.
- The site promises more than it does.

## Learnings
*Decisions and tested lessons. Newest first.*
| Date | Learning | Evidence | Applies to | Status |
|------|----------|----------|------------|--------|
| 2026-12-01 | Pathos ("unendliche Weiten") is out; BI vocabulary in a humanities context is in. | Owner feedback on first start-page draft | All copy | active |
| 2026-12-01 | Say "music recordings", not "shellac recordings", in the pitch. | Owner decision | Start page, pitch | active |
| 2026-12-01 | KPI tiles (big number, small label) are the default treatment; use only if truly best. | frontend-design skill guidance | Start page design | watch |
| 2026-12-01 | The cross-reference rate is 6.6 %, not a headline number yet; frame it as a growing figure or leave it out. | DB count above | Start page | active |

## Changelog
*Newest first.*
- v1 (2026-12-01) — Initial context from the product vision conversation: vision, personas, voice (du, English buzzwords), success measures, anti-goals, proof points from the local DB.
