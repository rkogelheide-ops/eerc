"""Smoke test after a deploy: GET <base-url>/health/smoke must answer "ok".

Usage:
    python3 infra/scripts/smoke.py <base-url> [--allow-empty]

The route (catalogue/web/smoke.py) runs a few checks inside the website: settings,
read-only database role, a search on real data, one person page. This script asks
up to 6 times, SMOKE_RETRY_PAUSE seconds apart (default 30): right after a start the
database cache is cold and the first searches can time out (#84). Each failed try
warms the cache further; after the morning start the third try usually passes,
so 6 leaves room for a slow morning (#243). It passes on HTTP
200 with "status": "ok", or "empty" with --allow-empty (production before its first
import), and otherwise prints the answer and exits 1. Standard library only, so it
runs on the GitHub runner without installing anything.
"""

import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.request

TRIES = 6
TIMEOUT_S = 40     # the route stays below gunicorn's 30 s worker timeout


def ask(url: str) -> tuple[int, dict | None]:
    """HTTP status and JSON body; (0, None) when the request failed."""
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT_S) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        try:
            return error.code, json.load(error)
        except ValueError:
            return error.code, None
    except (urllib.error.URLError, OSError, http.client.HTTPException, ValueError) as error:
        print(f"Request failed: {error}")
        return 0, None


def main(argv: list[str]) -> int:
    args = [a for a in argv if a != "--allow-empty"]
    if len(args) != 1:
        print("Usage: smoke.py <base-url> [--allow-empty]", file=sys.stderr)
        return 2
    accepted = {"ok", "empty"} if "--allow-empty" in argv else {"ok"}
    url = args[0].rstrip("/") + "/health/smoke"
    pause = float(os.environ.get("SMOKE_RETRY_PAUSE", "30"))
    for attempt in range(1, TRIES + 1):
        status, body = ask(url)
        result = (body or {}).get("status")
        if status == 200 and result in accepted:
            print(f"Smoke test passed: {result} {json.dumps((body or {}).get('checks', {}))}")
            return 0
        print(f"Smoke test attempt {attempt}/{TRIES}: HTTP {status}, {json.dumps(body)}")
        if status == 200 and result == "empty":
            break      # an empty catalogue does not fill itself within a minute
        if attempt < TRIES:
            time.sleep(pause)
    print(f"ERROR: smoke test failed at {url}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
