"""Measure how the DNB author-line parser (245 $c) handles the lines it used to keep whole.

Read-only. Takes the distinct source lines of DNB author/composer credits whose stored name
has a comma and four or more words (lines the parser kept whole before #163), parses each
again with the current `parse_responsibility` and prints how many still stay whole, how
many split now, and random examples of the split ones for review.

Usage: python -m catalogue.check_author_lines [--sample N] [--examples N]
"""

import argparse
import random

from catalogue.db import connect
from catalogue.importers.credit_text import parse_responsibility

QUERY = ("select distinct mp.source_text from mention_person mp join mention m on m.id = mp.mention_id"
         " join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
         " where s.code = 'dnb' and mp.role_category in ('author', 'composer') and mp.name_as_credited ~ ', '"
         " and array_length(regexp_split_to_array(mp.name_as_credited, '\\s+'), 1) >= 4")


def classify(lines: list[str]) -> tuple[list[str], list[tuple[str, list[tuple[str, str]]]]]:
    """(lines still whole, [(line, [(name, category)])] of lines that split now)."""
    whole, split = [], []
    for line in lines:
        credits = parse_responsibility(line)
        if len(credits) <= 1 and (not credits or ", " in credits[0].name_as_credited):
            whole.append(line)
        else:
            split.append((line, [(c.name_as_credited, c.role_category) for c in credits]))
    return whole, split


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m catalogue.check_author_lines")
    parser.add_argument("--sample", type=int, help="only N random lines")
    parser.add_argument("--examples", type=int, default=30, help="split examples to print")
    args = parser.parse_args(argv)
    with connect() as conn:
        conn.execute("set statement_timeout = '120s'")
        lines = [r["source_text"] for r in conn.execute(QUERY) if r["source_text"]]
    rng = random.Random(163)
    if args.sample:
        lines = rng.sample(lines, min(args.sample, len(lines)))
    whole, split = classify(lines)
    print(f"lines: {len(lines)}  split now: {len(split)}  still whole: {len(whole)}")
    print("\n-- split examples")
    for line, credits in rng.sample(split, min(args.examples, len(split))):
        print(f"{line}\n    -> {credits}")
    print("\n-- still whole (examples)")
    for line in rng.sample(whole, min(args.examples, len(whole))):
        print(f"    {line}")


if __name__ == "__main__":
    main()
