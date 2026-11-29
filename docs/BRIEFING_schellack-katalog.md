# Briefing: Verknüpfter Katalog früher Schellackaufnahmen (Arbeitstitel)

Übergabe aus einer Sparring-Session vom 29.11.2026 zur Fortsetzung in Claude Code.
Ablegen im Repo, z. B. unter `docs/BRIEFING_schellack-katalog.md`.

---

## 1. Ziel in einem Satz

Bestehende Kataloge, Diskographien und Metadaten zu frühen Schellackaufnahmen (Schwerpunkt Europa, ca. 1898–1939) **zusammenführen**, über **Label + Matrizennummer** als gemeinsamen Schlüssel **verknüpfen**, mit **Normdaten** (GND, Wikidata, VIAF, MusicBrainz) anreichern und auf **vorhandene Digitalisate verlinken**, damit man zu jeder Aufnahme sieht, was über sie bekannt ist und wo man sie anhören kann.

**Leitfrage für Nutzer:** *„Welche Aufnahme ist das, wer ist darauf zu hören, und wo kann ich sie online hören?“*

Kein eigenes Erschließen und keine eigenen Digitalisate. Der Mehrwert liegt im **Verknüpfen** dessen, was verstreut schon existiert.

---

## 2. Kontext: Warum das eine echte Lücke ist

- Es gibt für die USA die **Discography of American Historical Recordings (DAHR, UCSB)**, aber **kein europäisches Gegenstück**. Ein solches wird in der Fachszene seit Jahren als Desiderat genannt.
- Die europäische Landschaft ist zersplittert (Details in Abschnitt 5): Gramophone Company bei der EMI Archive Trust, Fonotipia nur als Excel auf CD-ROM (2003), Lindström-Konzern (Odeon, Beka, Parlophon) bei Privatleuten und Vereinen, Digitalisate verteilt auf SLUB, DNB, BnF/Gallica, Europeana, CHARM, Phonobase, Internet Archive.
- **CHARM** (King's College London / Royal Holloway) hat 2004–2009 Kelly-, Gray- und WERM-Daten strukturiert erfasst und ca. 5.000 Tondateien bereitgestellt, ist aber eingefroren und nicht als Datensatz exportierbar.
- **Europa Discographia**: Initiative der Early Recordings Association (ERA, University of Surrey), gegründet nach der ERA-Konferenz 2025. 18 Partner aus 13 Ländern (u. a. Phonogrammarchiv der ÖAW, King's College London Music Archives). Prioritäten: **Metadaten-Harmonisierung, ethischer Datenaustausch, KI-gestützte Erschließung**. Bisher **keine öffentlichen Ergebnisse oder Plattform**. Dieses Projekt soll anschlussfähig an diese Initiative sein und ggf. als Baustein eingebracht werden.

---

## 3. Grundsätze (nicht verhandelbar)

1. **Keine Veröffentlichung fremder Daten ohne Erlaubnis.** Wo Lizenz unklar ist: nur intern für Machbarkeitstests verwenden, nichts publizieren, Quelle anfragen.
2. **Nutzungsbedingungen und `robots.txt` jeder Quelle prüfen**, bevor abgerufen wird. Abrufe drosseln (pro Host max. 1 Anfrage/s), User-Agent mit Kontaktadresse.
3. **Tondateien nie kopieren oder hosten.** Nur verlinken.
4. **Provenienz für jedes Feld:** Woher stammt die Angabe, wann abgerufen, unter welcher Lizenz.
5. **Präzision vor Vollständigkeit:** Jede Verknüpfung bekommt eine Konfidenz und eine Begründung (Matching-Methode). Unsichere Treffer bleiben Kandidaten, bis sie geprüft sind.
6. **Daten fest programmiert verarbeiten.** Ein LLM nur als Hilfe beim Zerlegen unsauberer Freitextfelder, mit Validierung und Tests, nie als ungeprüfte Quelle von Fakten.

---

## 4. Technischer Rahmen

Vorhandene Plattform, darauf aufbauen:
- Python-Service + PostgreSQL auf **Azure Container Apps**, zwei Stages (Staging/Prod), Scale-to-zero mit Backup/Restore
- E2E-Tests, Doku, Observability vorhanden; Keycloak geplant
- Importe als **Container Apps Jobs** mit Zeitplan
- `httpx` (async), SQLAlchemy/Alembic o. ä. nach bestehendem Stack

---

## 5. Quellen

Status: ✅ geprüft, ⚠️ zu klären, ❌ nicht nutzbar ohne Vereinbarung

### 5.1 Diskographien / Kataloge
| Quelle | Inhalt | Zugriff | Lizenz / Status |
|---|---|---|---|
| EMI Archive Trust – Gramophone Company Discography | >430.000 Aufnahmen, aus Alan Kellys Listen | Website-Suche | ⚠️ Nutzungsbedingungen prüfen, vermutlich kein Massenabruf → anfragen |
| DAHR (UCSB) | US-Labels, auch europäische Ableger (z. B. Italian Columbia, Odeon Berlin über US-Ausgaben); Linked Data | Website, Linked Data | ⚠️ Lizenz/Datenzugang prüfen |
| CHARM Discography (KCL) | Kelly, Gray, WERM; durchsuchbar, nicht exportierbar | Website | ⚠️ nur intern testen; Export anfragen (charm@kcl.ac.uk) |
| Lotz-Verlag Online-Diskographien | Lindström-Konzern: Matrizenblöcke, Odeon-, Parlophon-, Vox-Kataloge | statische HTML-Seiten | ❌ privat → nur nach Absprache |
| GHT-BaseWEB (Gesellschaft für Historische Tonträger, Wien) | Diskographische Daten, >19.000 digitalisierte Platten/Walzen | Mitglieder | ❌ nur nach Absprache/Mitgliedschaft |
| Fonotipia Catalogue 1904–1939 (Beardsley, Historic Masters) | vollständige Fonotipia-Matrizen | Excel auf CD-ROM, kommerziell | ❌ |

### 5.2 Digitalisate (Hörbares)
| Quelle | Inhalt | Zugriff | Lizenz / Status |
|---|---|---|---|
| Deutsche Digitale Bibliothek (DDB) | u. a. SLUB „Archiv der Stimmen“ (ca. 8.500 Platten / 17.000 Aufnahmen), DNB-Schellackdigitalisate | REST-API (API-Key) | ✅ Metadaten CC0 |
| Europeana | u. a. Ergebnisse von Europeana Sounds (2014–2017) | REST-API | ⚠️ Metadaten nach meinem Kenntnisstand CC0, verifizieren |
| BnF / Gallica | französische Schellacks (inkl. Pathé), Digitalisate | SRU/IIIF, data.bnf.fr | ⚠️ Lizenz der Metadaten prüfen |
| CHARM Sound Files | ca. 5.000 Übertragungen (FLAC/MP3), Suche nach Matrize | Website | ⚠️ Metadatenlizenz anfragen; Verlinken unproblematisch |
| Phonobase | Pathé u. a., mit Matrizennummern und Audio | Website | ⚠️ anfragen |
| Internet Archive (Great 78 u. a.) | v. a. US, teils europäisch | API | ⚠️ prüfen |

### 5.3 Normdaten
| Quelle | Zweck | Lizenz |
|---|---|---|
| GND (DNB) | Personen, Körperschaften, Werke | ✅ CC0 |
| Wikidata | Brücke zu allen anderen IDs | CC0 |
| MusicBrainz | Aufnahmen/Werke/Künstler, Zielsystem für Beiträge | Kerndaten CC0 |
| VIAF | Personen-Abgleich international | prüfen |

---

## 6. Datenmodell (Entwurf)

```sql
-- Label/Firma (Gramophone Co., Fonotipia, Pathé, Odeon, Beka, ...)
create table label (
  id bigserial primary key,
  name text not null,
  company text,                -- z. B. Carl Lindström AG
  country text,
  wikidata_id text
);

-- Die Aufnahme = eine Matrize (+ Take); zentraler Knoten
create table recording (
  id bigserial primary key,
  label_id bigint references label(id),
  matrix_raw text not null,     -- wie in der Quelle
  matrix_norm text not null,    -- normalisiert (siehe Abschnitt 7)
  take text,
  recorded_date text,           -- unscharfe Daten zulassen (1902-09?)
  recorded_place text,
  title text,
  work_id bigint,               -- optional, Verweis auf Werk
  unique (label_id, matrix_norm, take)
);

-- Ausgaben/Pressungen: Katalognummern, Doppelseiten, Länderausgaben
create table issue (
  id bigserial primary key,
  recording_id bigint references recording(id),
  label_id bigint references label(id),
  catalog_number text,
  side_number text,
  coupling text,
  country text
);

-- Personen und ihre Rolle auf der Aufnahme
create table person (
  id bigserial primary key,
  display_name text not null,
  gnd_id text, wikidata_id text, viaf_id text, musicbrainz_id text,
  birth text, death text
);
create table recording_person (
  recording_id bigint references recording(id),
  person_id bigint references person(id),
  role text                     -- performer, conductor, composer, lyricist, accompanist
);

-- Digitalisate: wo man es hören kann
create table digital_object (
  id bigserial primary key,
  recording_id bigint references recording(id),
  provider text,                -- SLUB, DNB, BnF, CHARM, Phonobase, ...
  url text not null,
  rights text,
  source_record_id bigint
);

-- Rohdatensatz je Quelle (Provenienz, unverändert gespeichert)
create table source_record (
  id bigserial primary key,
  source text not null,
  external_id text,
  fetched_at timestamptz not null default now(),
  license text,
  payload jsonb not null,
  unique (source, external_id)
);

-- Verknüpfungen mit Begründung
create table link (
  id bigserial primary key,
  source_record_id bigint references source_record(id),
  recording_id bigint references recording(id),
  method text,                  -- matrix_exact | matrix_fuzzy | catalog | title_performer_date | manual
  confidence numeric,           -- 0..1
  status text default 'candidate', -- candidate | confirmed | rejected
  note text
);
```

---

## 7. Kernproblem: Matrizennummern normalisieren

Die Matrizennummer identifiziert die ursprüngliche Aufnahme, wird aber je Label, Zeit und Quelle unterschiedlich geschrieben. Die Normalisierung ist **labelabhängig** und das fachliche Herzstück.

**Anforderungen:**
- Funktion `normalize_matrix(label, raw) -> MatrixKey(prefix, number, suffix, take, size_hint)` je Label-Familie
- Präfixe/Suffixe nicht verwerfen, sondern als eigene Felder erhalten (sie kodieren Größe, Aufnahmeort, Techniker, Serie)
- Sonderzeichen tolerieren (`½`, `+`, Leerzeichen, Bindestriche)
- Bei Unklarheit: Rohwert behalten, `matrix_norm` als bester Versuch, Flag `uncertain`

**Testfälle aus realen Quellen** (Label → Rohwert):
| Label | Rohwerte |
|---|---|
| Gramophone / G&T / HMV | `863 x`, `460g`, `810 B`, `3x`, `3313a`, `1630b`, `2863 R`, `1231F`, `819z`, `2181h`, `2370i`, `9338b`, `312½`, `3074F`, `Cc 20614`, `A 13104`, `Con280` |
| Fonotipia | `xPh 1855`, `xPh 2693`, `xPh 3607` (Präfix: Ph = 19 cm, XPh = 27 cm, XXPh = 30 cm) |
| Odeon | `xxB 7065` |
| Pathé | `54974-GR+`, `55619-GR`, `53105GR+2`, `53067-GR`, `30012-WG`, `64053-RA+` |
| Zonophone | `6143o`, `X-1773` |
| Deutsche Grammophon | `1092x`, `1424bm`, `1427½bm` |
| Columbia | `W142748`, `WAX 3962` |
| HMV (CHARM-Schreibweise) | `CA_18560-1` (Matrize + Take) |

Die Bedeutung einzelner Suffixe muss je Label recherchiert und dokumentiert werden (DAHR-Glossar, CHARM-Einführung, Lotz-Matrizenblöcke als Referenz; nicht kopieren, nur als Wissen nutzen).

---

## 8. Matching-Strategie (Reihenfolge)

1. **Exakt:** Label + normalisierte Matrize (+ Take)
2. **Katalognummer:** Label + Katalog-/Seitennummer, wenn Matrize fehlt
3. **Unscharf:** Titel + Interpret + Jahr + Label (normalisierte Strings, Ähnlichkeitsmaß), immer nur als Kandidat
4. **Personen:** über GND/Wikidata, nicht über Namen allein (Pseudonyme, Namensänderungen, Homonyme)

Jeder Link speichert Methode und Konfidenz. Kandidaten werden in einer einfachen Prüfansicht bestätigt oder verworfen.

---

## 9. Phasen

### Phase 0: Machbarkeitscheck (zuerst, entscheidet über alles Weitere)
- DDB-API-Key beantragen; Schellack-Datensätze von SLUB und DNB abrufen (Stichprobe ~500)
- **Prüfen: Sind Label, Matrizen- und Katalognummern in den Metadaten enthalten und wie sauber?** (Feldanalyse, Anteil befüllter Felder)
- Gleiches für Europeana und Gallica (Stichproben)
- Nutzungsbedingungen aller Quellen aus Abschnitt 5 sichten und in `docs/sources.md` dokumentieren
- **Ergebnis:** kurzer Bericht mit Abdeckung je Quelle und Go/No-Go für Matrix-basiertes Matching

### Phase 1: Normalisierung
- `normalize_matrix` für Gramophone/G&T, Fonotipia, Pathé
- Testsuite mit allen Fällen aus Abschnitt 7
- Unbekannte Muster loggen statt verwerfen

### Phase 2: Import offener Quellen
- DDB (CC0) und ggf. Europeana in `source_record` laden
- Daraus `recording`, `issue`, `person`, `digital_object` erzeugen
- Normdaten: GND-IDs übernehmen, wo vorhanden; Abgleich mit Wikidata

### Phase 3: Verknüpfung und interne Abgleiche
- Duplikate über Quellen hinweg zusammenführen (gleiche Matrize, mehrere Digitalisate)
- **Intern und unveröffentlicht:** Abgleichstests gegen CHARM/EMI/DAHR-Stichproben, um Trefferquoten zu messen
- Prüfansicht für Kandidaten

### Phase 4: Oberfläche
- Suche nach Label + Matrize, Katalognummer, Person, Titel
- Detailseite je Aufnahme: alle bekannten Angaben mit Herkunft, alle hörbaren Exemplare als Links, Normdaten-IDs
- Serverseitig gerendert, indexierbar (schema.org `MusicRecording`)

### Phase 5: Anschluss nach außen
- Export (CSV/JSON-LD), offene Daten nur aus Quellen mit geklärter Lizenz
- Beiträge zu Wikidata/MusicBrainz, wo sinnvoll
- Ergebnisse als Gesprächsangebot an CHARM/KCL und Europa Discographia (ERA)

---

## 10. Nebenanwendung: LexM (nur am Rande)

Dieselbe Infrastruktur kann für das *Lexikon verfolgter Musiker und Musikerinnen der NS-Zeit* (LexM, Universität Hamburg / Akademie der Wissenschaften in Hamburg) Schellackaufnahmen der dort verzeichneten Personen finden. Vorgehen später: Pilot mit 50–100 Personen, Abgleich nur über Namen + Lebensdaten + GND (keine Artikeltexte übernehmen), Ergebnis als **nicht veröffentlichte Liste** an die Projektleitung. Vorher prüfen, ob LexM-Artikel bereits Tonträger verzeichnen. **Nicht Teil der ersten Phasen.**

---

## 11. Offene Fragen

- Wie gut sind Matrizennummern in DDB/SLUB/DNB-Metadaten erfasst? (Phase 0)
- Lizenzen von Europeana, BnF, DAHR, Phonobase, Internet Archive, CHARM-Metadaten
- Gibt es bei Europa Discographia schon ein Datenmodell oder Standards, an die man sich anpassen sollte? (ERA anfragen: earlyrecordingsassociation@surrey.ac.uk)
- Welche Werkidentifikation (GND-Werk, Wikidata, MusicBrainz-Work) wird primär?

---

## 12. Referenzen

- DAHR: https://adp.library.ucsb.edu
- EMI Archive Trust – Gramophone Company Discography: https://www.emiarchivetrust.org/collection/discography/
- CHARM Discography: https://charm.kcl.ac.uk/discography/disco.html
- CHARM Sound Files: https://charm.kcl.ac.uk/sound/sound.html
- Europa Discographia (ERA): https://www.surrey.ac.uk/early-recordings-association/workgroups/europa-discographia
- Deutsche Digitale Bibliothek API: https://api.deutsche-digitale-bibliothek.de
- Phonobase: https://phonobase.org
- Lotz-Verlag Online-Diskographien (nur Referenz): https://www.lotz-verlag.de
- GHT – Gesellschaft für Historische Tonträger: https://phonomuseum.at
