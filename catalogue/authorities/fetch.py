"""The fetch step: the only code that asks lobid and Wikidata, and only for what the store lacks.

Steps, in this order (each can be run on its own with `steps`):
  gnd, bnf, isni, discogs, sbn  Wikidata items carrying the persons' IDs (store: wikidata-by-<type>)
  names                    GND preferred names from lobid, for the persons' GND IDs and those in
                           the Wikidata answers, except names our DNB records already hold
  labels                   Wikidata labels for items whose GND IDs have no name
  profiles                 GND profiles from lobid (gnd-profiles: preferred name, type, gender, life
                           dates and places, occupations, variant names; see clients.gnd_profile),
                           for every GND ID the names step asks, DNB names or not
  genders                  Wikidata P21 of the persons' items and those in the answers, humans only
                           (wikidata-genders: QID -> "male", "female" or other QIDs; [] for none)

An ID is asked when it is missing from the store or its entry is older than max_age_days
(at most refresh_cap old entries per step). A GND ID that lobid kept answering with errors
is marked in gnd-failures and asked again only after failure_retry_days. The store is saved after every batch and
checkpoint() (the upload) runs every checkpoint_every seconds and at the end, so a run that
is killed loses little and a new run continues where it stopped. The database is only read,
before the first request, and never written.
"""

import logging
import time
from datetime import date, timedelta
from typing import Callable, Sequence

from catalogue.authorities import clients
from catalogue.authorities.store import AuthorityStore
from catalogue.persons import normalise_isni
from catalogue.progress import Progress

log = logging.getLogger(__name__)
ID_STEPS = ("gnd", "bnf", "isni", "discogs", "sbn")
STEPS = ID_STEPS + ("names", "labels", "profiles", "genders")
ITEM_KINDS = tuple(f"wikidata-by-{t}" for t in ID_STEPS)


class _Run:
    def __init__(self, store, today, max_age_days, refresh_cap, limit, checkpoint, checkpoint_every, clock):
        self.store, self.today = store, today
        self.max_age_days, self.refresh_cap, self.limit = max_age_days, refresh_cap, limit
        self.checkpoint, self.every, self.clock = checkpoint, checkpoint_every, clock
        self.last = clock()

    def due(self, kind: str, ids) -> list[str]:
        due = self.store.due(kind, ids, self.today, self.max_age_days, self.refresh_cap)
        return due[:self.limit] if self.limit is not None else due

    def batch_done(self) -> None:
        self.store.save()
        if self.checkpoint is not None and self.clock() - self.last >= self.every:
            self.checkpoint()
            self.last = self.clock()


def _stored_items(store: AuthorityStore):
    for kind in ITEM_KINDS:
        for entry in store.entries(kind).values():
            yield from entry["v"]


def fetch_authorities(conn, store: AuthorityStore, *, today: date, steps: Sequence[str] = STEPS,
                      max_age_days: int = 180, refresh_cap: int = 20000, limit: int | None = None,
                      sparql=None, search=None, record=None, pause: float | None = None,
                      checkpoint: Callable[[], None] | None = None, checkpoint_every: float = 600.0,
                      clock=time.monotonic, failure_retry_days: int = 7) -> dict[str, dict[str, int]]:
    """Fetch what the store lacks; returns per step the IDs asked, stored and failed."""
    unknown = set(steps) - set(STEPS)
    if unknown:
        raise ValueError(f"unknown steps {sorted(unknown)}; steps are {STEPS}")
    sparql = sparql or clients.sparql
    search = search or clients.lobid_search
    record = record or clients.lobid_record
    lobid_pause = clients.PAUSE if pause is None else pause
    sparql_pause = clients.SPARQL_PAUSE if pause is None else pause

    # Read everything needed from the database first, then end the transaction:
    # no transaction stays open while the services are asked.
    from catalogue.person_names import dnb_gnd_names
    from catalogue.wikidata import person_ids
    ids = person_ids(conn)
    ids["isni"] = [normalise_isni(i) for i in ids["isni"]]
    pairs = [(r["gnd"], r["wikidata"]) for r in conn.execute("select gnd, wikidata from person"
                                                             " where gnd is not null or wikidata is not null")]
    dnb_names = dnb_gnd_names(conn) if {"names", "labels"} & set(steps) else {}
    conn.commit()

    run = _Run(store, today, max_age_days, refresh_cap, limit, checkpoint, checkpoint_every, clock)
    stats = {}
    for step in STEPS:
        if step not in steps:
            continue
        if step in ID_STEPS:
            stats[step] = _fetch_items(run, step, ids[step], sparql, sparql_pause)
        elif step == "names":
            stats[step] = _fetch_lobid(run, "gnd-names", _gnd_ids(run, pairs) - dnb_names.keys(),
                                       clients.parse_lobid_search, clients.gnd_preferred_name,
                                       search, record, lobid_pause, failure_retry_days)
        elif step == "profiles":
            stats[step] = _fetch_lobid(run, "gnd-profiles", _gnd_ids(run, pairs),
                                       clients.parse_lobid_profiles, clients.gnd_profile,
                                       search, record, lobid_pause, failure_retry_days)
        elif step == "genders":
            stats[step] = _fetch_genders(run, pairs, sparql, sparql_pause)
        else:
            stats[step] = _fetch_labels(run, pairs, dnb_names, sparql, sparql_pause)
        log.info("%s: %s", step, stats[step])
    store.save()
    if checkpoint is not None:
        checkpoint()
    return stats


def _fetch_items(run: _Run, id_type: str, ids: list[str], sparql, pause: float) -> dict[str, int]:
    kind = f"wikidata-by-{id_type}"
    due = run.due(kind, ids)
    progress = Progress(f"{kind}: IDs asked", len(due))
    for start in range(0, len(due), clients.SPARQL_BATCH):
        batch = due[start:start + clients.SPARQL_BATCH]
        items = clients.parse_items(sparql(clients.build_query(id_type, batch)))
        for ident in batch:
            run.store.put(kind, ident, [item for item in items if ident in item[id_type]], run.today)
        run.batch_done()
        progress.advance(len(batch))
        if pause and start + clients.SPARQL_BATCH < len(due):
            time.sleep(pause)
    return {"asked": len(due), "stored": len(due), "failed": 0}


def _gnd_ids(run: _Run, pairs) -> set[str]:
    """The persons' GND IDs and those in the stored Wikidata answers."""
    gnds = {gnd for gnd, _ in pairs if gnd}
    for item in _stored_items(run.store):
        gnds.update(item.get("gnd", ()))
    return gnds


def _fetch_lobid(run: _Run, kind: str, gnds: set[str], parse_search, from_record, search, record,
                 pause: float, failure_retry_days: int) -> dict[str, int]:
    """Ask lobid for the due GND IDs of kind: in searches of LOBID_BATCH, then one by one for the rest.

    parse_search turns a search answer into {gnd: value}; from_record turns one record into the value.
    """
    # IDs that failed less than failure_retry_days ago wait: lobid fails on some records every time.
    retry_from = (run.today - timedelta(days=failure_retry_days)).isoformat()
    waiting = {g for g, e in run.store.entries("gnd-failures").items() if e["at"] > retry_from}
    due = run.due(kind, sorted(gnds - waiting))
    progress = Progress(f"{kind}: GND IDs asked", len(due))
    stored = failed = 0
    single = []
    for start in range(0, len(due), clients.LOBID_BATCH):
        batch = due[start:start + clients.LOBID_BATCH]
        try:
            found = parse_search(search(batch))
        except clients.NETWORK_ERRORS as e:
            log.warning("lobid search of %d IDs failed (%s): asking one by one", len(batch), e)
            found = {}
        for gnd in batch:
            if gnd in found:
                run.store.put(kind, gnd, found[gnd], run.today)
                run.store.remove("gnd-failures", gnd)
                stored += 1
            else:
                single.append(gnd)
        run.batch_done()
        progress.advance(len(batch) - sum(1 for g in batch if g not in found))
        if pause:
            time.sleep(pause)
    # The search knows only current IDs; the record URL also follows redirects and says "unknown".
    for gnd in single:
        try:
            rec = record(gnd)
        except clients.NETWORK_ERRORS as e:
            # Not stored, so the next fetch asks again; one bad ID must not stop a long run.
            log.warning("gnd %s: skipped, %s", gnd, e)
            run.store.put("gnd-failures", gnd, str(e), run.today)
            failed += 1
        else:
            run.store.put(kind, gnd, from_record(rec) if rec else None, run.today)
            run.store.remove("gnd-failures", gnd)
            stored += 1
        if (stored + failed) % 50 == 0:
            run.batch_done()
        progress.advance()
        if pause:
            time.sleep(pause)
    run.batch_done()
    return {"asked": len(due), "stored": stored, "failed": failed}


def _fetch_genders(run: _Run, pairs, sparql, pause: float) -> dict[str, int]:
    qids = {qid for _, qid in pairs if qid} | {item["wikidata"] for item in _stored_items(run.store)}
    due = run.due("wikidata-genders", sorted(q for q in qids if clients.QID.fullmatch(q)))
    progress = Progress("wikidata-genders: QIDs asked", len(due))
    for start in range(0, len(due), clients.SPARQL_BATCH):
        batch = due[start:start + clients.SPARQL_BATCH]
        genders = clients.parse_gender_bindings(sparql(clients.build_gender_query(batch)))
        for qid in batch:
            run.store.put("wikidata-genders", qid, genders.get(qid, []), run.today)
        run.batch_done()
        progress.advance(len(batch))
        if pause and start + clients.SPARQL_BATCH < len(due):
            time.sleep(pause)
    return {"asked": len(due), "stored": len(due), "failed": 0}


def _fetch_labels(run: _Run, pairs, dnb_names: dict, sparql, pause: float) -> dict[str, int]:
    def has_gnd_name(gnd):
        return gnd in dnb_names or run.store.get("gnd-names", gnd)[0] is not None

    # A person needs its item's label when its own GND has no name: the same rule
    # person-names applies (catalogue.person_names.refresh_person_names).
    person_qids = {qid for _, qid in pairs if qid}
    needed = {qid for gnd, qid in pairs if qid and not (gnd and has_gnd_name(gnd))}
    # Items not on any person yet (the wikidata step adds them later): label unless one of
    # the item's GND IDs has a name.
    for item in _stored_items(run.store):
        qid = item["wikidata"]
        if qid not in person_qids and not any(map(has_gnd_name, item.get("gnd", ()))):
            needed.add(qid)
    qids = sorted(q for q in needed if clients.QID.fullmatch(q))
    due = run.due("wikidata-labels", qids)
    progress = Progress("wikidata-labels: QIDs asked", len(due))
    for start in range(0, len(due), clients.SPARQL_BATCH):
        batch = due[start:start + clients.SPARQL_BATCH]
        labels = clients.parse_label_bindings(sparql(clients.build_label_query(batch)))
        for qid in batch:
            run.store.put("wikidata-labels", qid, labels.get(qid), run.today)
        run.batch_done()
        progress.advance(len(batch))
        if pause and start + clients.SPARQL_BATCH < len(due):
            time.sleep(pause)
    return {"asked": len(due), "stored": len(due), "failed": 0}
