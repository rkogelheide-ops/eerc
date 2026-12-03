# Label cleaning and the label registry (catalogue/data/labels.csv).

from catalogue import labels
from catalogue.labels import LabelMatch, clean_label, default_registry, load_registry
from catalogue.matrix import KNOWN_FAMILIES, matrix_family

HEADER = "id,name,family,parent_id,dnb_label_code,discogs_ids,wikidata,aliases\n"


def registry(tmp_path, rows: str):
    path = tmp_path / "labels.csv"
    path.write_text(HEADER + rows, encoding="utf-8")
    return load_registry(path)


def test_dnb_label_code_is_taken_out():
    c = clean_label("Odeon (LC 0015)")
    assert (c.name, c.dnb_code, c.placeholder) == ("odeon", "LC 0015", False)


def test_discogs_disambiguator_is_dropped():
    assert clean_label("Apollo (23)").name == "apollo"


def test_quotes_and_generic_words_are_dropped():
    assert clean_label('Schallplatte "Grammophon"').name == "grammophon"
    assert clean_label("Disque Pathé").name == "pathe"
    assert clean_label("Capitol Records").name == "capitol"
    assert clean_label("Zonophone Record").name == "zonophone"


def test_case_accents_and_spacing_are_noise():
    assert clean_label("  DECCA ").name == clean_label("Decca").name == "decca"
    assert clean_label("Odéon").name == "odeon"
    assert clean_label("Ducretet-Thomson").name == clean_label("DUCRETET THOMSON").name


def test_placeholders():
    assert clean_label("ZZ [Label unbekannt] (LC 0758)").placeholder
    assert clean_label("").placeholder
    assert clean_label(None).placeholder
    assert clean_label("Not On Label").placeholder
    assert not clean_label("Odeon").placeholder


def test_spellings_of_one_label_resolve_alike():
    reg = default_registry()
    assert reg.resolve("DECCA") == reg.resolve("Decca")
    assert reg.resolve("Decca").scope.startswith("label:")


def test_unknown_label_gets_generic_scope():
    m = default_registry().resolve("Quorax")
    assert (m.label_id, m.scope) == (None, "generic:quorax")


def test_placeholder_label_gets_no_scope():
    assert default_registry().resolve("ZZ [Label unbekannt] (LC 0758)").scope is None
    assert default_registry().resolve(None).scope is None


def test_discogs_id_wins_over_a_differing_spelling(tmp_path):
    reg = registry(tmp_path, "1,Victor,,,,,,\n2,Victor Red Seal,,1,,123|456,,rca victor red seal\n")
    assert reg.resolve("Victor", discogs_id=456) == LabelMatch(2, None, 1, "label:2")
    assert reg.resolve("Victor").label_id == 1


def test_lookup_by_dnb_code_then_alias(tmp_path):
    reg = registry(tmp_path, "5,Odeon,lindstrom,,LC 0015,,,odeon records|odeon international\n")
    assert reg.resolve("Irgendwas (LC 0015)").label_id == 5
    assert reg.resolve("Odeon International").label_id == 5
    assert reg.resolve("Odéon").scope == "label:5"


def test_digest_follows_the_file(tmp_path):
    a = registry(tmp_path, "1,Victor,,,,,,\n")
    b = registry(tmp_path, "1,Victor,,,,,,victor records\n")
    assert a.digest != b.digest and len(a.digest) == 64


def test_registry_file_is_valid():
    reg = load_registry(labels.LABELS_CSV)
    assert reg.labels and all(i > 0 for i in reg.labels)
    for label in reg.labels.values():
        assert label.parent_id is None or label.parent_id in reg.labels
        assert label.family is None or label.family in KNOWN_FAMILIES
    names = [clean_label(a).name for label in reg.labels.values() for a in (label.name, *label.aliases)]
    owners = {}
    for label in reg.labels.values():
        # A name with a Discogs number ("Kristall (2)") is matched by Discogs ID only.
        for a in {c.name for x in (label.name, *label.aliases) if not (c := clean_label(x)).disambiguator}:
            assert owners.setdefault(a, label.id) == label.id, f"{a!r} on two labels"
        assert not clean_label(label.name).disambiguator or label.discogs_ids, label.name
    assert len(names) >= len(reg.labels)


def test_registry_family_agrees_with_matrix_family():
    for label in default_registry().labels.values():
        if label.family:
            assert matrix_family(label.name) == label.family, label.name


def test_discogs_disambiguated_label_is_not_merged_by_name(tmp_path):
    # Discogs numbers labels of the same name because they are different labels.
    reg = registry(tmp_path, "6,Columbia,columbia,,,777,,\n")
    assert reg.resolve("Columbia (2)").scope == "generic:columbia (2)"
    assert reg.resolve("Columbia (2)", discogs_id=777).label_id == 6
    assert reg.resolve("Apollo (23)").scope != reg.resolve("Apollo (5)").scope
    assert reg.resolve("Columbia").label_id == 6


def test_registry_label_named_with_disambiguator_matches_by_discogs_id_only(tmp_path):
    # "Bluebird (3)" in labels.csv is that Discogs label, not every "Bluebird".
    reg = registry(tmp_path, "20,Bluebird (3),,,,4242,,\n21,Vogue,,,,,,Disques Vogue (2)\n")
    assert reg.resolve("Bluebird (3)", discogs_id=4242).label_id == 20
    assert reg.resolve("Bluebird").label_id is None
    assert reg.resolve("Disques Vogue").label_id is None
    assert reg.resolve("Vogue").label_id == 21


# --- propose(): shared recordings relate groups, they never chain them -----------

def _propose_with(monkeypatch, tmp_path, spellings, pairs, discogs=None):
    from catalogue import catalog_evidence
    from catalogue.catalog_evidence import GroundTruthPair, LabelSpelling

    inventory = [LabelSpelling(src, raw, n, 0.0) for src, raw, n in spellings]
    gt = [GroundTruthPair(1, 2, "dnb", "discogs", a, b, num, num, None, None, "equal") for a, b, num in pairs]
    monkeypatch.setattr(catalog_evidence, "label_inventory", lambda conn, share: inventory)
    monkeypatch.setattr(catalog_evidence, "ground_truth_pairs", lambda conn: gt)
    monkeypatch.setattr(labels, "_discogs_ids", lambda conn: discogs or {})
    return labels.propose(None, registry(tmp_path, ""))


def test_shared_recordings_do_not_chain_sister_labels(monkeypatch, tmp_path):
    # The Gramophone Company used one number on HMV, Electrola and Grammophon: each pair
    # shares recordings, but a different label is a different disc, so the owner decides.
    proposals = _propose_with(monkeypatch, tmp_path, [
        ("dnb", "His Master's Voice (LC 0002)", 30), ("discogs", "Electrola", 20),
        ("dnb", "Grammophon (LC 0040)", 10), ("discogs", "His Master's Voice", 5)],
        [("His Master's Voice (LC 0002)", "Electrola", "DB 1"), ("Electrola", "Grammophon (LC 0040)", "EG 2")])
    by_name = {p.cleaned: p for p in proposals}
    assert set(by_name) == {"his masters voice", "electrola", "grammophon"}
    assert set(by_name["his masters voice"].raw_examples) == {"His Master's Voice (LC 0002)", "His Master's Voice"}
    assert by_name["electrola"].related == [("grammophon", 1), ("his masters voice", 1)]
    assert by_name["grammophon"].related == [("electrola", 1)]
    assert by_name["electrola"].reason == "name"


def test_placeholders_are_left_out_of_proposals(monkeypatch, tmp_path):
    proposals = _propose_with(monkeypatch, tmp_path, [
        ("dnb", "ZZ [Label unbekannt] (LC 0758)", 40), ("dnb", "Beka-Grand-Record", 9), ("discogs", "Odeon", 8)],
        [("Beka-Grand-Record", "ZZ [Label unbekannt] (LC 0758)", "B 1"), ("Odeon", "ZZ [Label unbekannt] (LC 0758)", "O 2")])
    assert {p.cleaned for p in proposals} == {"beka grand", "odeon"}
    assert all(p.related == [] for p in proposals)
