import shutil

from catalogue.cce.model import Entry, Person
from catalogue.cce.quality import for_volume, two_scan_agreement
from catalogue.cce.segment import RawEntry
from catalogue.cce.snapshot import FAILED_FILE, QUALITY_FILE, SNAPSHOT_FILE, ParseResult, parse_all, read, write
from catalogue.cce.volumes import Volume
from tests.catalogue_helpers import FIXTURES

VOL = Volume("v", "t", 1929, "entries", "v_djvu.txt", "auto")


def entry(year: int, number: int, title: str = "T", persons=None) -> Entry:
    return Entry(f"v#{number}", "v", year, (number,), title, None, persons or [Person("A. B", "music", None)],
                 "E pub.", str(number), "1929-01-01", "C")


def test_snapshot_round_trip(tmp_path):
    result = ParseResult([entry(1929, 14110)], [RawEntry("v", (3,), "x", None, False)], [], [], 0.0)
    write(result, tmp_path)
    assert list(read(tmp_path / SNAPSHOT_FILE)) == result.entries
    assert (tmp_path / FAILED_FILE).exists() and (tmp_path / QUALITY_FILE).exists()


def test_volume_quality_counts_missing_and_duplicates():
    q = for_volume(VOL, [entry(1929, n) for n in (1, 2, 2, 4)], [RawEntry("v", (5,), "x", None, False)], None)
    assert (q.first, q.last, q.missing, q.duplicates, q.failed, q.parsed) == (1, 5, [3], [2], 1, 4)
    assert q.index_used is False
    assert q.complete["title"] == 1.0 and q.complete["person"] == 1.0


def test_two_scan_agreement():
    assert two_scan_agreement([entry(1923, 1, "A"), entry(1923, 2, "B")],
                              [entry(1923, 1, "A"), entry(1923, 2, "C")]) == 0.5


def test_parse_all_on_fixture_dir(tmp_path):
    (tmp_path / "djvu_txt").mkdir()
    shutil.copy(FIXTURES / "cce" / "1929_end_number.txt", tmp_path / "djvu_txt" / "x_djvu.txt")
    (tmp_path / "volumes.tsv").write_text(
        "identifier\ttitle\tdjvu_txt\tbytes\n"
        "x\tCatalog of Copyright Entries, New Series. Part 3: Musical Compositions 1929: Vol 24 No 1-12\tx_djvu.txt\t1\n",
        encoding="utf-8")
    result = parse_all(tmp_path)
    q = result.quality[0]
    assert q.parsed >= 18 and q.missing == []
    assert any(e.title == "One sweet kiss" for e in result.entries)


def test_lean_read_drops_raw_and_claimant(tmp_path):
    e = entry(1929, 1)
    e.raw = "raw text"
    write(ParseResult([e], [], [], [], None), tmp_path)
    lean = next(read(tmp_path / SNAPSHOT_FILE, lean=True))
    assert lean.raw == "" and lean.claimant is None and lean.title == e.title


def test_sample_draws_n_lines(tmp_path):
    from catalogue.cce.snapshot import sample
    write(ParseResult([entry(1929, n) for n in range(1, 21)], [], [], [], None), tmp_path)
    assert len(sample(tmp_path, 5, 1).read_text(encoding="utf-8").splitlines()) == 5
