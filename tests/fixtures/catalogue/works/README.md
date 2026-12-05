# Work-level fixtures

`gnd_works.jsonl`: eleven real lobid-gnd records (CC0), fetched 2026-12-05 with
`https://lobid.org/gnd/<id>.json` (the `@context` key removed), one JSON object per line:

| GND | Name | Why |
|---|---|---|
| 300234775 | Il trittico | root of the babbino tree |
| 300122233 | Il trittico. Gianni Schicchi | no `broaderTermPartitive`: parent only by name |
| 300122241 | Il trittico. Gianni Schicchi. O mio babbino caro | aria, translated variants |
| 300091370 | Pagliacci | "Der Bajazzo" variant |
| 1290802076, 7657679-6 | Pagliacci. Vesti la giubba | two GND records for one aria |
| 300142420, 300300131 | Winterreise, Winterreise. Die Post | Lied cycle and song |
| 300122470, 300122535 | Tosca, Tosca. Vissi d'arte | both-sides title case |
| 4128140-8 | Faust | a non-musical work (skipped) |

The ids were found with lobid searches such as
`https://lobid.org/gnd/search?q=preferredName:"Il trittico" AND type:MusicalWork&format=json:preferredName`.
