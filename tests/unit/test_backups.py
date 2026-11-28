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

import io

import pytest

from infra.scripts.backups import backups_to_delete, latest_backup, main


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


@pytest.mark.parametrize(
    "near_miss",
    [
        "prod-20261103T210000Z.dump.tmp",  # extra ending (e.g. an unfinished upload)
        "prod-2026110T210000Z.dump",  # only 7 digits in the date
        "xprod-20261103T210000Z.dump",  # extra letter in front
        # The same date written with Arabic-Indic digits: the characters
        # U+0660 to U+0669 look different but count as digits in Unicode.
        # chr(number) gives the character with that code number.
        "prod-" + "".join(chr(0x0660 + int(d)) for d in "20261103") + "T210000Z.dump",
    ],
)
def test_near_miss_names_never_match(near_miss):
    # parametrize runs this test once per name in the list above. Names that
    # only LOOK like backups must neither be restored nor deleted.
    assert latest_backup([near_miss]) is None
    names = [name(i) for i in range(1, 13)] + [near_miss]
    assert near_miss not in backups_to_delete(names)


def test_keep_below_one_is_rejected():
    # keep=0 would delete every backup, so it is an error.
    # "pytest.raises" passes only if the code inside raises that error.
    with pytest.raises(ValueError):
        backups_to_delete([name(1)], keep=0)


# The command line part: main() reads blob names from stdin and prints the
# result. monkeypatch replaces sys.stdin with a text "file" in memory
# (io.StringIO); capsys (another pytest helper) captures what is printed.
def run_cli(monkeypatch, capsys, command, lines):
    monkeypatch.setattr("sys.stdin", io.StringIO("".join(f"{line}\n" for line in lines)))
    exit_code = main([command])
    return exit_code, capsys.readouterr().out


def test_cli_latest_prints_newest(monkeypatch, capsys):
    code, out = run_cli(monkeypatch, capsys, "latest", [name(3), "", name(12), "notes.txt"])
    assert code == 0
    assert out == f"{name(12)}\n"


def test_cli_latest_prints_nothing_without_backup(monkeypatch, capsys):
    # No backup is not an error: exit code 0 and empty output. The shell
    # script (restore.sh) checks for the empty output.
    code, out = run_cli(monkeypatch, capsys, "latest", ["notes.txt"])
    assert code == 0
    assert out == ""


def test_cli_to_delete_prints_oldest_surplus(monkeypatch, capsys):
    code, out = run_cli(monkeypatch, capsys, "to-delete", [name(i) for i in range(1, 13)])
    assert code == 0
    assert out == f"{name(1)}\n{name(2)}\n"
