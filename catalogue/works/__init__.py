"""The work level: works, their titles and relations, and which work(s) a side carries.

docs/superpowers/specs/2026-12-02-work-level-design.md; v1 plan
docs/superpowers/plans/2026-12-05-work-level-v1.md.

Pipeline jobs, in this order (see docs/operations.md):

    fetch-gnd-works   the only step that talks to lobid: GND musical works -> snapshot in Blob
    load-works        snapshot -> work, work_title, work_relation, work_person
    build-works       stored mentions -> mention_work, local works, mention_no_work

Pure modules: text (normalisation), titles (side title -> segments), gnd (lobid record ->
AnchorWork), matching (segments -> works), clustering (local works).
"""
