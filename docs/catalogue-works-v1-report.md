# Work level v1: local run report (2026-12-05)

Code: `catalogue/works/` (plan `docs/superpowers/plans/2026-12-05-work-level-v1.md`). Run on the local
full import (1,339,042 public mentions) after migration 012, with the owner's OK. Only the GND load
was written; every build below was a dry run (rolled back), so `mention_work` is still empty locally.

## Runtime

| Step | Measured locally | Full data | Staging estimate |
|---|---|---|---|
| `fetch-gnd-works` | 347,802 records in 179 s, 54 MB gzip | same | a few minutes |
| `load-works` | 347,802 works in 10 min (repeat: ~6 min, 0 rows written; measured on 10,000 records: 14 s / 9 s) | 10 min | 20-25 min |
| `build-works`, first run | 50,000 Discogs sides 148 s (2.96 ms/side), 30,000 DNB sides 84 s (2.8 ms/side), plus 8 s index load; peak 744 MB | about 65 min | 1.5-2.2 h (below the 3 h limit) |
| `build-works`, repeat | unchanged sides are skipped by digest | minutes | minutes |

Load result: 347,802 works, 347,799 with titles, 48,747 `part_of` relations, 104,295 works whose
composer is a person in our database (by GND ID).

Before two optimisations the first build was estimated at 4.5 h (random 10,000 sides: 307 s,
2.3 GB): fuzzy matching compared every side with every title of its composer (9.3 million
similarity computations per 10,000 DNB sides). Now an inverted trigram index per composer (built on
first use, LRU of 20,000 composers) and exact matches by dictionary lookup.

## Coverage in a sample

Sample: 19,986 sides (every 67th mention id), dry run, nothing kept.

`BuildStats(mentions=19986, skipped_unchanged=0, linked=4371, candidates=4681, local_works_created=8111, no_work=14, unmatched=15601, rows_written=14032)`

Per source (contiguous blocks of 10,000 sides, before the designation fix below):

| Source | Linked to a GND work | No GND work (local work or none) | Local works created | No work (speech etc.) |
|---|---:|---:|---:|---:|
| DNB | 45 % | 55 % | 3,397 | 0.2 % |
| Discogs | 18 % | 82 % | 4,723 | 0 % |
| BnF | 9 % | 91 % | 1,703 | 0 % |

Popular and dance music is rarely in the GND; the CCE (v3) is meant for it. Most sides with a
composer credit and no GND match get a local work (owner rule: composer known -> local work).

## Fix found in the sample

The GND has variant titles such as "1. Satz" or "Nr. 2". They linked a side of Chopin's concerto
no. 2 ("Klavierkonzert Nr. 2 in F-moll, op. 21 : 1. Satz, 3. Teil") to concerto no. 1. Movement and
number designations are no longer work titles in the index, and a title that names more than 3
works of one composer counts as ambiguous ("Ouvertüre"). Effect on the sample: composer_exact links
3,389 -> 2,886, links marked as translation 802 -> 294.

## Open points for later versions

- Spoken word with an author credit (Goethe, "Gesprochen von") can match a musical work of the same
  name; credits with a speaking role should make a side non-musical (v2).
- `title_only` (no composer, long title naming one GND work, confidence 0.4) links popular songs to
  art works of the same name ("Hansel And Gretel" by Richard Hayes -> Humperdinck's opera): the owner's
  judgement of these samples decides whether the rule needs 4 words or goes.
- A side of a work whose part is not in the GND links only the parent (`parent_only`); local part
  works under an anchored parent are v2.
- GND variants carry no language, so translated titles count as `original`; the work page's
  "translations" group needs language data.

## Samples for review

12 links per method from the sample above, with the real rows (source record, side title, credits,
matched work, its parent and variant titles).


## composer_exact (2,886 links in the sample)

| # | Source / id | Side title | Credits | Work (anchor) | Part of | Variant titles | Method | Conf. |
|---:|---|---|---|---|---|---|---|---:|
| 1 | dnb 381302261 | Also sprach Zarathustra : 6. Teil | Richard Strauß (1864-1949); Clemens Krauß (Dirigent) | Also sprach Zarathustra (gnd 300156251) |  | Ainsi parlait Zarathoustra; Així parlà Zaratustra; Así habló Zaratustra; Assim falou Zaratustra; Così parlò Zarathustra; Thus spake Zarathustra | composer_exact | 0.9 |
| 2 | dnb 380895277 | Epiphanias : (Epiphany) | Wolf; Heinrich Schlusnus | Epiphanias (gnd 300271239) | Gedichte von Goethe | Die Heiligen Drei König mit ihrem Stern; Epiphanias; Gedichte von Goethe <Epiphanias>; Gedichte von Johann Wolfgang von Goethe. Epiphanias | composer_exact | 0.9 |
| 3 | discogs 33555033 | La Cumparsita | Lecuona Cuban Boys; Mantovani's Orchestra For Dancing; Alex Moore (3); Mantovani's Orchestra For Dancing; Matos - Rodriguez (Written-By) | La cumparsita (gnd 1096828065) |  |  | composer_exact | 0.9 |
| 4 | discogs 14194692 | Who | Mr. "X" (2); Harbach (Written By); Hammerstein (Written By); Kern (Written By) | Who? (gnd 1204385602) | Sunny | Who? | composer_exact | 0.9 |
| 5 | dnb 381647919 | C' est si bon : Foxtrot | Henri Betti (Musik); Deutscher Text von Ralph Maria Siegel; Jazzorchester Kurt Edelhagen; Rita Gallos (Gesang) | C'est si bon (It's so good) (gnd 120950314X) |  | C'est si bon; It's so good | composer_exact | 0.9 |
| 6 | discogs 10878660 | Aida | Leo Slezak, K. K. Hofopernsänger; Giuseppe Verdi (Composed By); William Sinkler Darby (Engineer [Uncredited]); Leo Slezak, K. K. Hofopernsänger (Tenor Vocals) | Aida (gnd 300164971) |  |  | composer_exact | 0.9 |
| 7 | bnf ark:/12148/cb37969128z | La Tosca / La Tosca (side uncertain) | Puccini, Giacomo (230); Villabella, Miguel (721); Ruhlmann, François (250) | Tosca (gnd 300122470) |  |  | composer_exact | 0.9 |
| 8 | dnb 38086682X | Konzert-Etüde für Klavier : Waldesrauschen | Fr. Liszt; Sigfried Grundeis (Gespielt von) | Etüden, Kl, R 6. Waldesrauschen (gnd 300279507) |  | Etüden, Kl R 6. Waldesrauschen; Waldesrauschen | composer_exact | 0.9 |
| 9 | dnb 380033488 | Quintett in A-Dur, op. 114 (Forellenquintett) : 5. Satz: Finale (Allegro giusto), 1. Teil | Schubert; Artur Schnabel und Onnou, Prevost und Maas vom Pro Arte-Quartett und Claude Hobday | Quintette, Violine, Viola, Violoncello, Kontrabass, Klavier, D 667 (A-Dur) (gnd 300141475) |  | Die Forelle; Forellenquintett; Forellen-Quintett; Forellenquintett, op. posth. 114; Klavierquintett, op. posth. 114; La truite | composer_exact | 0.9 |
| 10 | slub VHZLO7G5YNRLR36WXDPKAKEPDULLXLCN | Good-Bye / (Tosti) | Tosti, Francesco Paolo (Komponist) | Good-bye (gnd 106279768X) |  | Addio; Cadon stanche le foglie al suol; Falling leaf, and fadding tree | composer_exact | 0.9 |
| 11 | slub KHRMVMRGOHEVM7P2GMLASIHM2YU5PVN4 | Macbeth : Rezitativ und Arie "Etwas rascher, mein Junge" (Studio il passo, o mio figlio) / (Verdi) | Verdi, Giuseppe (Komponist); Andrésen, Ivar (Interpret, Bass) | Macbeth (gnd 300165838) |  |  | composer_exact | 0.9 |
| 12 | discogs 4686257 | Last Night I Dreamed You Kissed Me | The Rhythm Band; Irving Brodsky (Arranged By [Uncredited]); The Rhythm Band (Band); Nigel Hewitt (Banjo [Uncredited], Violin [Uncredited]); Harry Evans (Brass Bass [Uncredited]); Harry Hines (Clarinet [Uncredited], Alto Saxophone [Uncredited]); Les Norman (Clarinet [Uncredited], Alto Saxophone [Uncredited]); Bob Manning (5) (Drums [Uncredited]); George Fisher (3) (Leader [Uncredited], Directed By [Uncredited]); Peter Yorke (2) (Piano [Uncredited]); Ken Warner (Tenor Saxophone [Uncredited]); Pat Whelan (Tenor Saxophone [Uncredited]); Bill Morley (Trombone [Uncredited]); Freddy Pitt (Trumpet [Uncredited]); Harry Wilde (Trumpet [Uncredited]); Lombardo (Written-By) | Last night I dreamed you kissed me (gnd 1226477275) |  |  | composer_exact | 0.9 |


## composer_fuzzy (695 links in the sample)

| # | Source / id | Side title | Credits | Work (anchor) | Part of | Variant titles | Method | Conf. |
|---:|---|---|---|---|---|---|---|---:|
| 1 | dnb 380479478 | Romeo's reverie and fête of the capulets (Romeo and Juliet) : conclusion | Berlioz; Hamilton Harty (conducting); London Philharmonic Orchestra | Roméo et Juliette (gnd 300019386) |  | Roméo & Juliette; Romeo und Julie; Romeo y Julieta; Sinfonie dramatique avec chœurs; Symphonie dramatique avec chœurs | composer_fuzzy | 0.6 |
| 2 | discogs 12501278 | Oh, Mein Papa | Maj Lindström; Sune Waldimirs Orkester (Accompanied By); Britt Hallquist (Written-By); Paul Burkhard (Written-By) | O mein Papa (gnd 1048234207) | Das Feuerwerk | Der schwarze Hecht. O mein Papa; O mein Papa | composer_fuzzy | 0.79 |
| 3 | dnb 382632982 | Wanderers Nachtlied : ein Gleichnis, Erlkönig, aus "Deutsche Sprache - deutsches Lied" | Goethe, herausgegeben von Prof. F. K. Roedemeyer; R. Wittsack (Gesprochen von) | Wandrers Nachtlied (gnd 1423950216) |  |  | composer_fuzzy | 0.77 |
| 4 | dnb 382202511 | Rose Marie (Abridged) : Rose Marie | Harbach; Hammerstein II; Friml; Stothart; Nelson Eddy; Howard Chandler Chorus; Leon Arnaud (cond. by) | O Rose Marie (gnd 300286279) |  |  | composer_fuzzy | 0.85 |
| 5 | dnb 380057859 | Bald prangt, den Morgen zu verkünden. Szene 3 Knaben - Pamina aus "Die Zauberflöte" | Mozart (1756-1791); Elisabeth Grümmer (Sopran), 3 Regensburger Domspatzen und die Berliner Philharmoniker; Wilhelm Schüchter (Dirigent) | Bald prangt, den Morgen zu verkünden (gnd 300458835) | Die Zauberflöte | Bald prangt; Bald prangt, den Morgen zu verkünden; Die Zauberflöte. Bald prangt; Die Zauberflöte (Bald prangt, den Morgen zu verkünden) | composer_fuzzy | 0.62 |
| 6 | dnb 381066371 | Hochzeitsmarsch a. d. "Sommernachtstraum" | Mendelssohn-Bartholdy; Emil Roósz | Hochzeitsmarsch (gnd 300102704) | Musik zu Ein Sommernachtstraum | Ein Sommernachtstraum. Hochzeitsmarsch; Ein Sommernachtstraum von Shakespeare. Hochzeitmarsch; Hochzeitmarsch; Hochzeitsmarsch; Marcha nupcial; Marche nuptiale | composer_fuzzy | 0.89 |
| 7 | discogs 9959262 | Alborado Del Gracioso ― Part 2 (Miroirs No. 4) | Dinu Lipatti; Ravel; Ravel (Composed By); Dinu Lipatti (Piano) | Alborada del gracioso (gnd 300125100) |  | Fassung Orch; Miroirs. Alborada del gracioso. Fassung Orch | composer_fuzzy | 0.83 |
| 8 | discogs 36045733 | In Harlem's Araby | The Memphis Jazzers; The Kentucky Serenaders; Wilbur Sweatman (Clarinet); Mike Mosiello (Cornet); Porter Grainger (Piano); Andy Sanella (Saxophone); The Memphis Jazzers; Grainger (Written-By) | Harlem's Araby (gnd 1241364400) |  |  | composer_fuzzy | 0.83 |
| 9 | discogs 5038475 | Fantasia Impromptu / Berceuse (side uncertain) | Eileen Joyce; Chopin (Composed By); Eileen Joyce (Soloist, Piano) | Impromptus, Klavier, op. 66 (cis-Moll) (gnd 300036981) |  | Fantaisie impromptu; Fantasie Impromptu; Impromptus, Kl, op. 66 | composer_fuzzy | 0.81 |
| 10 | discogs 15414117 | Sunny Side Of The Street | King Cole Trio; Johnny Miller (2) (Bass [Uncredited]); Lee Young (2) (Drums); Oscar Moore (Guitar [Uncredited]); Nat King Cole (Piano [Uncredited], Vocals); Jimmy Mc Hugh (Written-By) | On the sunny side of the street (gnd 1121335276) |  |  | composer_fuzzy | 0.92 |
| 11 | discogs 32132004 | Våren - Elegiske Melodier Nr. 2 | Willem Mengelberg; Amsterdam Concertgebouw Orkester; Edvard Grieg (Composed By) | Våren (gnd 1047835177) | Elegiske melodier | Elegiac melodies. Last spring; Elegische Melodien. Letzter Frühling; Last spring; Letzter Frühling; Våren | composer_fuzzy | 0.83 |
| 12 | dnb 381995593 | There's no business like show business : from M.G.M. film "Annie get your gun" | Berlin; Betty Hutton; Howard Keel; Louis Calhern; Keenan Wynn; M.G.M. Studio Orchestra; Adolph Deutsch (conducted by) | There's no business (gnd 300382049) | Annie get your gun |  | composer_fuzzy | 0.69 |


## parent_only (125 links in the sample)

| # | Source / id | Side title | Credits | Work (anchor) | Part of | Variant titles | Method | Conf. |
|---:|---|---|---|---|---|---|---|---:|
| 1 | dnb 1024167550 | Oh! Dio! Mimi! - Death Scene, act 4, part 2 : "La Bohème" | Puccini; Lucrezia Bori (soprano); Tito Schipa (tenor) | La bohème (gnd 300122098) |  | Scene de la vie de bohème | parent_only | 0.5 |
| 2 | dnb 382225716 | Gerichts-Szene : aus der Operette "Die geschiedene Frau" | Leo Fall; Hubert Marischka und Richard Waldemar mit Chor des k. k. priv. Karltheater und Orchesterbegl. unt. pers. Leitung des Komponisten | Die geschiedene Frau (gnd 1024142345) |  |  | parent_only | 0.5 |
| 3 | dnb 380728702 | Ach Gott - was sind die Männer dumm : a. d. Operette "Drei alte Schachteln" | Walter Kollo; Rideamus; Claire Waldoff | Drei alte Schachteln (gnd 30089628X) |  |  | parent_only | 0.5 |
| 4 | dnb 381154351 | Komm her und schau (Terzett) - Finale I. Akt : aus "Der Zigeunerbaron" | Joh. Strauss; Emmy Funk; Berta Seidl; Vera Rozsa; H. Meyer-Welfing; Rolf Telasko; Fritz Krenn; N.-Ö. Tonkünstler-Orchester; Max Schönherr (Dirigent) | Der Zigeunerbaron (gnd 300155719) |  | The gypsy baron | parent_only | 0.5 |
| 5 | dnb 381296083 | Mutterl-Lied : aus dem Film "Küssen ist keine Sünd" | Edmund Eysler; Elfie Mayerhofer (Sopran); Alois Melichar (Dir.) | Küssen ist keine Sünd' (gnd 300050933) | Bruder Straubinger |  | parent_only | 0.5 |
| 6 | dnb 380055155 | Tränen, vom Freunde getrocknet : "Don Juan" | Mozart; Aksel Schiötz; Egisto Tango (Leitung) | Don Giovanni (gnd 30010782X) |  | Der bestrafte Wüstling oder Don Giovanni; Don Juan; Don Juan oder der steinerne Gast; Il dissoluto punito ossia Il Don Giovanni | parent_only | 0.5 |
| 7 | dnb 381768384 | "Anklang" : aus "Heut und ewig". Liederkreis für Chor a capella nach Gedichten von Goethe | Ernst Pepping; Spandauer Kantorei; Gottfried Grote (Dir.) | Heut' und ewig (gnd 1066881715) |  |  | parent_only | 0.5 |
| 8 | dnb 38000321X | Ich schloss die Augen : "Manon" | Massenet; Tito Schipa | Manon (gnd 300100035) |  |  | parent_only | 0.5 |
| 9 | dnb 38013862X | Schlaf', du teuerster Knabe mein : "Peer Gynt" | Grieg; Margarete Teschemacher; Fritz Zweig (Dirigent) | Peer Gynt-suite (gnd 300874057) |  | Peer Gynt; Per Gjunt | parent_only | 0.5 |
| 10 | dnb 380387174 | Wie ich selig : aus "Tristan und Isolde" | Wagner; Heinrich Knote (Kammersänger) | Tristan und Isolde (gnd 300170483) |  | Tristan and Isolde; Tristan & Isolde | parent_only | 0.5 |
| 11 | slub 22AQBUZQ2U2PK6VKKHUOC3YPURU6XODL | Schlußgesang der Rheintöchter: "Ihrem Ende eilen sie zu" : aus "Rheingold" / von Wagner | Wagner, Richard (Komponist); Arndt-Ober, Margarethe (Interpretin, Alt); Skilondz, Adelaide A. von (Interpretin, Sopran); Scheele-Müller, Ida von (Interpretin, Alt); Koerfer, Fritz (Interpret, Bariton); Sommer, Kurt Christoph Gottfried (Interpret, Gesang) | Vorabend: Das Rheingold (gnd 300170238) | Der Ring des Nibelungen | Das Rheingold; Der Ring des Nibelungen. Das Rheingold | parent_only | 0.5 |
| 12 | dnb 382121953 | Gebet aus "Rienzi" : "Allmächtiger Vater" | Rich. Wagner; Hendrik Appels (Tenor) | Allmächt'ger Vater (gnd 300170297) | Rienzi, der Letzte der Tribunen | Allmächt'ger Vater; Allmächt'ger Vater blick herab; Allmächtiger Vater; Gebet; Rienzi <Allmächt'ger Vater>; Rienzi, der Letzte der Tribunen. Allmächt'ger Vater blick herab | parent_only | 0.5 |


## title_only (975 links in the sample)

| # | Source / id | Side title | Credits | Work (anchor) | Part of | Variant titles | Method | Conf. |
|---:|---|---|---|---|---|---|---|---:|
| 1 | discogs 4614050 | Hansel And Gretel | Richard Hayes; June Winters | Hänsel und Gretel, Ir 1 1 3 (gnd 300077742) |  | Hansel and Gretel; Hansel e Gretel; Hänsel et Gretel; Hänsel & Gretel; Hänsel und Gretel (Märchenoper) | title_only | 0.4 |
| 2 | discogs 13881588 | Willie The Weeper / Come Back Sweet Papa (side uncertain) | The Dutch Swing College Band; Dick Bakker (2) (Banjo); Chris Bender (Bass); Dim Kesber (Clarinet); Peter Schilperoort (Clarinet); Aric Merkt (Drums); Joop Schrier (Piano); Wim Kolstee (Trombone); Kees Van Dorsser (Trumpet) | Willie the weeper (gnd 1225434998) |  |  | title_only | 0.4 |
| 3 | discogs 24716066 | Pour Un Baiser / Rendez-moi Son Amour (side uncertain) | Tito Fuggi Et Son Orchestre De Tangos | Pour un baiser (gnd 1062744543) |  |  | title_only | 0.4 |
| 4 | bnf ark:/12148/cb37892633p | Le rappel des oiseaux / Menuet (side uncertain) | Rameau, Jean-Philippe (570); Ysaÿe, Eugène (570); Tarjuo, Blanche (590) | Le rappel des oiseaux (gnd 300124651) | Pièces avec une méthode pour la mécanique des doigts | Le rappel des oiseaux; Pièces de clavecin (1724). Le rappel des oiseaux; Pièces de clavecin avec une méthode pour la mécanique des doigts <Le rappel des oiseaux> | title_only | 0.4 |
| 5 | bnf ark:/12148/cb38071058g | Gavotte- Stéphanie |  | Stephanie-Gavotte (gnd 300769881) |  | Gavotte "Stephanie"; Stefanie-Gavotte; Stephanie | title_only | 0.4 |
| 6 | discogs 13572180 | Cecilia / I Can't Give You Anything But Love (side uncertain) | Rose Murphy | I can't give you anything but love (gnd 1150340789) |  | I can't give you anything but love baby | title_only | 0.4 |
| 7 | discogs 6884071 | C'est Si Bon / A Dear John And Marsha Letter (side uncertain) | Stan Freberg | C'est si bon (It's so good) (gnd 120950314X) |  | C'est si bon; It's so good | title_only | 0.4 |
| 8 | discogs 28986031 | Somewhere A Voice Is Calling / I Shall Never Cease To Love You (side uncertain) | Robert Carr (2) | Somewhere a voice is calling (gnd 1214013511) |  |  | title_only | 0.4 |
| 9 | discogs 11067787 | Carry Me Back To Old Virginny / My Old Kentucky Home (side uncertain) | Marian Anderson; Charles O'Connell (Conductor); Marian Anderson (Contralto Vocals); Victor Symphony Orchestra (Orchestra); R.S. Wise (Producer [Uncredited]) | Carry me back to old Virginny (gnd 1230432779) |  |  | title_only | 0.4 |
| 10 | discogs 13756887 | Tuxedo Junction | Ken 'Snakehips' Johnson And His West Indian Orchestra | Tuxedo Junction (gnd 116230670X) |  |  | title_only | 0.4 |
| 11 | discogs 11974461 | La Chanson Du Gondolier / Une Etoile Qui Passe (side uncertain) | Tino Rossi; Marcel Cariven (Conductor [Orchestra]) | La chanson du gondolier (gnd 1221286846) |  | Romance sans paroles, op. 122; Romanzen, Klavier, op. 122 | title_only | 0.4 |
| 12 | bnf ark:/12148/cb38627917t | Plink, plank, plunk | Atwell, Winifred (545) | Plink, plank, plunk! (gnd 1307448313) |  |  | title_only | 0.4 |


## local (9,337 links in the sample)

| # | Source / id | Side title | Credits | Work (anchor) | Part of | Variant titles | Method | Conf. |
|---:|---|---|---|---|---|---|---|---:|
| 1 | discogs 8168900 | Filomé | Carlo Carcassola en zijn Orkest; Carlo Carcassola (Conductor); Carlo Carcassola en zijn Orkest (Orchestra); Ugo Adduci (Vocals); Adduci (Written-By) | Filomé (local adduci\|filome) |  | Filomé | local |  |
| 2 | discogs 2600370 | Styck. N:O 31-33 | Professor Daniel Jones; Professor Daniel Jones (Narrator); Björkelund (Written-By); Danielsson (Written-By) | Styck. N:O 31-33 (local bjorkelund\|styck n o 31 33) |  | Styck. N:O 31-33 | local |  |
| 3 | discogs 12685801 | Bubbelgum = Choo'n Gum | Lisbeth Bodin; Henry Lindblom; Lisbeth Bodin; Lisbeth Bodin; Jerrys Orkester (Accompanied By); Gunnar Wersén (Lyrics By [Swedish]); Mizzy (Written-By) | Bubbelgum (local mizzy\|bubbelgum) |  | Bubbelgum; Choo'n Gum | local |  |
| 4 | dnb 1044940999 | Freundesgroß : Marsch | Löhr; Dachauer Bauernkapelle | Freundesgroß (local lohr\|freundesgross) |  | Freundesgroß | local |  |
| 5 | bnf ark:/12148/cb37938677p | [Titre ?] |  | [Titre ?] (local -\|titre) |  | [Titre ?] | local |  |
| 6 | discogs 36545674 | Pres Du Ciel | Tohama; Ludo Langlois Et Son Orchestre; Legrand (Arranged By); Lemarchand (Written-By); Muray (Written-By) | Pres Du Ciel (local lemarchand\|pres du ciel) |  | Pres Du Ciel | local |  |
| 7 | dnb 382330188 | Un bal chez le ministre : chansonette | de Jouberti; Lejal (Chanté par) | Un bal chez le ministre (local jouberti\|bal chez le ministre) |  | chansonette; Un bal chez le ministre | local |  |
| 8 | dnb 382580648 | Mehr kann man nicht verlangen : Originalcouplet | Otto Reutter; Otto Reutter (Gesungen von); Seidler-Winkler (Kapellmeister) | Mehr kann man nicht verlangen (local reutter\|mehr kann man nicht verlangen) |  | Mehr kann man nicht verlangen; Originalcouplet | local |  |
| 9 | discogs 26916542 | Ok'l Baby Dok'l | The Page Cavanaugh Trio; Lloyd Pratt (Bass); Al Viola (Guitar); Page Cavanaugh (Piano); Inez James (Written-By); Sidney Miller (Written-By) | Ok'l Baby Dok'l (local james\|ok l baby dok l) |  | Ok'l Baby Dok'l | local |  |
| 10 | discogs 12046320 | Irgendwann | Benny de Weille Mit Großem Tanz-Orchester; Dorle Rath (Vocals); Rudolf Maluck (Written-By) | Irgendwann (local maluck\|irgendwann) |  | Irgendwann | local |  |
| 11 | discogs 15477360 | Long Way To Go | The Four Bells (2); Blues Express Orch.; Mitchell (Written-By); DeJesus (Written-By) | Long Way To Go (local dejesus\|long way to go) |  | Long Way To Go | local |  |
| 12 | dnb 381989976 | Lagwood walk | Norvo; Red Norvo; Easy bounce | Lagwood walk (local norvo\|lagwood walk) |  | Lagwood walk | local |  |


