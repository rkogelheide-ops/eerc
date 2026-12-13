"""Launch quality gate: check questions A-G of issue #100 against their targets, read-only.

The owner confirmed the check questions and set one target per group on 2026-12-13 (#174,
comment in #100). One run scores every question: measured value, target, pass/fail.

- rows:   dissertation table rows (A, D1/D2, D3, F1-F6, G) looked up in EERC by matrix and
          catalogue number, with the work and performer they land on.
- misses: raw-text candidates for rows the keys do not find, for a one-time hand check
          ("held" list), so "missed although held" can be counted.
- checks: queries for B (reception curves), C (ensembles, canon), D3, E (composer as
          performer) and F7, and the scoring of all groups.

The dissertation tables and the hand-checked list stay outside Git (paths on the command
line). Usage: python -m catalogue.gate TABLES_DIR OUT_DIR [--held FILE]
"""
