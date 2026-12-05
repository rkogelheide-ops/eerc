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
| Side links | 165,012 |
| DNB links to a record not in the data | 298 |
| Records that move to another disc | 163,356 |
| Merged discs, DNB | 157,152 |
| Merged discs, SLUB | 6,204 |
| Not merged: group larger than two | 79 |
| Not merged: different labels | 16 |

SLUB gives 6,204 merged discs, while the spec counted 9,103 shelfmarks held by exactly two
records. The numbers measure different things: a record with several shelfmarks ("A & B") shares
more than one shelfmark with its partner, and `load_links` collects the pairs in a set, so such a
pair counts once.

This dry run predates two review fixes: the label check is now DNB-only (SLUB pairs with different
labels, such as shelfmark 8551, merge), and a hand `confirmed` decision overrides it.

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
- **Different labels (16).** Most are one physical disc catalogued under two label names:
  Gramophone label designs in SLUB ("Schallplatte Grammophon" / "Monarch Record Gramophone" on
  shelfmark 8551), Odeon and its Hungarian Jumbola/Jumbo pressings in DNB. They stay apart in v1
  as the spec says; the owner may confirm them by hand or decide a rule.
- **Groups larger than two (79).** Mostly SLUB: two records of the same side plus the other side
  on one shelfmark (e.g. "Herr Pietsch", 941356 twice), album shelfmarks without order numbers,
  or the same disc catalogued four times (Eterna, shelfmarks 6016 & 3478). These are duplicates
  of one side, which is pass v2.

## Dry-run report

### Report as printed by the job

| Count | Value |
|---|---:|
| records | 341,884 |
| records_moved | 163,356 |
| records_returned | 0 |
| missing_target | 298 |
| redirects_set | 163,356 |
| redirects_deleted | 0 |

## Merged discs per source

| Source | Discs |
|---|---:|
| dnb | 157,152 |
| slub | 6,204 |

## Not merged, by reason

| Reason | Groups |
|---|---:|
| cross_label | 16 |
| size | 79 |

### cross_label (first 16 of 16)

| Record | Label / number | Title | Matrix | Shelfmark | Disc |
|---|---|---|---|---|---:|
| slub 3IR7HZWYI5R6W7WYW53IU2ZZBCSZ6N6P | Schallplatte "Grammophon" 043133 | Dich teure Halle : aus "Tannhäuser" / v. Wagner | 272 ac | Fon-SNP-A 8551 | 690 |
| slub YTHZYPGOJJIXFVLMTKV4P4VYTBP3THYK | Monarch Record "Gramophone" 043134 | Es geht auf Mitternacht : aus "Pique-Dame" / von Tschaikowski | 274 ac | Fon-SNP-A 8551 | 14602 |
| | | | | | |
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

### size (first 20 of 79)

| Record | Label / number | Title | Matrix | Shelfmark | Disc |
|---|---|---|---|---|---:|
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
| slub QLYELRLDDGC4UT4QS6PGEVKXZC5XUOSB |  | Don Giovanni : Reich mir die Hand mein Leben : Duettino Zerline - Don Giovanni [aus dem 1. Akt] | 3865 WN; 3886 STN | Fon-SNP-B 38654 & Fon-SNP-B 38655 (Signatur) | 11035 |
| | | | | | |
| slub O5DUJ5GFMYM6O4GMLHJQVFET5XL7HMEL |  | Erläuterung der Anlage und Schluß / Hans Hofmann : Fortsetzung |  | Fon-SNP-A 17591 & Fon-SNP-A 17592; Fon-SNP-A 17592 | 8893 |
| | | | | | |
| slub SGBHDV4D3AJM72RE7MBSPHWR4OWBXXHI |  | Vortrag des Direktors Prof. Dr. Bollert |  | Fon-SNP-A 17591 & Fon-SNP-A 17592; Fon-SNP-A 17591 | 11875 |
| | | | | | |
| slub SMF6ORLJO2G5IRWP222ZBM5WK7IYNFHG |  | Vortrag des Direktors Prof. Dr. Bollert |  | Fon-SNP-A 17591 & Fon-SNP-A 17592; Fon-SNP-A 17591 | 11963 |
| | | | | | |
| dnb 1022554387 | Odeon (LC 0015) 11089; Disco Odeon  | Aire montanes | 5207 |  | 15940 |
| dnb 1022554344 | Odeon (LC 0015) 11089; Disco Odeon  | Aire montanes | S207 |  | 15941 |
| dnb 1022870742 | Odeon (LC 0015) 11090; Disco Odeon  | Guajiras naturales : numero 2 | S209 |  | 25075 |
| | | | | | |
| dnb 382175093 | Odeon (LC 0015) O 29018 | Du bist lieb, du bist gut : Langsamer Walzer | Be 15461 |  | 21907 |
| dnb 382175077 | Odeon (LC 0015) O 29018 | Lolita : Zwei weiße Möwen, Langsamer Walzer | Be 15464 |  | 30204 |
| dnb 382175085 | Odeon (LC 0015) O 29018 | Lolita (Zwei weiße Möwen) : Langsamer Walzer | Be 15461 |  | 30205 |
| | | | | | |
| dnb 382613104 | Odeon (LC 0015) 123509 | Faust : Trio du duel | XXP 6526-X |  | 23694 |
| dnb 382613708 | Odeon (LC 0015) 123509 | Faust : Trio du duel/ Gounod | XXP 6525-2; XXP 6526-X |  | 23695 |
| dnb 382613090 | Odeon (LC 0015) 123509 | Faust : Trio final: Anges purs, anges radieux | XXP 6525-X |  | 23696 |
| | | | | | |

## Sample of merged discs (20 of 163,356)

| Record | Label / number | Title | Matrix | Shelfmark | Disc |
|---|---|---|---|---|---:|
| slub 3F4NVN7B6MKDYNIMKUHDMAJMJW6LLOLQ | Grammophon  | Enthält außerdem: In dulci jubilo, Weihnachtslied aus dem 14. Jahrhundert / bearb. Carl Thiel Joseph, lieber Joseph mein. Weihnachtslied aus dem 14. Jahrhundert | 2382 1/2 BH I; 2383 BH I | Fon-SNP-B 34804 & Fon-SNP-B 34805 | 622 |
| slub CKQTKDW2X3BRJYYTVYNCSB5BJ4QY3XQ3 | Grammophon  | Enthält außerdem: In dulci jubilo, Weihnachtslied aus dem 14. Jahrhundert / bearb. Carl Thiel Joseph, lieber Joseph mein. Weihnachtslied aus dem 14. Jahrhundert | 2382 1/2 BH I; 2383 BH I | Fon-SNP-B 34804 & Fon-SNP-B 34805 | 3829 |
| | | | | | |
| dnb 1043804633 | Odeon (LC 0015) A 123015 | Arie Germonta : z opery "Traviata" | Zo 380; ZO 380 G |  | 16745 |
| dnb 1043804544 | Odeon (LC 0015) A 123014 | Vstupni piseň toreadora : z opery "Carmen" | Zo 379; ZO 379 G |  | 39684 |
| | | | | | |
| dnb 1140141759 | Odeon (LC 0015) D 914 | Moderne danserytmer nr. 3: Farvel, farvel min ven - Viola til mor - Ich weiss, es wird einmal ein Wunder gesche'n : vals | Kpo 4347 |  | 31793 |
| dnb 1140141813 | Odeon (LC 0015) D 914 | Moderne danserytmer nr. 4: Hej paa dig - Swing swing - Ev'rybody loves my music : quick-step | Kpo 4349 |  | 31794 |
| | | | | | |
| dnb 380229684 | His Master's Voice (LC 0002) C 2213 | "Farewell!" said he, "Minnehaha" : The death of Minnehaha. "Hiawatha" | CR2907-II |  | 49379 |
| dnb 380229676 | His Master's Voice (LC 0002) C 2213 | Then they burried Minnehaha : The death of Minnehaha. "Hiawatha" | 2BR19-I |  | 64780 |
| | | | | | |
| dnb 380253747 | His Master's Voice (LC 0002) D 7597 | Symphony no. 6 in B minor, op 74 (the "Pathetique" symphony) : 1st movement - Adagio - Allegro non troppo (1st record) | A 56824 |  | 63113 |
| dnb 380253755 | His Master's Voice (LC 0002) D 7597 | Symphony no. 6 in B minor, op 74 (the "Pathetique" symphony) : 4th mov. - (Finale) - Andante (2nd record) | A 56831 |  | 63122 |
| | | | | | |
| dnb 381459683 | Grammophon (LC 0040) 69512; Schallplatte "Grammophon"  | Deutsche Tänze | 1044LC |  | 72425 |
| dnb 381459675 | Grammophon (LC 0040) 69512; Schallplatte "Grammophon"  | Ouvertüre zu "Figaros Hochzeit" | 1009m |  | 83251 |
| | | | | | |
| dnb 381576329 | Polydor (LC 0041) X 48605 | An der schönen blauen Donau : Walzer | 2817; 2819 DS |  | 115012 |
| dnb 381576337 | Polydor (LC 0041) X 48605 | Dorfschwalben aus Österreich : Walzer | 2818; 2818 DS |  | 118664 |
| | | | | | |
| dnb 381538729 | Polydor (LC 0041) 49481 (H) | Lang, lang ist's her : ein Melodienreigen aus alter Zeit. Inhalt: Es war einmal - Faszination - Weißt du, Mutterl, was i träumt hab - Glücklich ist, wer vergißt - Dui-dui-dui-dui | 6232-2SN |  | 122874 |
| dnb 381538710 | Polydor (LC 0041) 49481 (H) | Lang, lang ist's her : ein Melodienreigen aus alter Zeit. Inhalt: Lang, lang ist's her - Großmütterchen - Vogel, fliegst in die Welt hinaus - Toselli-Serenade - Seemannslos - Alle Tage ist kein Sonntag | 6231-2SN |  | 122875 |
| | | | | | |
| dnb 1193527813 | Electrola (LC 0001) EG 2734 | Ich bin der Hans im Glück : Foxtrot a. d. Tonfilm "Heut' kommt's drauf an" | E-OD 1408-1 |  | 136499 |
| dnb 1193527716 | Electrola (LC 0001) EG 2734 | In 24 Stunden kann so viel gescheh'n : Tango a. d. Tonfilm "Heut' kommt's drauf an" | E-OD 1407-2 |  | 137074 |
| | | | | | |
| dnb 380105128 | Electrola (LC 0001) EG 6707 | Rosemarie (Abendlied) | ORA.3621 |  | 142896 |
| dnb 380105136 | Electrola (LC 0001) EG 6707 | Über die Heide (Winter) | ORA.3622 |  | 146505 |
| | | | | | |
| dnb 119708942X | Beka (LC 0026) B 4348 | Ninon (So blue) : Lied und Valse Boston | 59988 |  | 209056 |
| dnb 1197089543 | Beka (LC 0026) B 4348 | Was sagt mein Mädel dazu? : Blues a. d. Marischka-Revue "Alles aus Liebe" | 59991 |  | 210532 |
| | | | | | |
| dnb 382021320 | Zonophone (LC 0515) 520675; Zonophone Record  | Jägerauszug-Marsch | 1606 1/2ab |  | 214314 |
| dnb 382021339 | Zonophone (LC 0515) X 5-20674; Zonophone Record  | Wachtparade am Weihnachtstage | 1620ab |  | 217979 |
| | | | | | |
| dnb 38232417X | Victor (LC 0038) 18962 | Carolina in the morning : Fox Trot |  |  | 239285 |
| dnb 382324188 | Victor (LC 0038) 18962 | Cow bells : Fox Trot |  |  | 239463 |
| | | | | | |
| dnb 381798496 | Favorite (LC 0212) 1-10361; Favorite Record  | Ein feste Burg ist unser Gott |  |  | 246027 |
| dnb 38179850X | Favorite (LC 0212) 1-10364; Favorite Record  | O, du fröhliche |  |  | 247157 |
| | | | | | |
| dnb 1044886137 | Kalliope (LC 0407) K 3419 | Da Mirl ihr Ghoamnis Steirisches Lied | C 270 |  | 248392 |
| dnb 1044886250 | Kalliope (LC 0407) K 3419 | Die singende Zither : Marsch | 6116 |  | 248715 |
| | | | | | |
| dnb 381793273 | Embassy (LC 0189) WB 240 | Around the world : from the film "Around the world in 80 days" | X 9006 |  | 258129 |
| dnb 381793281 | Embassy (LC 0189) WB 240 | We will make love | X 9007 |  | 336959 |
| | | | | | |
| dnb 381746631 | Derby (LC 0093) O-659 | Cabaret : humoristischer Vortrag |  |  | 263062 |
| dnb 381746623 | Derby (LC 0093) O-659 | Haus-Musik : humoristischer Vortrag |  |  | 286313 |
| | | | | | |
| dnb 382585615 | Resia (LC 1080) Res 4041 | Där jag lekte som barn : foxtrot | Resia 180; Sil 180-1 |  | 265756 |
| dnb 382585607 | Resia (LC 1080) Res 4041 | Under ekars djupa grönska (In the chapel in the moonlight) : slowfox | Resia 173; Sil 173-1 |  | 333085 |
| | | | | | |
| dnb 382156765 | Syrena (LC 0493) 21985; Syrena-Elerctro  | "Kanarek" : polka |  |  | 296013 |
| dnb 382156773 | Syrena (LC 0493) 21986; Syrena-Elerctro  | "Koziolek" : polka |  |  | 297778 |
| | | | | | |
| dnb 381636291 | Schallplatten-Volksverband (LC 0046) T 541 | Schenkt man sich Rosen in Tirol : Duett aus der Operette "Der Vogelhändler" |  |  | 320820 |
| dnb 381636305 | Schallplatten-Volksverband (LC 0046) T 542 | Wer uns getauft : Duett aus der Operette "Der Zigeunerbaron" |  |  | 338777 |
| | | | | | |

