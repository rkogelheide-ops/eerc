"""CLI of the quality sample (#261); see the package docstring."""

import argparse
import sys
from collections import Counter
from pathlib import Path

import threading

from catalogue.db import connect, database_url
from catalogue.quality_sample import __doc__ as PACKAGE_DOC
from catalogue.quality_sample.draw import STRATA, draw, read_sample, write_sample
from catalogue.quality_sample.rows import review
from catalogue.quality_sample.verdicts import VerdictFile, format_rates, score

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
    r = sub.add_parser("review", help="start the local review app")
    r.add_argument("sample_json", type=Path)
    r.add_argument("verdicts_json", type=Path)
    r.add_argument("--port", type=int, default=5002)
    s = sub.add_parser("score", help="print the rates")
    s.add_argument("sample_json", type=Path)
    s.add_argument("verdicts_json", type=Path)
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
    elif args.command == "review":
        from catalogue.quality_sample.app import create_review_app

        app = create_review_app(database_url(), args.sample_json, args.verdicts_json)
        ranks = [int(r["rank"]) for r in read_sample(args.sample_json)]

        def warm():   # load every page once, so the list shows what is open
            with app.app_context():
                for rank in ranks:
                    app.config["get_review"](rank)
        threading.Thread(target=warm, daemon=True).start()
        print(f"Review app on http://127.0.0.1:{args.port}/ (verdicts -> {args.verdicts_json})")
        app.run(host="127.0.0.1", port=args.port, threaded=True)
    elif args.command == "score":
        vfile = VerdictFile(args.verdicts_json)
        reviews = []
        with connect(options=READ_ONLY) as conn:
            for row in read_sample(args.sample_json):
                r = review(conn, int(row["recording_id"]))
                if r is not None:
                    reviews.append((int(row["recording_id"]), r.rows))   # verdicts: drawn ID
        print(format_rates(score(reviews, vfile)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
