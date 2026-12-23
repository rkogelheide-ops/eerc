"""Catalogue-wide quality sample (#261): a stratified random sample of public recordings,
checked by hand on a local review page, gives error rates per measure beside the launch gate
(#100). Design: docs/superpowers/specs/2026-12-23-quality-sample-review-design.md.

Commands (use CATALOGUE_DATABASE_URL; every command only reads the database):

    python -m catalogue.quality_sample draw SAMPLE_JSON [--size 120] [--batches 3] [--seed eerc-261]
    python -m catalogue.quality_sample review SAMPLE_JSON VERDICTS_JSON [--port 5002]
    python -m catalogue.quality_sample score SAMPLE_JSON VERDICTS_JSON

draw    Proportional stratified sample (time x label family x source), fixed seed, in batches.
review  Local review app on 127.0.0.1: per recording the raw source records, the real EERC page
        and click verdicts per entry, title and name, saved to VERDICTS_JSON at once.
score   Wrong and missed rates per measure with 95 % Wilson intervals.
"""
