# Parsing DNB credit lines (245 $c, 500 $a) into names and roles.

import json

import pytest

from catalogue.importers.credit_text import parse_note, parse_responsibility, split_authors
from catalogue.roles import CATEGORIES, TERMS
from tests.catalogue_helpers import FIXTURES

SAMPLE = [json.loads(line) for line in
          (FIXTURES / "dnb_credit_sample.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]


def parsed(credits):
    return [(c.name_as_credited, c.role_category, c.role_term) for c in credits]


def parse(line):
    return (parse_responsibility if line["field"] == "245c" else parse_note)(line["text"])


@pytest.mark.parametrize("line", SAMPLE, ids=[f"{i + 1}:{line['idn']}" for i, line in enumerate(SAMPLE)])
def test_sample_parses_as_labelled(line):
    expected = [(c["name"], c["category"], c["term"]) for c in line["credits"]]
    credits = parse(line)
    assert parsed(credits) == expected
    assert all(c.source_text == line["text"] for c in credits)
    assert all(c.role_category in CATEGORIES for c in credits)
    assert all(c.role_term is None or c.role_term in TERMS for c in credits)


def test_responsibility_authors():
    assert parsed(parse_responsibility("Puccini - Giacosa - Illica")) == [
        ("Puccini", "author", None), ("Giacosa", "author", None), ("Illica", "author", None)]
    assert parsed(parse_responsibility("musique de P. Mascagni - paroles de Paul Milliet")) == [
        ("P. Mascagni", "composer", "composer"), ("Paul Milliet", "lyricist", "lyricist")]


def test_responsibility_keeps_role_word_and_source():
    [music, text] = parse_responsibility("Musik: Hans Meier, Text: Karl Kunz")
    assert (music.role, text.role) == ("Musik", "Text")
    assert music.source_text == "Musik: Hans Meier, Text: Karl Kunz"


@pytest.mark.parametrize("text", ["In Italian w. orch.", "Sung in original key", "Sopr. u.Ten. in ital. m. Orch."])
def test_note_attribute_only(text):
    assert parse_note(text) == []


def test_note_conductor_with_unnamed_orchestra():
    assert parsed(parse_note("Orchestra conducted by Walter Goehr")) == [("Walter Goehr", "conductor", "conductor")]


def test_note_name_with_accompaniment():
    [credit] = parse_note("Walter Goehr mit Orchester")
    assert (credit.name_as_credited, credit.role_category, credit.role_term) == ("Walter Goehr", "performer", None)
    assert credit.source_text == "Walter Goehr mit Orchester"


def test_note_named_ensemble():
    text = "Gré Brouwenstijn (sopr.). The Radio Philharmonic Orchestra (Hilversum). Cond.: Paul van Kempen"
    assert parsed(parse_note(text)) == [
        ("Gré Brouwenstijn", "vocal", "soprano"),
        ("The Radio Philharmonic Orchestra (Hilversum)", "ensemble", None),
        ("Paul van Kempen", "conductor", "conductor")]


def test_note_role_word_as_written():
    [singer, conductor] = parse_note("Beniamino Gigli, Tenor. Dir.: W. Goehr")
    assert (singer.role, conductor.role) == ("Tenor", "Dir.")


def test_year_filter_per_segment():
    assert parsed(parse_note("Gré Brouwenstijn (sopr.). Aufgenommen 1951")) == [
        ("Gré Brouwenstijn", "vocal", "soprano")]
    assert parse_note("Aufgenommen 1951") == []
    assert parse_note("Erschienen 1929") == []
    # Years inside parentheses describe the person or the instrument, not the recording.
    assert parsed(parse_note("Conchita Supervia, mezzo-soprano (1895-1936), with orchestra")) == [
        ("Conchita Supervia", "vocal", "mezzo-soprano")]


def test_unreadable_segment_kept():
    credits = parse_note("Berl. Philharm. Orchester. Conférence: Paul Nikolaus")
    unreadable = [c for c in credits if "Paul Nikolaus" in c.name_as_credited]
    assert len(unreadable) == 1
    assert unreadable[0].role_category == "performer" and unreadable[0].role_term is None


def test_split_authors():
    assert split_authors("Glazer - Alstone") == ["Glazer", "Alstone"]
    assert split_authors("Fowler-Freeman-Stone") == ["Fowler", "Freeman", "Stone"]
    assert split_authors("Seidler-Winkler") == ["Seidler-Winkler"]
    assert split_authors("Jean-Pierre Rampal & A. Seidler-Winkler") == ["Jean-Pierre Rampal", "A. Seidler-Winkler"]
    assert split_authors("Akst, Lewis and Young u. Mills") == ["Akst", "Lewis", "Young", "Mills"]


def test_trailing_role_does_not_contradict_own_role():
    text = "Kammersänger C. Richard Tauber und Dajos Béla, Violine, am Ibachflügel: Mischa Spoliansky"
    assert parsed(parse_note(text)) == [
        ("C. Richard Tauber", "vocal", "voice"), ("Dajos Béla", "instrumental", "violin"),
        ("Mischa Spoliansky", "instrumental", "piano")]


def test_own_unnamed_band_is_accompaniment():
    assert parsed(parse_note("Paul Godwin mit seinem Jazz-Symphonikern")) == [("Paul Godwin", "performer", None)]


@pytest.mark.parametrize("text", ["", ".", "()", ":", "(1900)"])
def test_no_credit_without_letters(text):
    assert parse_note(text) == [] and parse_responsibility(text) == []


def test_place_after_unnamed_orchestra_is_no_person():
    assert parse_note("Orchester, Berlin") == []
