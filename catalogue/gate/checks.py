"""Check questions A-G of #100 scored against the owner's targets (2026-12-13).

Targets (owner): tables of A and D1/D2: of the rows found >= 90 % on the piece itself and
>= 80 % performer linked, <= 10 % missed although held; B1-B4 qualitatively right;
C1-C4 all, C5 >= 7 of 9 works; D3 right; E >= 5 of 6 cases; F all that are held; G1-G3 right.

How "qualitatively right" and "right" are measured is set here (rules next to each check),
so the owner can adjust a threshold in one place.

Persons and ensembles are matched by a pattern on the linked person's name, over all
persons that match: duplicates (three "Garde Républicaine" persons) do not fail a check,
but the output lists how many persons matched. Credits not linked to a person do not
count; how many there are is shown as a hint.
"""

from collections import Counter
from dataclasses import dataclass

from catalogue.gate.rows import RowResult, fold
from catalogue.recording_facts import person_links_sql, work_links_sql

ON_PIECE_MIN, PERFORMER_MIN, MISSED_MAX = 0.90, 0.80, 0.10

PASS, FAIL, INCOMPLETE = "pass", "fail", "incomplete"


@dataclass
class Check:
    id: str
    question: str
    measured: str
    target: str
    status: str
    detail: str = ""


def _pct(n: int, d: int) -> str:
    return f"{n}/{d} ({100 * n / d:.0f} %)" if d else "0/0"


# --- A, D1, D2: tables ----------------------------------------------------------------

def held_state(res: RowResult, held: dict[tuple[str, int], str], has_candidates: bool) -> str:
    """found | held_missed | not_held | unchecked"""
    if res.found:
        return "found"
    verdict = held.get((res.row.table, res.row.row))
    if verdict == "held":
        return "held_missed"
    if verdict == "not_held" or not has_candidates:
        return "not_held"
    return "unchecked"


def table_check(cid: str, question: str, results: list[RowResult], states: dict[int, str]) -> Check:
    found = [r for r in results if r.found]
    missed = sum(1 for s in states.values() if s == "held_missed")
    unchecked = sum(1 for s in states.values() if s == "unchecked")
    on_piece = sum(r.on_piece for r in found)
    perf = sum(r.performer_linked for r in found)
    held = len(found) + missed
    ok = (bool(found) and on_piece / len(found) >= ON_PIECE_MIN and perf / len(found) >= PERFORMER_MIN
          and (missed / held if held else 0) <= MISSED_MAX)
    status = INCOMPLETE if unchecked else (PASS if ok else FAIL)
    measured = (f"found {_pct(len(found), len(results))}; on piece {_pct(on_piece, len(found))}; "
                f"performer {_pct(perf, len(found))}; missed although held {_pct(missed, held)}")
    if unchecked:
        measured += f"; {unchecked} rows unchecked"
    return Check(cid, question, measured, "on piece >= 90 %, performer >= 80 %, missed although held <= 10 %", status)


def performer_slice_check(cid: str, question: str, results: list[RowResult], states: dict[int, str],
                          pattern: str) -> Check:
    """G: every held row of one performer is found and has the performer linked."""
    mine = [r for r in results if pattern in fold(r.row.performer)]
    held = [r for r in mine if states[r.row.row] in ("found", "held_missed")]
    ok_rows = [r for r in held if r.found and r.performer_linked]
    unchecked = [r for r in mine if states[r.row.row] == "unchecked"]
    years = sorted({r.row.year for r in ok_rows if r.row.year})
    labels = sorted({r.row.label for r in ok_rows if r.row.label})
    status = INCOMPLETE if unchecked else (PASS if held and len(ok_rows) == len(held) else FAIL)
    return Check(cid, question, f"{len(ok_rows)} of {len(held)} held rows found with performer linked"
                 f" ({len(mine)} rows in the table)", "all held rows", status,
                 f"labels: {', '.join(labels)}; years: {', '.join(years)}")


def single_record_checks(results: list[RowResult], states: dict[int, str], questions: list[str]) -> list[Check]:
    """F1-F6: the record is found by its number, with the right work and performer (unless not held)."""
    out = []
    for i, (res, question) in enumerate(zip(results, questions), start=1):
        state = states[res.row.row]
        if state == "not_held":
            status, measured = PASS, "not in the holdings"
        elif state == "unchecked":
            status, measured = INCOMPLETE, "not found; candidates unchecked"
        elif not res.found:
            status, measured = FAIL, "held but not found"
        else:
            ok = res.on_piece and res.performer_linked
            status = PASS if ok else FAIL
            measured = f"found ({'+'.join(res.found_by)}); work {'right' if res.on_piece else 'wrong'}; " \
                       f"performer {'linked' if res.performer_linked else 'not linked'}"
        out.append(Check(f"F{i}", question, measured, "found with right work and performer, if held", status,
                         "; ".join(res.works[:2])))
    return out


def top_performer_check(results: list[RowResult], expected: str) -> Check:
    """D3: the most frequent linked performer of the Tab. 12 works found."""
    counts = Counter()
    for r in results:
        for p in r.performers:
            counts[p] += 1
    top = counts.most_common(3)
    ok = bool(top) and expected in fold(top[0][0])
    return Check("D3", "Who recorded most of the Pathé exclusives (Tab. 12)?",
                 "; ".join(f"{n} ({c})" for n, c in top) or "no linked performer", f"{expected} on top", PASS if ok else FAIL,
                 f"{sum(r.found for r in results)} of {len(results)} rows found")


# --- B: reception curves --------------------------------------------------------------

# The work's and its parts' linked sides, each with one year, the first that exists: its own when the
# side is dated to one year (a range such as "19.." would pile up on its first year); else the year of
# its recording when the side is a confirmed mention and that year is one year (#129, build step B7);
# else the year estimated from its record's catalogue-number neighbours (#227, record_year_estimate);
# null without any. A recording with an own one-year date on any side ignores the recording year and
# the estimates for its other sides, and one with a recording year ignores the estimates, so it never
# counts again in a derived year. Columns: k (recording, or the side without one), y, estimated,
# derived (y is the recording year). Parameter: gnd.
def _side_years(derived: bool = True) -> str:
    """The CTEs above; derived: work links carried over from another entry of the recording count (#129)."""
    return f"""
    with piece as (select id from work where gnd = %(gnd)s
                   union select r.from_work_id from work_relation r join work w on w.id = r.to_work_id
                    where w.gnd = %(gnd)s and r.type = 'part_of'),
    linked as (
      select coalesce('r' || m.recording_id, 'm' || m.id) k,
             coalesce(coalesce(m.year_to, m.year_from) = m.year_from, false) own, m.year_from, e.year est,
             case when m.link_status = 'confirmed' and rec.year_to = rec.year_from then rec.year_from end ry
        from {work_links_sql(derived)} mw join mention m on m.id = mw.mention_id
        left join recording rec on rec.id = m.recording_id
        left join record_year_estimate e on e.source_record_id = m.source_record_id
       where mw.work_id in (select id from piece) and mw.status <> 'rejected'),
    marked as (select *, bool_or(own) over (partition by k) dated, bool_or(ry is not null) over (partition by k) has_ry
                 from linked),
    sides as (
      select k, case when own then year_from when not dated then coalesce(ry, case when not has_ry then est end) end y,
             not own and not dated and not has_ry and est is not null estimated,
             not own and not dated and ry is not null derived
        from marked)
"""


def year_counts(conn, gnd: str, first: int, last: int, derived: bool = True) -> dict[int, int]:
    """Distinct recordings (a side without recording counts alone) per year, of the work and its parts:
    own one-year dates, else estimated years (_side_years)."""
    rows = conn.execute(
        _side_years(derived) + "select y, count(distinct k) n from sides where y between %(a)s and %(b)s group by 1",
        {"gnd": gnd, "a": first, "b": last}).fetchall()
    counts = {y: 0 for y in range(first, last + 1)}
    counts.update({r["y"]: r["n"] for r in rows})
    return counts


def estimated_count(conn, gnd: str, first: int, last: int, derived: bool = True) -> int:
    """Recordings counted in the period only through an estimated year (no own one-year date there)."""
    return conn.execute(
        _side_years(derived) + "select count(distinct k) n from sides where y between %(a)s and %(b)s and estimated"
        " and k not in (select k from sides where y between %(a)s and %(b)s and not estimated)",
        {"gnd": gnd, "a": first, "b": last}).fetchone()["n"]


def derived_count(conn, gnd: str, first: int, last: int, derived: bool = True) -> int:
    """Recordings counted in the period through their recording year (#129): no own one-year date on a side."""
    return conn.execute(
        _side_years(derived) + "select count(distinct k) n from sides where y between %(a)s and %(b)s and derived",
        {"gnd": gnd, "a": first, "b": last}).fetchone()["n"]


def undated_count(conn, gnd: str, derived: bool = True) -> int:
    """Recordings of the work and its parts with a side that has no one-year date, recording year or estimate:
    they cannot show on a curve."""
    return conn.execute(_side_years(derived) + "select count(distinct k) n from sides where y is null",
                        {"gnd": gnd}).fetchone()["n"]


def share(counts: dict[int, int], first: int, last: int) -> float:
    total = sum(counts.values())
    return sum(n for y, n in counts.items() if first <= y <= last) / total if total else 0.0


def rule_b1(c: dict[int, int]) -> bool:
    """Peak 1906-1909, falling afterwards: the 1912-1914 average stays below the peak."""
    peak_year = max(c, key=lambda y: (c[y], -y))
    late = sum(c[y] for y in (1912, 1913, 1914)) / 3
    return c[peak_year] > 0 and 1906 <= peak_year <= 1909 and late < c[peak_year]


def rule_b2(c: dict[int, int]) -> bool:
    """Few recordings in the first years after the 1904 premiere: 1904-1906 <= 20 % of 1904-1914."""
    return sum(c.values()) > 0 and share(c, 1904, 1906) <= 0.20


def rule_b3(c: dict[int, int]) -> bool:
    """A burst right after the premiere (Nov 1907): 1907-1908 >= 60 % of 1907-1914."""
    return sum(c.values()) > 0 and share(c, 1907, 1908) >= 0.60


def rule_b4(c: dict[int, int]) -> bool:
    """Complete recordings only with electrical recording: >= 70 % of 1900-1930 from 1925 on."""
    return sum(c.values()) > 0 and share(c, 1925, 1930) >= 0.70


B_CHECKS = [
    ("B1", "Recordings per year of 'La donna è mobile', 1900-1914: rising to a peak around 1907/08, then falling",
     "300166273", 1900, 1914, rule_b1, "peak 1906-1909, 1912-14 below the peak"),
    ("B2", "'Un bel dì': significant numbers only about four years after the 1904 premiere",
     "300122284", 1904, 1914, rule_b2, "1904-06 <= 20 % of 1904-14"),
    ("B3", "'Wir tanzen Ringelreih'n': many recordings 1907/08, hardly any afterwards",
     "300187750", 1907, 1914, rule_b3, "1907-08 >= 60 % of 1907-14"),
    ("B4", "Eine kleine Nachtmusik: recordings only from 1925 (electrical recording)",
     "300108508", 1900, 1930, rule_b4, ">= 70 % of 1900-30 from 1925 on"),
]


def b_checks(conn, derived: bool = True) -> list[Check]:
    out = []
    for cid, question, gnd, first, last, rule, target in B_CHECKS:
        counts = year_counts(conn, gnd, first, last, derived)
        curve = ", ".join(f"{y}: {n}" for y, n in sorted(counts.items()) if n)
        undated = undated_count(conn, gnd, derived)
        estimated = estimated_count(conn, gnd, first, last, derived)
        through_year = derived_count(conn, gnd, first, last, derived)
        out.append(Check(cid, question, curve or "no dated recordings", target, PASS if rule(counts) else FAIL,
                         f"{sum(counts.values())} dated recordings in the period ({through_year} through another entry of"
                         f" the recording, {estimated} estimated from catalogue numbers); {undated} linked"
                         " recordings without an exact year"))
    return out


# --- C: ensembles and canon -----------------------------------------------------------

def persons_matching(conn, pattern: str) -> list[int]:
    return [r["id"] for r in conn.execute("select id from person where name ~* %s", (pattern,))]


def composers_recorded_by(conn, person_ids: list[int], before: int, derived: bool = True) -> Counter:
    """Composers of the sides the persons play on (from the linked work, else the composer credit)."""
    rows = conn.execute(
        f"""with side as (select distinct m.id, coalesce('r' || m.recording_id, 'm' || m.id) rk
                           from mention m join {person_links_sql(derived)} mp on mp.mention_id = m.id
                          where mp.person_id = any(%(p)s) and m.year_from < %(y)s),
                comp as (select s.rk, coalesce(cp.name, w.composer_text) c
                           from side s join {work_links_sql(derived)} mw on mw.mention_id = s.id and mw.status <> 'rejected'
                           join work w on w.id = mw.work_id left join person cp on cp.id = w.composer_person_id
                         union
                         select s.rk, coalesce(p.name, mp.name_as_credited)
                           from side s join mention_person mp on mp.mention_id = s.id and mp.role_category = 'composer'
                           left join person p on p.id = mp.person_id)
           select c, count(distinct rk) n from comp where c is not null group by c order by n desc, c""",
        {"p": person_ids, "y": before}).fetchall()
    return Counter({r["c"]: r["n"] for r in rows})


def unlinked_credits(conn, pattern: str) -> int:
    return conn.execute("select count(*) n from mention_person where person_id is null and name_as_credited ~* %s",
                        (pattern,)).fetchone()["n"]


C_ENSEMBLES = [
    ("C1", "Composers most recorded by the Coldstream Guards Band before 1914", r"coldstream", ["sullivan", "sousa"]),
    ("C2", "Composers most recorded by the Musique de la Garde Républicaine before 1914",
     r"garde r[ée]publicaine", ["gounod", "ganne"]),
    ("C3", "Composers most recorded by the Musica della Reale Marina Italiana before 1914",
     r"marina italiana|r\. marina", ["wagner", "rossini", "verdi"]),
    ("C4", "Composers most recorded by the k.u.k. Infanterie-Regiment Hoch- und Deutschmeister Nr. 4 before 1914",
     r"deutschmeister", ["strauss", "lehar"]),
]

# C5: Beethoven works recorded more than once before 1914 (title patterns on the work's titles).
BEETHOVEN_GND = "118508288"
C5_WORKS = [
    ("Fidelio: Hat man nicht auch Gold", r"hat man nicht auch gold"),
    ("Fidelio: Ha, welch ein Augenblick", r"welch ein augenblick"),
    ("Fidelio: Komm, Hoffnung", r"komm,? hoffnung"),
    ("op. 48/4 Die Ehre Gottes aus der Natur", r"ehre gottes"),
    ("WoO 133 In questa tomba oscura", r"questa tomba"),
    ("op. 128 Der Kuss", r"\mder ku(ss|ß)\M"),
    ("Leonore Overture No. 3 op. 72b", r"leonore.*(3|iii)"),
    ("Egmont Overture", r"egmont"),
    ("Piano Sonata op. 27/2", r"mondschein|moonlight|clair de lune|quasi una fantasia|op\. ?27,? ?(n[or]\. ?)?2"),
]
C5_MIN = 7


def c_checks(conn, derived: bool = True) -> list[Check]:
    out = []
    for cid, question, pattern, expected in C_ENSEMBLES:
        ids = persons_matching(conn, pattern)
        counts = composers_recorded_by(conn, ids, 1915, derived) if ids else Counter()
        n = max(3, len(expected))
        top = counts.most_common(n)
        top_names = [fold(c) for c, _ in top]
        ok = all(any(e in name for name in top_names) for e in expected)
        out.append(Check(cid, question, "; ".join(f"{c} ({k})" for c, k in top) or "none",
                         f"{', '.join(expected)} in the top {n}", PASS if ok else FAIL,
                         f"{len(ids)} persons match; {unlinked_credits(conn, pattern)} credits not linked to a person"))

    hits = []
    for name, pattern in C5_WORKS:
        n = conn.execute(
            """select count(distinct coalesce('r' || m.recording_id, 'm' || m.id)) n
                 from work w join person cp on cp.id = w.composer_person_id and cp.gnd = %(g)s
                 join mention_work mw on mw.work_id = w.id and mw.status <> 'rejected'
                 join mention m on m.id = mw.mention_id and m.year_from < 1915
                where exists (select 1 from work_title wt where wt.work_id = w.id and wt.title ~* %(p)s)
                   or w.title ~* %(p)s""", {"g": BEETHOVEN_GND, "p": pattern}).fetchone()["n"]
        hits.append((name, n))
    more_than_once = [h for h in hits if h[1] >= 2]
    out.append(Check("C5", "Beethoven works recorded more than once before 1914", f"{len(more_than_once)} of {len(hits)}",
                     f">= {C5_MIN} of {len(hits)}", PASS if len(more_than_once) >= C5_MIN else FAIL,
                     "; ".join(f"{n}: {k}" for n, k in hits)))
    return out


# --- E: composer as performer ---------------------------------------------------------

PLAYING_ROLES = ("performer", "instrumental", "vocal", "accompanist", "conductor", "ensemble")

# (case, composer pattern, title pattern or None, partner pattern or None)
E_CASES = [
    ("Debussy with Mary Garden (Ariettes oubliées, Pelléas)", r"^debussy, claude", r"ariette|pell[ée]as|m[ée]lisande", r"garden, mary"),
    ("Elgar (Carissima; Violin Concerto with Marie Hall)", r"^elgar, edward", r"carissima|concerto|konzert", None),
    ("Stravinsky (Sérénade en la)", r"^stravinsk", r"s[ée]r[ée]nade", None),
    ("Pessard with Vaguet (Pathé)", r"^pessard", None, r"vaguet"),
    ("Atterberg (Symphony No. 6)", r"^atterberg", r"sym|sinf", None),
    ("Leoncavallo accompanying Caruso (Mattinata)", r"^leoncavallo, ruggiero", r"mattinata", r"caruso"),
]
E_MIN = 5


def e_case_sides(conn, composer: str, title: str | None, partner: str | None, derived: bool = True) -> int:
    """Sides where the person is the composer (credit or the work's composer) and also plays or conducts."""
    return conn.execute(
        f"""with who as (select id from person where name ~* %(c)s)
           select count(distinct m.id) n from mention m
            where exists (select 1 from {person_links_sql(derived)} mp where mp.mention_id = m.id
                           and mp.person_id in (select id from who) and mp.role_category = any(%(play)s))
              and (exists (select 1 from mention_person mp where mp.mention_id = m.id
                            and mp.person_id in (select id from who) and mp.role_category = 'composer')
                   or exists (select 1 from {work_links_sql(derived)} mw join work w on w.id = mw.work_id
                               where mw.mention_id = m.id and mw.status <> 'rejected'
                                 and w.composer_person_id in (select id from who)))
              and (%(t)s::text is null or m.title ~* %(t)s)
              and (%(pa)s::text is null or exists (select 1 from {person_links_sql(derived)} mp join person p on p.id = mp.person_id
                                                  where mp.mention_id = m.id and p.name ~* %(pa)s))""",
        {"c": composer, "t": title, "pa": partner, "play": list(PLAYING_ROLES)}).fetchone()["n"]


def e_checks(conn, derived: bool = True) -> list[Check]:
    results = [(case, e_case_sides(conn, c, t, p, derived)) for case, c, t, p in E_CASES]
    ok = sum(1 for _, n in results if n)
    return [Check("E1", "Recordings on which the composer performs (composer and player/conductor on one side)",
                  f"{ok} of {len(results)} cases", f">= {E_MIN} of {len(results)}", PASS if ok >= E_MIN else FAIL,
                  "; ".join(f"{case}: {n} sides" for case, n in results))]


# --- F7: a series without numbers -----------------------------------------------------

def f7_check(conn, derived: bool = True) -> Check:
    n = conn.execute(
        f"""select count(distinct m.id) n from mention m join {person_links_sql(derived)} mp on mp.mention_id = m.id
             join person p on p.id = mp.person_id
            where p.name ~* '^meisel, edmund' and m.title ~* 'ger[äa]usch'""").fetchone()["n"]
    return Check("F7", "Edmund Meisel, Geräusch-Musik I-XII, Grammophon (one series, 12 sides)",
                 f"{n} sides with Meisel linked", "found with Meisel linked", PASS if n else FAIL)

