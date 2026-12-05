# Disc merge v1: dry run on the local full database

Date: 2026-12-05. Branch `feature/disc-merge`. Spec: `docs/superpowers/specs/2026-12-05-disc-merge-design.md`.
Nothing was written; migration 013 (schema only) was applied locally.

## Runtime

| Run | Records | Wall time |
|---|---:|---:|
| `--dry-run --limit 10000` (first 10,000 records, all SLUB) | 10,000 | 2 min 6 s (cold cache) |
| `--dry-run` (all DNB + SLUB records) | 341,884 | 1 min 8 s |

Reading the side links scans all DNB and SLUB payloads regardless of `--limit`, so the sample
costs about as much as the full read. The real run adds about 163,000 single-row updates in
17 batches of 10,000 plus the redirects; expected well under 30 minutes, far below half of the
6-hour pipeline limit. The real-run time is an estimate, not a measurement (the dry run writes nothing);
watch the progress line of the first batch on staging and extrapolate from it.

## Result

| Count | Value |
|---|---:|
| Records read (DNB + SLUB, withdrawn included) | 341,884 |
| Side links | 165,020 |
| DNB links to a record not in the data | 298 |
| Records that move to another disc | 163,357 |
| Merged discs, DNB | 157,152 |
| Merged discs, SLUB | 6,205 |
| Not merged: group larger than two | 83 |
| Not merged: different labels (DNB only) | 15 |

SLUB gives 6,205 merged discs, while the spec counted 9,103 shelfmarks held by exactly two
records. The numbers measure different things: a record with several shelfmarks ("A & B") shares
more than one shelfmark with its partner, and `load_links` collects the pairs in a set, so such a
pair counts once.

Numbers are from the dry run after the review fixes (label check DNB-only, hand `confirmed`
overrides it, shelfmark suffix " (Signatur)" stripped; only that suffix occurs, 6 times).

## Reference cases (checked against the spec's expected results)

| Case | Records (own disc → disc after merge) | As expected |
|---|---|---|
| Battistini 052305/052306, shelfmark 1527 & 7911 | 7233 → 7233, 8017 → 7233 | yes |
| Battistini, shelfmark 6472 | 9755 → 9755, 9809 → 9755 | yes |
| Battistini 1409 (shelfmark 6961), 2609 (Bestellnummer 76084) | unchanged | yes |
| Gigli DB 3158 (`/disc/12366`) | 12366 → 685 (with 32-4830, Serenade) | yes |
| Gigli DB 2304 (`/disc/13216`) | 13216 stays (with 32-4828, Intermezzo) | yes |
| DNB Decca F 2052 Pt. 1 / Pt. 2 | 176519, 176520 → 176519 | yes |

## Observations for the review

- **Album auto-couplings are real single discs.** HMV D 7597 joins "1st movement (1st record)"
  (A 56824) with "4th mov. (2nd record)" (A 56831). Both DNB records say D 7597 and
  "1 Schellackplatte", and 777 links them: side 1 and the last side of a set on one disc, as
  sets for record changers were coupled. The merge is right.
- **Different labels (15, DNB).** Mostly Odeon and its Hungarian Jumbola/Jumbo pressings, one
  physical disc catalogued under two label names. They stay apart in v1 as the spec says; the
  owner may confirm them by hand or decide a rule. SLUB pairs with different label designs
  ("Schallplatte Grammophon" / "Monarch Record Gramophone", shelfmark 8551) now merge.
- **Groups larger than two (83).** Mostly SLUB: two records of the same side plus the other side
  on one shelfmark (e.g. "Herr Pietsch", 941356 twice), album shelfmarks without order numbers,
  or the same disc catalogued four times (Eterna, shelfmarks 6016 & 3478). These are duplicates
  of one side, which is pass v2.

## Dry-run report

### Report as printed by the job

| Count | Value |
|---|---:|
| records | 341,884 |
| records_moved | 163,357 |
| records_returned | 0 |
| missing_target | 298 |
| redirects_set | 163,357 |
| redirects_deleted | 0 |

## Merged discs per source

| Source | Discs |
|---|---:|
| dnb | 157,152 |
| slub | 6,205 |

## Not merged, by reason

| Reason | Groups |
|---|---:|
| cross_label | 15 |
| size | 83 |

### cross_label (first 15 of 15)

| Record | Label / number | Title | Matrix | Shelfmark | Disc |
|---|---|---|---|---|---:|
| dnb 1194875564 | Odeon (LC 0015) 15450; Odeon Record  | Am E[...]ufplatze : [...] | He 175 |  | 16225 |
| dnb 1194875610 | Jumbola-Record (LC 0402) 15461; "Odeon gyártmány"  | Schützen-Marsch | He 186 |  | 35622 |
| | | | | | |
| dnb 1194874770 | Odeon (LC 0015) 15452; Odeon Record  | Aus dem Walde : Ländler | He 177 |  | 17025 |
| dnb 1194874983 | Jumbola-Record (LC 0402) 15459; "Odeon gyártmány"  | Erinnerung : Polka | He 184 |  | 23028 |
| | | | | | |
| dnb 382554817 | Odeon (LC 0015) A 43361; Odeon-Record  | Ballgeflüster : Lied |  |  | 17333 |
| dnb 382554795 | Jumbo-Record (LC 0401) A 43360 | Edelweiss : Lied |  |  | 275871 |
| | | | | | |
| dnb 1136589244 | Odeon (LC 0015) 14610; Odeon Record  | "Das Dornröschen" |  |  | 19069 |
| dnb 1136589104 | Jumbola-Record (LC 0402) 14194 | Beim Dufte der Veilchen und Rosen : Lied | Vo 38 |  | 260858 |
| | | | | | |
| dnb 1219002585 | Odeon (LC 0015) 302186; Odeon Record  | Der Lenz |  |  | 19985 |
| dnb 1219002933 | Jumbola-Record (LC 0402) 2292 | Ballgeflüster : Lied |  |  | 259987 |
| | | | | | |
| dnb 382346130 | Odeon (LC 0015) O 11657 | Excentric-fox | Be 9892 |  | 23420 |
| dnb 382346114 | Gloria (LC 0028) GO 10338 | a) Geh'n wir noch in's Café, b) Bis früh um fünfe, kleine Maus : b) Marschlied | Bi 707; W BI 707 |  | 231540 |
| | | | | | |
| dnb 1194863922 | Odeon (LC 0015) 1533; Odeon Record  | Gold und Silber | XBo 4070 |  | 24765 |
| dnb 1194863019 | Jumbola-Record (LC 0402) 1532 | Das Lieben bringt große Freud' | XBo 4069 |  | 266826 |
| | | | | | |
| dnb 1172034478 | Odeon (LC 0015) 1391 | In des Waldes tiefsten Gründen | XBO 3623 |  | 27183 |
| dnb 1172034346 | Jumbola-Record (LC 0402) 1390 | Darf i's Meitschi liebe | XBO 3622 |  | 266035 |
| | | | | | |
| dnb 1117597369 | Odeon (LC 0015) 1133 | König Karl-Marsch | Be 76 |  | 28277 |
| dnb 1117597547 | Imperial (LC 0027) ohne Best.-Nr. | Unter dem Doppeladler : Marsch | XBE 77 |  | 333468 |
| | | | | | |
| dnb 382645928 | Odeon (LC 0015) O-8352 | O Mädchen, o Mädchen : aus dem Singspiel "Friederike" | xxB 8111-3 |  | 32817 |
| dnb 38264591X | Parlophon (LC 0020) B 12065 | Parisienne : One-step | WXXB 8110-3 |  | 155842 |
| | | | | | |
| dnb 1192253507 | Odeon (LC 0015) 14447; Odeon Record  | Runde Tanz' |  |  | 35032 |
| dnb 1192253396 | Jumbola-Record (LC 0402) 14446 | Was schlagt denn da droben am Tannenbaum | VO 51 |  | 336804 |
| | | | | | |
| dnb 382533593 | Odeon (LC 0015) 1399; Odeon-Record  | Schweizer Polka |  |  | 35698 |
| dnb 382533585 | Jumbola-Record (LC 0402) 1398 | Luzerner Walzer |  |  | 303401 |
| | | | | | |
| dnb 1193943302 | Odeon (LC 0015) 14635 | Vogerl fliag in d' Welt hinaus | XBo 3945 |  | 39528 |
| dnb 1193943426 | Jumbola-Record (LC 0402) 2205 | Dreiviertel Boana, einviertel Haut : Duett | 54 |  | 274632 |
| | | | | | |
| dnb 382279638 | Grammophon (LC 0040) 043133; Schallplatte "Grammophon"  | Dich teure Halle : aus "Tannhäuser" | 272 ac |  | 72499 |
| dnb 38227962X | Gramophone (LC 0010) 043064; Monarch Record "Gramophone"  | Senta-Ballade : aus "Der fliegende Holländer" | 514 i |  | 191811 |
| | | | | | |
| dnb 382183606 | Polydor (LC 0041) 90150 (3) | Torna a Sorriento : Canzone Napoletana, Erinnerung an Sorrent | 687; 782 BT I |  | 127775 |
| dnb 382183614 | Fonotipia (LC 0509) 39042 | Di-Te, Von dir | 1920 BK I |  | 270643 |
| | | | | | |

### size (first 20 of 83)

| Record | Label / number | Title | Matrix | Shelfmark | Disc |
|---|---|---|---|---|---:|
| slub HCUQT7VUTQDBGBZJ3JGFGZSWFWL7UPKM |  | Figaros Hochzeit : Nur näher, knien Sie hin vor mir : Arie der Susanne aus dem 2. Akt | 3077 LKS; 3078 LKS | Fon-SNP-B 38653 (Signatur) | 5912 |
| | | | | | |
| slub C555S3WPVEELELOIFU5E4QEXQEJVLYZY | Electrola  | Matthäus-Passion : Rezitativ (Jesu Tod) und Choral: Wenn ich einmal soll scheiden | 2RA 4947 1 | Fon-SNP-A 10838 & Fon-SNP-A 10848 & Fon-SNP-A 13094 - 13097 & Fon-SNP-A 13099 - 13107 & Fon-SNP-A 13109; Fon-SNP-A 13107 & Fon-SNP-A 10847 | 3638 |
| | | | | | |
| slub 4MYAYE3MUTWWPRKNBHP4LQPZEUOIDVXR | Schallplatte "Grammophon" 941356 | Herr Pietsch, der Pantoffelheld | 1632 bb | Fon-SNP-B 29236 & Fon-SNP-B 36835 | 1196 |
| slub C4AARCBOBUFWJHZLN56JY7ZJQKBPJMFW | Schallplatte "Grammophon" 941356 | Herr Pietsch, der Pantoffelheld | 1632 bb | Fon-SNP-B 29236 | 3624 |
| slub RTMDLYZQYKWCSNQUULCBFX3KILNX4LXR | Schallplatte "Grammophon" 941357 | Ein betrübter Witwer, [Humoristisches Soloscene; op. 447] / [Text: Felix Renker. Musik: Otto] Teich | 1633 bb | Fon-SNP-B 29236 & Fon-SNP-B 36835 | 11614 |
| slub ZQALIIFEMWYUTTPTPNKXGKC3HZSTNKXR | Schallplatte "Grammophon" 941357 | Ein betrübter Witwer : [Humoristisches Soloscene; op. 447] / [Text: Felix Renker. Musik: Otto] Teich | 1633 bb | Fon-SNP-B 29236 | 14976 |
| | | | | | |
| slub 4PMES5LG2RU2AOHFIZOJCBAKXGKLWRG7 | Eterna  | Enthält außerdem: Lachen und Weinen / Franz Schubert. [Text:] Friedrich Rückert. Das Mädchen / Franz Schubert. [Text:] Friedrich Schlegel. Heidenröslein / Franz Schubert. [Text:] Goethe Die Forelle | ET 20 6170; ET 20 6171 | Fon-SNP-B 6016 & Fon-SNP-B 3478 | 1240 |
| slub AXRG7KXVKPB5K53SHBI53WUFKCHZOFIF | Eterna  | Enthält außerdem: Lachen und Weinen / Franz Schubert. [Text:] Friedrich Rückert. Das Mädchen / Franz Schubert. [Text:] Friedrich Schlegel. Heidenröslein / Franz Schubert. [Text:] Goethe Die Forelle | ET 20 6170; ET 20 6171 | Fon-SNP-B 6016 & Fon-SNP-B 3478 | 3130 |
| slub KDMTE24W3KKPL3QQH76EWOME6PCUJD2N | Eterna  | Enthält außerdem: Lachen und Weinen / Franz Schubert. [Text:] Friedrich Rückert. Das Mädchen / Franz Schubert. [Text:] Friedrich Schlegel. Heidenröslein / Franz Schubert. [Text:] Goethe Die Forelle | ET 20 6170; ET 20 6171 | Fon-SNP-B 6016 & Fon-SNP-B 3478 | 7294 |
| slub VY2AMKZLJ5TYVWYE3RIUBCVTR2UFN4TE | Eterna  | Enthält außerdem: Lachen und Weinen / Franz Schubert. [Text:] Friedrich Rückert. Das Mädchen / Franz Schubert. [Text:] Friedrich Schlegel. Heidenröslein / Franz Schubert. [Text:] Goethe Die Forelle | ET 20 6170; ET 20 6171 | Fon-SNP-B 6016 & Fon-SNP-B 3478 | 13398 |
| | | | | | |
| slub 5XUV433YI2C6NY54QUS7RBJ4NSLHZN3I | Polydor  | Don Juan : "Horch auf den Klang der Zither" [Ständchen, Arie des Don Giovanni, 2. Akt] / [Musik: Wolfgamg Amadeus] Mozart | 6055 GR | Fon-SNP-B 30660 | 1757 |
| slub 6HVR7MKFWWU5HDMVGGV4MELUEP6E2QLG | Polydor  | Don Juan : "Horch auf den Klang der Zither" [Ständchen, Arie des Don Giovanni, 2. Akt]$h[Musik: Wolfgamg Amadeus] Mozart | 6055 GR | Fon-SNP-B 30660 | 1957 |
| slub HQBS34U6SXODWUUW2QL4CQ5XM6VOUZBE | Polydor  | Don Juan :" Reich' mir die Hand, mein Leben". [Duett Don Giovanni-Zerline, 1. Akt] / [Musik: Wolfgang Amadeus] Mozart | 2933 1/2 GN 8 | Fon-SNP-B 30660 | 6088 |
| slub OHA2HBRVS7OUBZYISBYW34UK56QRFFOB | Polydor  | Don Juan :" Reich' mir die Hand, mein Leben". [Duett Don Giovanni-Zerline, 1. Akt] / [Musik: Wolfgang Amadeus] Mozart | 2933 1/2 GN 8 | Fon-SNP-B 30660 | 9025 |
| | | | | | |
| slub 7S5YIJ5ONDVJZ2QKP5V2EQ7BSM2GH3WI |  | Sprachaufnahme: Die Streiche des Herrn von Prickler, 1. Teil | LA 1195 | Fon-SNP-A 6955 & Fon-SNP-A 6956; Fon-SNP-A 6955 | 2576 |
| | | | | | |
| slub JFCLL5QXPB7VAMMDIG7DY2UESZ64OEKM |  | Sprachaufnahme : (1) Die Streiche des Herrn von Prickler, 2. Teil - (2) Erzählung - (3) Zahlen - Sprecher: Ernst Ulbrich | LA 1196; LA 1197 | Fon-SNP-A 6955 & Fon-SNP-A 6956; Fon-SNP-A 6956 | 6831 |
| | | | | | |
| slub TPK7XQUBGXJMKL5V22XF6XTQ7LEXWFWW |  | Sprachaufnahme : (1) Die Streiche des Herrn von Prickler, 2. Teil - (2) Erzählung - (3) Zahlen - Sprecher: Ernst Ulbrich | LA 1196; LA 1197 | Fon-SNP-A 6955 & Fon-SNP-A 6956; Fon-SNP-A 6956 | 12485 |
| | | | | | |
| slub 7U2QXPRF4SOVGMJIQANTMFDVC42FICND |  | Der Jakobiner : Heimatlied aus dem II. Akt ; In weiter Fremde irrten wir : [Duett Gottfried/Julia] | 03900 LSTN; 03901 LSTN | Fon-SNP-A 26763 (Signatur) | 2611 |
| | | | | | |
| slub NFVA6FZF3V5WOKRWWHQ6QPGJ2E6OWQU5 | Columbia AX 3002 | Das Rheingold : Einzug der Götter in Walhall, I. [Teil] / [Text und Musik:] Richard Wagner | 7981 | Fon-SNP-A 12537 & Fon-SNP-A 15534 | 8611 |
| slub QG3NFNF6JUNLH27TQN6TCC35KDSW4PYH | Columbia AX 3003 | Das Rheingold : Einzug der Götter in Walhall, mit dem Gesang der Rheintöchter; II. [Teil] / [Text und Musik:] Richard Wagner | 7973 | Fon-SNP-A 12537 & Fon-SNP-A 15534 | 9959 |
| slub UF5OZ4G3ZWOCRYKP2FDBNXZJFODIEV4R | Columbia  | Das Rheingold / Einzug der Gäste in Walhall I | AX 3002; AX 3003 | Fon-SNP-A 4125 - Fon-SNP-A 4132; Fon-SNP-A 15534 & Fon-SNP-A 12537 | 12757 |
| slub VVIYBP5TMK3GMQIKAHUNVYIBOFEOCDCO | Columbia  | Das Rheingold / Einzug der Gäste in Walhall I | AX 3002; AX 3003 | Fon-SNP-A 4125 - Fon-SNP-A 4132; Fon-SNP-A 15534 & Fon-SNP-A 12537 | 13364 |
| | | | | | |
| slub ACCCQ6I3WDTYWLQZSQXXNQT3N4GWO3JC | Disque Pathé 4152 | Rigoletto : La donna è mobile / (Verdi) | 27481 R | Fon-SNP-A 7484 | 2813 |
| | | | | | |
| slub INB2M2HOFN5ZPKSQOSEULEZ56TR4ZBKS | Disque Pathé 4152 | Rigoletto : La donna è mobile / (Verdi) | 27481 R | Fon-SNP-A 7484 | 6508 |
| | | | | | |
| slub LB3LAF6JMTLROMQYCLZDY7XO7X7HFJXX | Disque Pathé 4152 | Rigoletto : La donna è mobile / (Verdi) | 27481 R | Fon-SNP-A 7484 | 7677 |
| | | | | | |
| slub VQOF2RJDTS2WDBENRDRETORWJIO2ACZO | Disque Pathé 4139 | Otello : Ora per sempre / (Verdi) | 27000 G | Fon-SNP-A 7484 | 13290 |
| | | | | | |
| slub Z447WRGV742FP7I7ZVCNTXYYXUNUZVXE | Disque Pathé 4152 | Rigoletto : La donna è mobile / (Verdi) | 27481 R | Fon-SNP-A 7484 | 14711 |
| | | | | | |
| slub VILJGR6FKRIVHSSKSTWIGWVCBNUUPZQB |  | Der Jakobiner : Heimatlied aus dem 2. Akt ; In weiter Fremde irrten wir : [Duett Gottfried/Julia] | 03900 LSTN; 03901 LSTN | Fon-SNP-A 26762 (Signatur) | 13194 |
| | | | | | |
| slub QLYELRLDDGC4UT4QS6PGEVKXZC5XUOSB |  | Don Giovanni : Reich mir die Hand mein Leben : Duettino Zerline - Don Giovanni [aus dem 1. Akt] | 3865 WN; 3886 STN | Fon-SNP-B 38654 & Fon-SNP-B 38655 (Signatur) | 11035 |
| | | | | | |
| slub FS3PHT7J7WN53E6T2NARG36SCUJXYOQP |  | Der Waffenschmied : Er schläft! Wir alle sind in Angst und Nöten [... Er ist so gut] ; Rezitativ und Arie der Marie [aus dem 1. Akt] | 03867 LSTS; 03921 LSTS | Fon-SNP-A 26764 (Signatur) | 5270 |
| | | | | | |
| slub O5DUJ5GFMYM6O4GMLHJQVFET5XL7HMEL |  | Erläuterung der Anlage und Schluß / Hans Hofmann : Fortsetzung |  | Fon-SNP-A 17591 & Fon-SNP-A 17592; Fon-SNP-A 17592 | 8893 |
| | | | | | |
| slub SGBHDV4D3AJM72RE7MBSPHWR4OWBXXHI |  | Vortrag des Direktors Prof. Dr. Bollert |  | Fon-SNP-A 17591 & Fon-SNP-A 17592; Fon-SNP-A 17591 | 11875 |
| | | | | | |

## Sample of merged discs (20 of 163,357)

| Record | Label / number | Title | Matrix | Shelfmark | Disc |
|---|---|---|---|---|---:|
| slub 3F4NVN7B6MKDYNIMKUHDMAJMJW6LLOLQ | Grammophon  | Enthält außerdem: In dulci jubilo, Weihnachtslied aus dem 14. Jahrhundert / bearb. Carl Thiel Joseph, lieber Joseph mein. Weihnachtslied aus dem 14. Jahrhundert | 2382 1/2 BH I; 2383 BH I | Fon-SNP-B 34804 & Fon-SNP-B 34805 | 622 |
| slub CKQTKDW2X3BRJYYTVYNCSB5BJ4QY3XQ3 | Grammophon  | Enthält außerdem: In dulci jubilo, Weihnachtslied aus dem 14. Jahrhundert / bearb. Carl Thiel Joseph, lieber Joseph mein. Weihnachtslied aus dem 14. Jahrhundert | 2382 1/2 BH I; 2383 BH I | Fon-SNP-B 34804 & Fon-SNP-B 34805 | 3829 |
| | | | | | |
| dnb 382546431 | Odeon (LC 0015) A 123015; Odeon Record  | Arie Germonta : z opery "Traviata" | Z 0380 |  | 16744 |
| dnb 38254644X | Odeon (LC 0015) A 123017; Odeon Record  | Já s žezlem jsem hrával : z opery "Tesař a Car" | Z 0382 |  | 27631 |
| | | | | | |
| dnb 1142820947 | Odeon (LC 0015) D 958 | Moderne danserytmer nr. 10 : 1. Lyse minder, 2. Maaneskin klae'r dig, 3. Du er den dejligste drøm. Slowfox | Kpo 4425 |  | 31792 |
| dnb 1142820793 | Odeon (LC 0015) D 958 | Moderne danserytmer nr. 9 : 1. Lykkens melodi, 2. Dengang du gik fre mig, min ven, 3. Tusind violer klinger. Vals | Kpo 4424 |  | 31795 |
| | | | | | |
| dnb 382591054 | His Master's Voice (LC 0002) DB 1183 | Farewell, my son! : "Boris Godounov", act 4 | CR 2141-IA |  | 49378 |
| dnb 382591046 | His Master's Voice (LC 0002) DB 1183 | It is a pity Prince Shuisky is absent. Though he is a rebel : "Boris Godounov", act 4 | CR 2139-IA |  | 52455 |
| | | | | | |
| dnb 382721179 | His Master's Voice (LC 0002) D 1190 | Symphony no. 6 in B minor (Pathétique), op. 74 : 1st movement - Adagio (first record) | CR 665 IIA |  | 63111 |
| dnb 382721187 | His Master's Voice (LC 0002) D 1190 | Symphony no. 6 in B minor (Pathétique), op. 74 : 1st movement - Adagio (second record) | CR 666 III |  | 63112 |
| | | | | | |
| dnb 1027069800 | Grammophon (LC 0040) 040853; Schallplatte "Grammophon"  | Deutsche Tänze | 1044 LC |  | 72424 |
| dnb 1027069770 | Grammophon (LC 0040) 040852; Schallplatte "Grammophon"  | Ouvertüre zu "Figaros Hochzeit" | 1009 m |  | 83249 |
| | | | | | |
| dnb 381525236 | Polydor (LC 0041) 48605 (H) | An der schönen blauen Donau : Walzer | 2817DS |  | 115011 |
| dnb 381525228 | Polydor (LC 0041) 48605 (H) | Dorfschwalben aus Österreich : Walzer | 2318DS |  | 118665 |
| | | | | | |
| dnb 381531198 | Polydor (LC 0041) 48987 (H) | Lange Leitung : Foxtrot | 4688SN |  | 122872 |
| dnb 38153118X | Polydor (LC 0041) 48987 (H) | Weiße Mäuse : Foxtrot | 4687SN |  | 128885 |
| | | | | | |
| dnb 380108526 | Electrola (LC 0001) EG 7047 | Ich bin der arme Jonathan : Walzerlied aus "Der arme Jonathan" | ORA 4415 |  | 136497 |
| dnb 380108518 | Electrola (LC 0001) EG 7047 | In der blauen Dämmerstunde : Walzerlied aus "Der arme Jonathan" | ORA 4414 |  | 137103 |
| | | | | | |
| dnb 382466403 | Electrola (LC 0001) EG 3848 | Rose room (Rosenzimmer) : Foxtrot | OEA 4047 |  | 142894 |
| dnb 38246639X | Electrola (LC 0001) EG 3848 | Tiger rag : Foxtrot | OEA 4040 |  | 146090 |
| | | | | | |
| dnb 380918773 | Beka (LC 0026) 11469; Beka-Grand-Record  | Niki-Marsch : aus "Ein Walzertraum" |  |  | 209050 |
| dnb 380918781 | Beka (LC 0026) 11489; Beka-Grand-Record  | Piccolo-Rheinländer |  |  | 209330 |
| | | | | | |
| dnb 382015002 | Zonophone (LC 0515) 16156; Zonophone Record  | Jägerauszug-Marsch | 1606 1/2 ab |  | 214313 |
| dnb 382014995 | Zonophone (LC 0515) 16156; Zonophone Record  | Wachtparade am Weihnachtstage | 1620ab |  | 217978 |
| | | | | | |
| dnb 382170083 | Victor (LC 0038) 18194 | Carnival of Venice : Variations |  |  | 239283 |
| dnb 382170091 | Victor (LC 0038) 18194 | Whispering winds : Reverie |  |  | 241869 |
| | | | | | |
| dnb 1056970138 | Favorite (LC 0212) 1-25404; Favorite Record  | Ein Briewele der Mamen | 2469-t |  | 246025 |
| dnb 1056970162 | Favorite (LC 0212) 1-25405; Favorite Record  | Kadeschel der Mames | 2470-t |  | 246587 |
| | | | | | |
| dnb 381892611 | Kalliope (LC 0407) K 217 | Da Marie ihr Liebling | 1053 |  | 248391 |
| dnb 38189262X | Kalliope (LC 0407) K 217 | Oberländler | 1056 |  | 250031 |
| | | | | | |
| dnb 1023362236 | Capitol (LC 0036) CL 13495 | Around the world | CAP 6977; CAP 6977-D1-3 |  | 258128 |
| dnb 1023362333 | Capitol (LC 0036) CL 13495 | The sidewalk shufflers | CAP 6978; CAP 6978-N1 |  | 329882 |
| | | | | | |
| dnb 381814416 | Heimmusikgemeinschaft (LC 0249) 71 | Cabaletta di Manrico : (Di quella pira) "Trovatore" | 8194 |  | 263061 |
| dnb 381814424 | Heimmusikgemeinschaft (LC 0249) 71 | La donna è mobile : (Conzone del Duca) "Rigoletto" | 8201 |  | 298573 |
| | | | | | |
| dnb 382585836 | Hem och Härd (LC 1086) 108 | Där finns ingen gr°at | Ö 33 |  | 265755 |
| dnb 382585828 | Hem och Härd (LC 1086) 108 | Du fallna stjäna | Ö 32 |  | 275077 |
| | | | | | |
| dnb 382487710 | Unsere Platte (LC 0593) A 13; Unsere lila Platte  | Kanapee-Marsch | 3332 |  | 296012 |
| dnb 382487729 | Unsere Platte (LC 0593) A 13; Unsere lila Platte  | Komm' mein kleiner Schackelfranz, tra-ra-ra... (Der Wackeltanz) | 3354 |  | 297503 |
| | | | | | |
| dnb 382473280 | Tempo (LC 0053) 3647 | Schenkt man sich Rosen in Tirol : aus der Operette: "Der Vogelhändler" | 882 |  | 320816 |
| dnb 382473299 | Tempo (LC 0053) 3647 | Wie mei' Ahndl zwanzig Jahr : aus der Operette: "Der Vogelhändler" | 883 |  | 339624 |
| | | | | | |

