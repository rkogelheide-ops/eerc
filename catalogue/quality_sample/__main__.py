"""CLI of the quality sample (#261); see the package docstring."""

import argparse
import sys
from collections import Counter
from pathlib import Path

from catalogue.db import connect
from catalogue.quality_sample import __doc__ as PACKAGE_DOC
from catalogue.quality_sample.draw import STRATA, draw, write_sample

READ_ONLY = "-c statement_timeout=120000 -c default_transaction_read_only=on"


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m catalogue.quality_sample", description=PACKAGE_DOC.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    d = sub.add_parser("draw", help="draw the stratified sample")
    d.add_argument("sample_json", type=Path)
    d.add_argument("--size", type=int, default=120)
    d.add_argument("--batches", type=int, default=3)
    d.add_argument("--seed", default="eerc-261")
    return p


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    if args.command == "draw":
        if args.sample_json.exists():
            print(f"{args.sample_json} exists; not overwritten", file=sys.stderr)
            return 2
        with connect(options=READ_ONLY) as conn:
            rows = draw(conn, args.size, args.batches, args.seed)
        write_sample(args.sample_json, rows)
        print(f"{len(rows)} recordings in {max((r['batch'] for r in rows), default=0)} batches -> {args.sample_json}")
        for s in STRATA:
            print(f"  {s}: " + ", ".join(f"{k} {n}" for k, n in sorted(Counter(r[s] for r in rows).items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
