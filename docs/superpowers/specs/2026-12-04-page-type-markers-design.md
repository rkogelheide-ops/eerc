# Page type markers (replaces the level lines)

Date: 2026-12-04. Owner approved in chat. Builds on PR #38 (authority links only on the person page).

## Why
The level line under each title ("A record: one disc or cylinder ... Each side holds one recording.") explains instead of showing, and is wrong for cylinders (no sides). The visitor should see at a glance which kind of page they are on and which kind of page a link leads to. The goal of the page-levels spec (2026-12-03) stays; only the means changes.

## Approaches
- A: a type label above the title. Picked.
- B: one symbol and colour per type, repeated wherever a link leads to that type. Picked together with A.
- C: path line (Person > Record > Recording). Rejected: the model is no tree (a recording appears on several records).

## Design
- Label above the h1 on record, recording and person pages: symbol + type word (Record / Recording / Person; de: Tonträger / Aufnahme / Person), small caps in the display font, type colour. It links to a short glossary on the sources page. The `.level` lines are removed.
- Symbols (inline SVG, `aria-hidden`, `currentColor`): person = head and shoulders, record = concentric circles, recording = sound wave.
- Colours: person teal, record indigo (existing accent), recording plum; light and dark variants, text contrast at least 4.5:1.
- Links: a symbol before every link to a person, record or recording. In lists that hold only one type (record table, credit list), the symbol goes once into the section heading instead of every row.
- Glossary on the sources page: record (disc or cylinder under one label and catalogue number), recording (one matrix number with its takes; can appear on several records), person. German copy kept in step.

## Non-goals
Path line, page restructuring, symbols on the start page showcase.

## Left to the builder
Exact SVG paths and colour values (within the contrast rule); glossary wording within the voice guide (.agents/product-marketing.md).
