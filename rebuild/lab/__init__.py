"""Rule lab (#366): measure a linking rule on files, without a build and without load on the database.

lab-export writes the slim data of the live build to checked Parquet files; lab-persons runs the
build's own person rules on them and reports what a change gains, changes and loses; lab-discs does
the same with the disc merge.
Specs: docs/superpowers/specs/2026-12-27-rule-lab-export-persons-366.md, 2026-12-31-rule-lab-discs-366.md.

DuckDB is a development dependency (requirements-dev.txt); it is imported inside functions only.
"""
