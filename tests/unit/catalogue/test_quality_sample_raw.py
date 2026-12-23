from catalogue.quality_sample.raw import RawLine, mark_lines, raw_lines

DNB = {"leader": "x", "cf": {"001": "1132217148"},
       "df": [["245", "1", "0", [["a", "Willst du das süße Mädel sein"], ["b", "Tango"],
                                  ["c", "Musik: Fritz Weber, Text: Bruno Balz"]]],
              ["500", " ", " ", [["a", "Fritz Weber Tanz-Orchester mit Refraingesang: Fritz Weber"]]]]}


def test_marc_lines_keep_every_field_and_subfield():
    lines = raw_lines(DNB)
    assert RawLine("001", "1132217148") in lines
    assert RawLine("245", "$a Willst du das süße Mädel sein $b Tango $c Musik: Fritz Weber, Text: Bruno Balz") in lines


def test_json_lines_are_paths_to_non_empty_leaves():
    lines = raw_lines({"title": "X", "tracks": [{"title": "A", "artists": []},
                                                  {"extraartists": [{"name": "Axel Marberg", "anv": "Axel Mahrberg", "id": None}]}]})
    assert lines == [RawLine("title", "X"), RawLine("tracks[0].title", "A"),
                     RawLine("tracks[1].extraartists[0].name", "Axel Marberg"),
                     RawLine("tracks[1].extraartists[0].anv", "Axel Mahrberg")]


def test_mark_prefers_the_credit_line_and_reports_found_labels():
    segs, found = mark_lines(raw_lines(DNB), [
        ("P3", "Fritz Weber Tanz-Orchester", None),
        ("P4", "Fritz Weber", "Fritz Weber Tanz-Orchester mit Refraingesang: Fritz Weber"),
        ("P9", "Nobody Here", None)])
    line500 = segs[[l.label for l in raw_lines(DNB)].index("500")]
    assert [s.mark for s in line500 if s.mark] == ["P3", "P4"]   # P4 = the second "Fritz Weber", after P3's span
    assert found == {"P3", "P4"}


def test_mark_is_case_insensitive_and_never_overlaps():
    segs, found = mark_lines([RawLine("245", "$a kleines herz")], [("W1", "Kleines Herz", None), ("W2", "Herz", None)])
    assert found == {"W1"}


def test_marked_segments_join_back_to_the_line():
    lines = raw_lines(DNB)
    segs, _ = mark_lines(lines, [("P1", "bruno balz", None)])
    assert ["".join(s.text for s in line) for line in segs] == [l.text for l in lines]
    assert [s for line in segs for s in line if s.mark][0].text == "Bruno Balz"   # source casing kept


def test_decomposed_umlauts_in_the_record_still_match():
    # DNB payloads store "ü" as "u" + combining diaeresis; titles in the catalogue are composed.
    import unicodedata
    nfd = {"df": [["245", "1", "0", [["a", unicodedata.normalize("NFD", "Willst du das süße Mädel sein")]]]]}
    segs, found = mark_lines(raw_lines(nfd), [("W1", "Willst du das süße Mädel sein", None)])
    assert found == {"W1"} and segs[0][1].text == "Willst du das süße Mädel sein"
