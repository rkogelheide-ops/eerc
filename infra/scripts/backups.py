# infra/scripts/backups.py - choose which database backups to restore or delete
#
# Backups are stored as blobs named like prod-20261112T210000Z.dump
# (year, month, day, "T", hour, minute, second, "Z" = UTC).
#
# Two jobs, both based only on the names:
#   - latest_backup:    the newest backup, the one to restore from.
#   - backups_to_delete: all backups except the newest ones (default: keep 10).
#
# Command line use (called by the GitHub Actions shell scripts):
#   one blob name per line on stdin  ->  results printed one per line on stdout
#   python3 infra/scripts/backups.py latest
#   python3 infra/scripts/backups.py to-delete
#
# This file uses only the Python standard library, so it runs with plain
# python3 on a GitHub Ubuntu runner without any pip install.

# "from __future__ import annotations" lets us write types like list[str] | None
# even on older Python versions (3.8/3.9) that would otherwise reject them.
from __future__ import annotations

import argparse
import re
import sys

# A regular expression ("regex") is a pattern for text. Read this one piece by piece:
#   ^          the name must start here
#   prod-      the literal text "prod-"
#   \d{8}      exactly 8 digits (the date, e.g. 20261112)
#   T          the literal letter T
#   \d{6}      exactly 6 digits (the time, e.g. 210000)
#   Z          the literal letter Z (UTC)
#   \.dump     the literal text ".dump" (the dot is escaped with a backslash)
#   $          the name must end here
# So "prod-latest.dump" or "readme.txt" do NOT match.
#
# re.ASCII: in Python, \d normally matches ANY Unicode digit, for example
# the Arabic-Indic digit three (U+0663) as well. With re.ASCII it matches
# only the ten digits 0-9, which is what a timestamp consists of.
#
# Note on "$": in Python it also matches just before a final line break
# ("...dump" followed by a newline). That does no harm here because every
# name is stripped (spaces and line breaks removed) before it is matched.
BACKUP_PATTERN = re.compile(r"^prod-\d{8}T\d{6}Z\.dump$", re.ASCII)


def _backups_only(names: list[str]) -> list[str]:
    # Returns only the names that are backups, sorted oldest first.
    # Sorting by name is enough because the timestamp is written
    # year-month-day, so alphabetical order equals time order.
    # Surrounding spaces are removed first; empty entries are dropped.
    cleaned = (name.strip() for name in names)
    return sorted(name for name in cleaned if BACKUP_PATTERN.match(name))


def latest_backup(names: list[str]) -> str | None:
    # The newest backup, or None if there is no backup at all.
    # [-1] is Python's way of saying "the last item in the list".
    backups = _backups_only(names)
    if not backups:
        return None
    return backups[-1]


def backups_to_delete(names: list[str], keep: int = 10) -> list[str]:
    # The backups that are older than the newest `keep` ones, oldest first.
    # Non-backup files are never included in the result.
    #
    # keep must be at least 1: keep=0 (or a negative number) would mark
    # EVERY backup for deletion, including the newest one that the next
    # start restores from. "raise ValueError" stops with an error instead
    # of silently deleting everything.
    if keep < 1:
        raise ValueError(f"keep must be at least 1, got {keep}")
    backups = _backups_only(names)
    # How many of the oldest backups are too many. If that is zero or less,
    # there is nothing to delete.
    surplus = len(backups) - keep
    if surplus <= 0:
        return []
    # backups[:surplus] is the first `surplus` items, i.e. the oldest ones.
    return backups[:surplus]


def main(argv: list[str] | None = None) -> int:
    # Reads the command line, reads blob names from stdin and prints the answer.
    # Returns the exit code: 0 means success.
    parser = argparse.ArgumentParser(
        description="Choose backups from a list of blob names read from stdin."
    )
    # "subcommand" means the first word after the script name decides what to do:
    # "latest" or "to-delete".
    subcommands = parser.add_subparsers(dest="command", required=True)
    subcommands.add_parser("latest", help="print the newest backup")
    subcommands.add_parser("to-delete", help="print the backups to delete")
    args = parser.parse_args(argv)

    # sys.stdin is the input the script receives (here: the blob names).
    # Blank lines are ignored; the functions also strip spaces around names.
    names = [line.strip() for line in sys.stdin if line.strip()]

    if args.command == "latest":
        result = latest_backup(names)
        # Print nothing when there is no backup; the shell script handles that.
        results = [] if result is None else [result]
    else:
        results = backups_to_delete(names)

    # print() adds a line break after each name, giving one name per line.
    for item in results:
        print(item)
    return 0


# This block runs only when the file is started directly
# (python3 infra/scripts/backups.py ...), not when another file imports it.
# sys.exit passes the return value of main() to the shell as the exit code.
if __name__ == "__main__":
    sys.exit(main())
