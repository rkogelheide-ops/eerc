from catalogue.cce.segment import RawEntry, clean_line, split_volume
from tests.catalogue_helpers import FIXTURES

CCE = FIXTURES / "cce"


def fixture(name: str) -> str:
    return (CCE / name).read_text(encoding="utf-8")


def by_no(text: str, layout: str = "auto") -> dict[int, RawEntry]:
    entries, _, _ = split_volume(text, "v", layout)
    return {e.numbers[0]: e for e in entries}


def test_end_numbers_close_entries():
    by = by_no(fixture("1929_end_number.txt"))
    assert set(range(14093, 14113)) <= set(by)
    assert by[14103].text.startswith("On the road again; words and music by J. B. Jones and Will Shade.")
    assert by[14113].numbers == (14113, 14114, 14115)


def test_furniture_dropped_inside_entry():
    text = by_no(fixture("1929_end_number.txt"))[14098].text
    assert "CATALOGUE OF COPYRIGHT" not in text and "137" not in text
    assert text.startswith("Old (The) rugged road; words and music by J. Albert McColm")


def test_hyphenated_line_break_joined():
    assert "words and music by F. A. Wiren" in by_no(fixture("1929_end_number.txt"))[14094].text


def test_bracket_numbers_and_repeat():
    by = by_no(fixture("1910_caps.txt"))
    assert by[5035].repeat_title is True and by[5034].repeat_title is False
    assert by[5034].text.startswith("LIED DES GRAFEN VON LUXEMBURG; aus der operette")
    assert "Vienna, Austria." in by[5034].text           # the registration after "[5034" belongs to 5034
    assert by[5041].text.startswith("LIFE’S HOPE; words and music by")


def test_bracket_number_ocr_error_repaired():
    assert 5036 in by_no(fixture("1910_caps.txt"))        # printed as "[50386"


def test_first_word_heading_1940s():
    by = by_no(fixture("1940_first_word.txt"))
    assert by[16399].text.startswith("could use a dream")
    assert by[16399].heading == "I"


def test_catchword_number_is_not_an_entry():
    by = by_no(fixture("1940_first_word.txt"))
    assert 16417 not in by                               # page catchword between 16403 and 16404
    assert 16404 in by


def test_index_lines_split_off():
    index = fixture("1929_index.txt").splitlines()
    pages = ["\n".join(index[i:i + 40]) for i in range(0, len(index), 40)]    # 6 index pages
    text = fixture("1929_end_number.txt") + "\n\nINDEX\n\n" + "\n\nINDEX\n\n".join(pages)
    entries, index, _ = split_volume(text, "v")
    assert any(line.startswith("Zuro (Josiah)") for line in index)
    assert max(e.numbers[0] for e in entries) <= 14113


def test_heading_layout_keyed_by_registration():
    text = ("GITTLE, ALBERT LEON, 1922- I can’t forget you;\nwords by A. L. Gittle. © 12-18-46; A. L. Gittle,\n"
            "Council Bluffs, Ia.; EU56952.\nGIUFFRE, ALFRED JOSEPH. Now I realize; words\n"
            "by Mel Burks. © 4-4-46; A. J. Giuffré, Oakland,\nCalif.; HU15177.\n")
    entries, _, _ = split_volume(text, "v", "heading")
    assert [e.reg_key for e in entries] == ["EU56952", "EU15177"]
    assert entries[1].text.startswith("GIUFFRE, ALFRED JOSEPH. Now I realize; words by Mel Burks.")


def test_clean_line_noise():
    assert clean_line("Wright. © May 14, 1929; 2 ce. June 4; EH unp. 7407") == \
        "Wright. © May 14, 1929; 2 c. June 4; E unp. 7407"
    assert clean_line("© Dee. 20, 1909; 2 ¢. Jan. 6, 1910;") == "© Dec. 20, 1909; 2 c. Jan. 6, 1910;"
    assert clean_line("Southern musie pub. co., ine., New York.") == "Southern music pub. co., inc., New York."
    assert clean_line("of U. 8.; pf.") == "of U. S.; pf."


def test_number_list_capped():
    text = "SONG ONE; by A. Smith. [140, 205364\nC 1, Jan. 2, 1908.\nSONG TWO; by B. Jones. [141\nC 2, Jan. 2, 1908.\n" \
           "SONG THREE; by C. Brown. [142\nC 3.\nSONG FOUR; by D. Black. [143\nC 4.\nSONG FIVE; by E. White. [144\nC 5.\n"
    entries, _, _ = split_volume(text, "v", "bracket")
    assert entries[0].numbers == (140,)


def test_monthly_index_block_between_entries():
    entries_text = fixture("1929_end_number.txt")
    index = fixture("1929_index.txt").splitlines()
    pages = "\n\nINDEX\n\n".join("\n".join(index[i:i + 40]) for i in range(0, len(index), 40))
    front = "\n".join(["WASHINGTON", "GOVERNMENT PRINTING OFFICE", "1929"] * 40) + "\n"   # next issue's title pages
    later = "Zebra song; words and music by A. Smith. © June 4, 1929; E pub. 1; A. Smith, Boston. 14116\n" \
            "Zither song; words and music by B. Smith. © June 4, 1929; E pub. 2; B. Smith, Boston. 14117\n"
    entries, index_lines, _ = split_volume(entries_text + "\n\nINDEX\n\n" + pages + "\n" + front + later, "v")
    numbers = {e.numbers[0] for e in entries}
    assert {14110, 14116, 14117} <= numbers
    assert any(line.startswith("Zuro (Josiah)") for line in index_lines)


def test_bare_number_after_header_1922():
    # 1921-1922: the OCR lost most "[" of "[n"; the number still follows the header
    by = by_no(fixture("1922_bare_number.txt"), "after")
    assert by[12250].text.startswith("AINSI PARLA TOUT BAS MA BIEN-AIMEE")
    assert "Henry Lemoine" in by[12250].text
    assert by[12253].text.startswith("AIRCASTLES; words by S. E. Wolfe")
    assert "1922" in by[12253].text                  # its registration, not the next entry's
    assert by[12257].text.startswith("ABA (Dawn); by Ethelbert Nevin")


def test_auto_picks_header_binding_when_numbers_lost_brackets():
    assert by_no(fixture("1922_bare_number.txt"))[12253].text.startswith("AIRCASTLES")


def test_bracket_number_mid_line_closes_its_header():
    lines = []
    for n in range(5030, 5038):
        lines += [f"SONG {n}; by A. Smith{n % 10}. [{n} Oliver Ditson co., Boston.",
                  f"© Jan. 3, 1910; 2 c. Jan. 4, 1910; E {220000 + n}; Oliver Ditson co.", ""]
    by = by_no("\n".join(lines), "bracket")
    assert by[5034].text.startswith("SONG 5034; by A. Smith4.")
    assert "E 225034" in by[5034].text and "SONG 5035" not in by[5034].text


def test_no_first_word_heading_in_header_layouts():
    entries, _, _ = split_volume(fixture("1910_caps.txt"), "v", "bracket")
    assert all(e.heading is None for e in entries)
