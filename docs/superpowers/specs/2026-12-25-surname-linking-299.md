# Surname-only credits linked through the work or the recording (#299): counts and rule proposal

Status: draft for the owner. Covers steps 1 and 2 of the issue (counts, rule proposal). The
rule changes owner decision V2 (`catalogue/name_linking.py`), so nothing is built before the
owner's OK. Counts are from the local build 19 (`live` schema, 2026-12-25), read-only.

## Definitions

- **Library mention**: a mention whose source has `source.kind = 'holding'` (SLUB, DNB, BnF,
  SBN). Discogs is the only `discography` source.
- **Candidate credit**: a `mention_person` row on a library mention with `person_id is null`,
  no `authority_hints`, and `role_category` not `ensemble`. These are the rows `link_by_name`
  looks at and leaves unlinked. All 470,117 of them come from DNB: BnF, SBN and SLUB credits
  carry authority hints.
- **Surname-only**: `linkable(name)` is true and `name_key(name).given` is empty, the same
  functions `link_by_name` uses. Titles, particles and suffixes are dropped, so "von Wagner"
  has the key `wagner`. Initials such as "K. Weill." or "A. Seifert" have a given name and
  are not counted here.
- **Variant (a), the linked work**: the mention has a non-rejected `mention_work` link with
  method `composer_exact`, `parent_part`, `composer_variant`, `composer_person` or
  `composer_fuzzy`, and that work's `composer_person_id` is a person whose name variants have
  the credit's surname (the `_Group.fits` test of `name_linking`). Only credits in an
  authoring role (`author`, `composer`, `lyricist`, `arranger`) count. Build 19 has no
  `recording_composer`, `recording_majority` or `composer_prefix` links yet. `title_only`,
  `parent_only` and `local` links are left out.
- **Variant (b), the recording**: the credit's mention is linked to a recording (status
  confirmed or candidate). On a mention of that recording, a person is linked by `authority`
  who has a GND or Wikidata ID, has the credit's surname, and has a matching role there: an
  authoring role for an authoring credit, a performing role for a performing credit. The
  recording is `mention.recording_id`, which includes recordings merged in B4. How many
  links need the merge is shown separately.
- **Ambiguous**: more than one person passes the test.

Lyricists cannot be found through the work: `work_person` is empty and `work` stores only a
composer. A librettist credit such as "Piave" can therefore only be found through (b).

## Counts (step 1)

| | credits |
|---|---:|
| candidate credits on library mentions (all DNB) | 470,117 |
| surname-only | **203,677** |
| of these on a mention linked to a recording | 185,004 |

By role: author 164,402, performer 19,666, lyricist 4,478, vocal 4,234, conductor 4,026,
arranger 2,913, composer 2,441, instrumental 1,311, accompanist 144, other 62.

| class | credits | top surnames |
|---|---:|---|
| (a) only | 37,235 | Verdi 3,250, Wagner 2,130, Mozart 1,669, Puccini 1,594, Schubert 1,509, Gounod 1,112, Bizet 936, Rossini 822, Mascagni 760, Brahms 676 |
| (b) only | 3,039 | Gilbert 45, Kennedy 32, Brown 29, Paganini 29, Paddock 29, Weissmann 28, Haydn 26, Menotti 24, Mozart 24, Williams 23 |
| (c) both | 1,082 | Verdi 62, Mozart 54, Wagner 54, Strauss 35, Puccini 34, Ellington 31, Heymann 29, Kern 27, Gershwin 25 |
| (d) neither | 162,321 | Mozart 1,525, Weissmann 1,224, Schubert 1,164, Verdi 1,155, Gilbert 1,059, Brown 1,006, Ambrose 855, Beda 844, Brahms 832, Wagner 830 |

Details:

- **(a)**: 38,317 credits have a match. 38,296 of them have exactly one person, 21 are
  ambiguous (Bach: J. S. or C. P. E.; Strauss: Johann or Richard; Haydn: Joseph or
  Michael). The single-person links come from these methods: `composer_exact` 25,480,
  `composer_fuzzy` 6,825, `parent_part` 5,770, a mix of methods 171, `composer_variant` 50.
- **(a) and shared surnames**: 21,105 of the 38,296 single-person links (55 %) are for a
  surname that at least two identified authors share. The largest are Wagner 2,184, Mozart
  1,723, Puccini 1,628, Schubert 1,529, Mascagni 762, Strauss 673, Schumann 569, Donizetti
  514, Thomas 395, Grieg 367 and Weber 356. In these cases the work link picks the person, so
  a wrong work link can give a wrong person.
- **(a) blocked for other reasons**: in 1,045 credits the work's composer has the surname but
  is not an EERC person (`composer_person_id` is null), so there is nobody to link to. 23
  performing credits match a work composer, such as "Ravel" as conductor or "Lehár" as
  conductor. These are left out.
- **(b)**: 4,121 credits have a match. 3,859 of them have exactly one person, 262 are
  ambiguous (Homer: Louise or Sidney; Lomax: John or Alan; de Curtis: Ernesto or
  Giambattista; Menotti: two Tatiana Menotti rows).
- **(b) and merged recordings**: of the 3,039 credits found by (b) only, 2,208 have their
  match only through a recording merged in B4. 831 have it on their own recording. Today's
  `recording_context` deliberately ignores merged recordings (#104 part a).
- **Why (b) still finds matches on the own recording**: today's `recording_context` already
  checks the own recording. The remaining 991 cases are recordings where a same-surname
  person without an ID also competes. Examples are "Quiroga" next to Manuel López Quiroga, a
  composite person "Mercer - Arlen" next to Harold Arlen, and the duplicate "Henri Berté"
  next to Heinrich Berté. Variant (b) asks for a GND or Wikidata ID, so in these cases the
  person with the ID wins.
- **(b) blocked by the role**: in 964 credits a person with the surname is on the recording,
  but in a different role. Most of them are Discogs release artists, where the composer is
  the main artist with `role_category = performer` (#261 rank 99: Wagner on "Die Walküre").
  In 928 of these the person is known as an author elsewhere and is the only match. 569 of
  those are not covered by (a).
- **(c)**: 1,065 of 1,082 credits name the same person through (a) and (b), 98.4 %. Of the
  17 disagreements, most involve duplicate persons (Kurt Weill 2638 and 6163, Robert Gilbert
  4224 and 144729) or composite persons ("Rodgers und Hart", "George & Ira Gershwin"). One
  is a family case where the work is right: "Strauß" on "Flattergeister" is Josef Strauss
  according to the work, Johann Strauss according to the recording.

### The #261 sample

The sample has 74 person items with the verdict "should" or "missing", on 36 recordings. 21
of these items are surname-only candidate credits.

| | items fixed | recordings no longer missed |
|---|---:|---:|
| (a) | 6 of 74 (rank 1 Wagner ×2, rank 23 Verdi, rank 80 Puccini, rank 88 Berger ×2) | 1 of 36 (rank 1) |
| (b) | 0 | 0 |
| (a) + (b) | 6 | 1 |
| plus (b'), the release-artist exception below | 9 (adds rank 99 Wagner ×3) | 1 |

Why the other surname cases stay open:

- **Work linked only to a local work**: ranks 16 and 96 Brahms, 99 and 112 Wagner, 30
  Lee/Barbour, 82 Russo, 106 Kent. These depend on the works block, not on this rule.
- **No match on the recording**: rank 23 Piave (lyricist) is not credited on any other
  mention of the recording.
- **Nobody to link to**: rank 91 Lüling (person 102372 has no ID), and ranks 44 and 106
  (Young, Squires, Burton) have no EERC person at all.

The other 53 missed items are not surname-only. They are ensembles not found because of
spelling, unsplit performer strings, initials and full names. Their recordings are also
missed for those reasons. **This rule alone does not bring the person-missed rate below
5 %.** On the sample it moves 36/117 to about 35/117. The issue's "Done when" should be
revisited with the owner.

## Rule proposal (step 2)

**Rule W (through the work), proposed:** a surname-only credit in an authoring role on a
mention links to person P when all of these hold:

1. The mention has a non-rejected work link found from the side's own credits (`composer_exact`,
   `parent_part`, `composer_variant`, `composer_person`, `composer_fuzzy`).
2. The composer of that work is P, and P's name variants have the credit's surname.
3. Across all such work links of the mention, P is the only person that fits.

An `author` credit is then shown as `composer`. A credit stays unlinked if the work and the
recording point to different persons (17 cases).

**Rule R (through the recording), optional:** the same credit links to P when rule W finds
nobody and P is the only person on the credit's own recording who is linked by authority,
has a GND or Wikidata ID, has the surname, and has a matching role there.

**Rule R' (release artist), optional:** like rule R, but P may appear in a performing role
(a Discogs release artist) if P is known as an author elsewhere.

Expected links (build 19):

| rule | links | notes |
|---|---:|---|
| W | 38,279 | 21 ambiguous and 17 conflicts left out |
| R on the own recording | about 830 | |
| R including merged recordings | 2,840 | needs B4, against #104 a |
| R' | up to 569 | |

### Where it runs

The step runs in a new rebuild step after B3, because B3 writes the work links. It does not
need B4.

If the owner wants rule R to use merged recordings, the step has to run after B4 instead.
That would also reverse the #104 part a decision for these links.

The existing name links of B2 are not changed. Rule W only looks at credits that are still
unlinked after B2.

Later steps do not pick the new links up as evidence:

- `recording_evidence` (B4) counts only listed `link_method` values.
- The derived performer rows in B8 use performing roles only.

### How the links are marked

The proposal is new `link_method` values:

- `work_composer` for rule W;
- `recording_authority` for rule R and R'.

The migration only widens the `mention_person_link_method_check` constraint: it drops the
constraint and adds it again with the two new values. This is add-only and needs no backfill.

Code consequences:

- **Works build**: `catalogue/works/build.py` `_credits` and `_persons` ignore these methods
  in the incremental build. Otherwise a work link would feed on a person link it produced
  itself (see the #299 comment on `recording_composer`).
- **`link_by_name`**: it only touches unlinked credits and its own `NAME_METHODS`, so it
  leaves the new links alone. The new step therefore has to re-evaluate its own links in
  scope and remove those that no longer hold, the same way name links are never sticky.
- **Role display**: the `_AUTHORED` expression has to include the new methods, so that an
  `author` credit whose link is removed shows as `author` again.

### Risks

| risk | size |
|---|---|
| Wrong work link means wrong person in a shared-surname family | 21,105 links in shared-surname families. The sample's work-wrong rate (10.3 %) gives an upper bound on what may be affected. A wrong work by the right composer still gives the right person. |
| `composer_fuzzy` is the weakest method | 6,857 of the W links (18 %) rely on it alone or with `parent_part`. How many of them are in shared surnames was not counted separately. |
| Rule R: a Discogs name variant puts the wrong person on the recording | Seen in the examples: "De Groot" (instrumental) would go to Herbert Dawson (GND 132400537), because Discogs uses "De Groot" twice as a name variation for him. |
| Persons with duplicate rows | Weill and Gilbert. Links are still correct, but to one of two duplicate rows (#62). |

## Examples

All rows are from build 19, DNB records. Read them as: recording id / mention id, title →
credit (role) → proposed person, with the reason.

### (a) only, correct

| recording / mention | title | credit | proposed person | why |
|---|---|---|---|---|
| 211288 / 275583 | Walthers Preislied : aus der Oper "Die Meistersinger" | Wagner (author) | 15 Wagner, Richard (GND 118594117) | `parent_part` to "Morgenlich leuchtend im rosigen Schein" |
| 60188 / 75284 | Cavalleria rusticana : Osterchor | Mascagni | 894 Mascagni, Pietro (118782428) | `composer_exact` |
| 244903 / 321363 | Harlem Airshaft | Ellington | 4508 Ellington, Duke (118529994) | `composer_exact` "Harlem air shaft" |
| 264548 / 348272 | My ideal | Whiting | 9183 Whiting, Richard A. (1046264915) | `composer_exact` |
| 168109 / 219638 | Ave Maria | Gounod | 69 Gounod, Charles (118718312) | `composer_exact` |
| – / 270918 (no recording) | Liebesfreud (Old Vienna waltz) | Kreisler | 2293 Kreisler, Fritz (119069261) | `composer_exact`; (a) needs no recording |
| #261 rank 88, 155950 | Amoureuse valse | Berger ×2 | 40955 Berger, Rodolphe (174076339) | the linked work names him |

### (a) ambiguous, left unlinked

| recording / mention | title | credit | candidates |
|---|---|---|---|
| 286706 / 379076 | Voices of spring | Strauss | 85 Johann (Frühlingsstimmen, right) and 24 Richard (a song "Frühlingsgedränge", wrong `composer_exact`) |
| 48509 / 151361 | O Haupt voll Blut und Wunden | Bach | 271 J. S. and 10531 C. P. E. (Markus-Passion) |
| 50070 / 62982 | Quartet in D major, op. 64, no. 5 : Allegro moderato | Haydn | 319 Joseph and 48874 Michael (both have an "Allegro moderato") |
| 110326 / 140820 | Annen-Polka | Strauß | 85 and 1353, two Johann Strauss rows (father and son) |

These show that a bare movement title can bring in a second composer of the same family.
Rule W leaves the credit unlinked when that happens. If only the wrong one of the two works
had been linked, rule W would link the wrong person. The 21,105 shared-surname links carry
that risk.

### (a) on a performing credit, left out

| recording / mention | title | credit | work composer |
|---|---|---|---|
| 99728 / 125585 | Boléro : 1re partie | Ravel (conductor) | Ravel, Maurice |
| 173697 / 226857 | Schön ist die Welt : Potpourri | Lehár (conductor) | Lehár, Franz |
| 185885 / 245083 | Friar's point shuffle | Condon (performer) | Condon, Eddie |

These would often be right, because composers did conduct their own works. They stay out
anyway: in the credit the name is in a performing role.

### (b) only

| recording / mention | title | credit | proposed person | why / remark |
|---|---|---|---|---|
| 289666 (own 5344325) / 383336 | Wer weint heute aus Liebe Tränen | Rotter (author) | 2153 Rotter, Fritz (130138258) | composer on a merged entry; he is the lyricist, the work is by Jurmann |
| 194517 / 255411 | So küßt man nur in Wien | Gilbert | 4224 Gilbert, Robert (1191700895) | own recording; a duplicate 144729 exists |
| 75945 / 95643 | A garden in the rain | Dyrenforth | 27287 Dyrenforth, James (1173300198) | own recording, local work |
| 277076 / 365916 | Smile | Parsons | 7316 Parsons, Geoffrey (1115752707) | lyricist of Chaplin's work |
| 362065 (own 5322406) / 331010 | It's been so long | Adamson | 9663 Adamson, Harold (13006646X) | merged recording only |
| 341079 (own 5253076) / 241225 | Sierra Sue | Carey | 36688 Joseph Buell Carey (Wikidata only) | merged recording only |
| 35743 / 45384 | (title not looked up) | De Groot (instrumental) | 31973 Dawson, Herbert | **wrong**: Discogs name variation "De Groot" on Dawson |

### (b) ambiguous, left unlinked

| recording / mention | title | credit | candidates |
|---|---|---|---|
| 54520 / 68448 | The banjo song | Homer | 733 Louise and 48301 Sidney Homer |
| 82888 / 104216 | Goodnight Irene | Lomax | 7632 John Avery and 42740 Alan Lomax |
| 3794 / 125921 | Caro mio ben | Giordani | 782 Tommaso and 1507 Giuseppe |
| 152837 / 197358 | Startime | Rogers | 6050 Rodgers, Richard and 84767 Rogers, Eric |

In the last row, "Rodgers" has the surname `rogers` through a name variant. Rule R would be
wrong here if only Richard Rodgers were on the recording.

### (b) blocked by the role (R' would link)

| recording / mention | title | credit | person on the recording |
|---|---|---|---|
| #261 rank 99, 80797 | Die Walküre, act 3 | Wagner ×3 | 15 Wagner, Richard, a Discogs release artist (`performer`) |
| 53710 / 67432 | Symphony no. 2 in D major, op. 73 | Brahms | 30 Brahms, Johannes as `performer` |
| 254421 / 334026 | Klaverkoncert nr. 1, b-moll, op. 23 | Tschaikowsky | 48 Čajkovskij as `performer` |
| 248992 / 326742 | Ich mach' mir nichts draus | Preil | 33991 Preil, Arthur, a performer and singer, not an author: R' would not link |

### (c) both, agreeing

| recording / mention | title | credit | person |
|---|---|---|---|
| 1653 (own 5180135) / 139417 | "Wiegenlied", op. 49, Nr. 4 | Brahms | 30 Brahms, Johannes |
| 242437 / 317964 | Germania : addio di Vorms | Franchetti | 577 Franchetti, Alberto; SBN names him on a merged entry |
| 191244 / 251837 | Der Vogelhändler : Potpourri | Zeller | 508 Zeller, Carl |
| 287270 / 379930 | Walking shoes | Mulligan | 18753 Mulligan, Gerry |

### (c) disagreeing, left unlinked

| recording / mention | title | credit | work says | recording says |
|---|---|---|---|---|
| 191988 / 252640 | Flattergeister : Walzer | Strauß | 1129 Josef Strauss (right) | 85 Johann Strauss |
| 190601 / 251124 | Annemarie : Soldatenlied | Hollaender | 317 Victor | 10694 Friedrich |
| 282698 / 373365 | Theme from "The Threepenny opera" | Weill | 2638 Kurt Weill (GND) | 6163 Kurt Weill (Wikidata): duplicates |
| 252148 / 331024 | It's easy to remember | Rodgers | 6050 Richard Rodgers | 18490 "Rodgers und Hart" (composite) |

### (d) neither

| recording / mention | title | credit | why nothing |
|---|---|---|---|
| 49203 / 61902 | Overture, "Die Meistersinger" (conclusion) | Wagner | local work only (work missed) |
| #261 rank 96, 109787 | Zweite Symphonie, D-Dur, op. 73 : IV. Satz | Brahms | local work only; nobody named Brahms on the recording |
| 21255 / 27125 | Here am I - broken hearted | de Sylva | local work, nobody on the recording |
| 156702 / 202209 | Cavalleria rusticana : Fior di Giaggiolo | Joanna (performer) | performing credit; no person |
| 238334 / 334084 | Klein vogelyn op groenen tak | Mannenstem (performer) | not a name ("male voice") |

## Runtime (step 3, approach only)

The read-only counting pass over all 203,677 surname-only credits took about 4 minutes.
That figure covers the person index (`_load_index`, 63-90 s: two queries plus Python), the
credits (25-46 s), the work links (31-35 s, in chunks of 20,000 mentions) and the recording
context (39-43 s). The step itself would add updates for about 40,000 rows.

To time it before a full run:

1. Run the step on a rebuild sample with a scope of 10,000 surname-only credits, picked by
   mention id like `link_by_name(conn, recording_ids, source_record_ids)`. Log progress with
   `Progress`.
2. Split the time into a fixed part (the person index) and a per-credit part.
3. Extrapolate the full run as fixed part + 20.4 × the per-credit time.

Expected: well under 10 minutes, far below half of the 6-hour job limit. Only rows whose
link changes are written, so a repeat run writes nothing.

## Decisions for the owner

1. **Rule W**: approve it as an exception to V2? A surname alone may link to the composer of
   the work linked to the same side, only for authoring credits, only with one candidate.
2. **Shared surnames**: allow all five methods (38,279 links), or only `composer_exact` and
   `parent_part` where the surname is shared by several identified authors? The second
   option drops at most the 6,857 links that rely on `composer_fuzzy`. The share among
   shared surnames has to be counted before that decision.
3. **Rule R**: leave it out, allow it on the own recording only (about 830 links), or also
   through merged recordings (2,840 links, against #104 part a)?
4. **Rule R'** (Discogs release artist who is a known author): include it (up to 569 links,
   fixes sample rank 99)?
5. **Marking**: accept the new `link_method` values `work_composer` and `recording_authority`
   and a widened check constraint?
6. **Expectations**: the rule fixes 6 of the 74 missed person items in the sample. On its own
   it does not reach the 5 % target of #261. Most of the remaining surname cases need the
   work to be found (works block). The rest are ensemble and credit parsing problems.

## Appendix: queries

All runs were read-only. psql sessions used `statement_timeout = '300s'` or `'60s'`. The
Python pass ran in the running `catalogue` container (`docker compose exec -T catalogue
python -`) with `default_transaction_read_only=on`. It reused `linkable`, `name_key`,
`_load_index` and `_Group.fits` from `catalogue/name_linking.py`.

```sql
-- Q1 candidate credits on library mentions (surname-only filtered in Python)
select mp.mention_id, mp.position, mp.name_as_credited name, mp.role_category cat,
       m.recording_id, coalesce(m.own_recording_id, m.recording_id) own_rec, m.link_status,
       s.code src, r.external_id ext, m.title
from mention_person mp join mention m on m.id = mp.mention_id
join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id
where mp.person_id is null and cardinality(mp.authority_hints) = 0 and s.kind = 'holding'
  and mp.role_category is distinct from 'ensemble';

-- Q2 work links of those mentions (chunks of 20,000 mention ids)
select mw.mention_id, mw.method, w.id work_id, w.title, w.composer_person_id, w.composer_text, w.composer_key
from mention_work mw
join work w on w.id = coalesce((select rd.new_id from work_redirect rd where rd.old_id = mw.work_id), mw.work_id)
where mw.mention_id = any(%s) and mw.status <> 'rejected';

-- Q3 persons linked by authority per recording (merged and own), chunks of 20,000 recording ids
select m.recording_id, coalesce(m.own_recording_id, m.recording_id) own_rec, mp.person_id,
       coalesce(mp.role_category, 'other') cat
from mention m join mention_person mp on mp.mention_id = m.id
where (m.recording_id = any(%(ids)s) or m.own_recording_id = any(%(ids)s))
  and m.link_status = any('{confirmed,candidate}') and mp.link_method = 'authority';

-- Person index: _load_index (select id, name, gnd/wikidata from person; authority-linked
-- name_as_credited and role categories per person from mention_person)

-- Checks
select method, status, count(*) from mention_work group by 1, 2;
select role_category, link_method, count(*) from mention_person group by 1, 2;
select name_as_credited, count(*) from mention_person
 where person_id = 31973 and link_method = 'authority' group by 1;
```

How the Python pass classifies each surname-only credit, as described above:

- (a) = the composer persons of the allowed work links that fit the surname, for authoring
  credits only;
- (b) = the fitting persons from Q3 that have a GND or Wikidata ID, are not only an
  ensemble, and have a matching role;
- the sample is mapped by (source, external_id, `name_as_credited`) from
  `D:\catalogue-data\reference\sample\verdicts-agents-final-build17.json`, items with the
  verdict "should" or "missing".
