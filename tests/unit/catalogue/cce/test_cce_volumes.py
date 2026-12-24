from catalogue.cce.volumes import select

HEADER = "identifier\ttitle\tdjvu_txt\tbytes\n"
ROWS = [
    ("catalogofcopyrig243libr", "Catalog of Copyright Entries, New Series. Part 3: Musical Compositions 1929: Vol 24 No 1-12"),
    ("catalogofcopyrig3115lib", "Catalog of Copyright Entries, Third Series. Part 5: Music Jan-June 1957: Vol 11 No 1"),
    ("supplementalind3113libr", "Supplemental Index To Catalog of Copyright Entries, Compositions of Selected Authors 1923 Music Part"),
    ("catalogofcopyr413libr", "Catalog of Copyright Entries, New Series. Part 3: Musical Compositions Renewals 1946: Vol 41"),
    ("catalogofcopyrig413libr", "Catalog of Copyright Entries, New Series. Part 3: Musical Compositions Title Index 1946: Vol 41"),
    ("catalogofcopyrig41libr", "Catalog of Copyright Entries, New Series. Part 3: Unpublished Musical Compositions 1946: Vol 41"),
    ("catalogofcopyrig13libr", "Catalog of Copyright Entries, 1906 Musical Compositions Jul-Dec New Series Vol 1 Part 3"),
    ("catalogofcopyri173libr", "Catalog of Copyright Entries, 1922 Music New Series Vol 17 Pt 3"),
    ("catalogofcopy183libr", "Catalog of Copyright Entries, 1923 Music For the Year 1923 Vol 18 Part 3"),
]


def test_select_volumes_1906_1946(tmp_path):
    tsv = tmp_path / "volumes.tsv"
    tsv.write_text(HEADER + "".join(f"{i}\t{t}\t{i}_djvu.txt\t1\n" for i, t in ROWS), encoding="utf-8")
    vols = select(tsv)
    assert [(v.identifier, v.year, v.kind, v.layout) for v in vols] == [
        ("catalogofcopyrig13libr", 1906, "entries", "mid"),
        ("catalogofcopyri173libr", 1922, "entries", "after"),
        ("catalogofcopy183libr", 1923, "entries", "auto"),
        ("catalogofcopyrig243libr", 1929, "entries", "end"),
        ("catalogofcopyr413libr", 1946, "renewals", "renewals"),
        ("catalogofcopyrig41libr", 1946, "entries", "heading"),
    ]
    assert vols[3].file == "catalogofcopyrig243libr_djvu.txt"
