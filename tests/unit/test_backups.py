# tests/unit/test_backups.py - unit tests for the backup selection logic
#
# The on-demand environment keeps database backups in Azure Blob Storage.
# Two rules decide which backups matter:
#   - the newest backup is the one to restore from ("latest"),
#   - only the newest 10 backups are kept, older ones are deleted ("to-delete").
#
# These functions only look at blob names (strings), so no database and no
# Azure account is needed. Backup names look like prod-20261112T210000Z.dump:
# the timestamp is written year-month-day, so sorting the names alphabetically
# also sorts them by time.

from infra.scripts.backups import latest_backup, backups_to_delete


# Helper: builds a valid backup name for day i of November 2026.
# The :02d means "two digits, with a leading zero if needed", so day 3 becomes "03".
def name(i):
    return f"prod-202611{i:02d}T210000Z.dump"


def test_latest_picks_newest_regardless_of_order():
    # The names are given in a jumbled order; the newest (day 12) must win.
    assert latest_backup([name(3), name(12), name(7)]) == name(12)


def test_latest_none_when_empty_or_no_match():
    # "None" is Python's way of saying "no value". Empty input and names that
    # do not match the backup pattern both give None.
    assert latest_backup([]) is None
    assert latest_backup(["notes.txt", "prod-latest.dump"]) is None


def test_keeps_newest_ten():
    # 12 backups: the 2 oldest (days 1 and 2) are returned for deletion,
    # the newest 10 are kept. The result is ordered oldest first.
    names = [name(i) for i in range(1, 13)]
    assert backups_to_delete(names) == [name(1), name(2)]


def test_nothing_deleted_with_ten_or_fewer():
    # Exactly 10 backups: all of them are kept, so the list to delete is empty.
    assert backups_to_delete([name(i) for i in range(1, 11)]) == []


def test_foreign_files_never_deleted():
    # A file that is not a backup (readme.txt) must never appear in the
    # delete list, even when there are more than 10 backups.
    names = [name(i) for i in range(1, 13)] + ["readme.txt"]
    assert "readme.txt" not in backups_to_delete(names)
