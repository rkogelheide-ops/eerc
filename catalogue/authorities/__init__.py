"""The authority store: answers of lobid and Wikidata per ID, shared by all environments.

Only the fetch step (catalogue.authorities.fetch) talks to the services, through
catalogue.authorities.clients; the normalisation steps read the store
(design: docs/superpowers/specs/2026-12-03-authority-store-design.md).
"""
