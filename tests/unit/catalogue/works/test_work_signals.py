# Catalogue numbers, member numbers, keys and genres read from titles (catalogue.works.signals).

from catalogue.works.signals import Signals, catalogue_conflict, contradicts, text_signals, work_signals


def test_reads_catalogue_member_key_genre():
    s = text_signals("Klaviersonate Nr. 9 E-Dur, op. 14, Nr. 1 : 3. Satz: Rondo")
    assert ("op", "14") in s.catalogue and {"9", "1"} <= s.members
    assert s.keys == {("e", True)} and s.genres == {"sonata"}


def test_english_and_german_keys_are_equal():
    assert text_signals("Concerto in E flat major").keys == text_signals("Konzert Es-Dur").keys


def test_series_number_is_no_member():
    assert text_signals("Concert for trumpet : The 1942 super rhythm-style series, no. 45").members == frozenset()


def test_symphony_movement_contradicts_piano_sonata_scherzo():
    side = text_signals("VII. [Sinfonie], C-Dur : III. Satz: Scherzo")
    assert side.members == {"7"} and side.genres == {"symphony"}
    work = work_signals(["Scherzo", "Sonaten, Klavier, D 845"], "D 845", "sonate")
    assert contradicts(side, work)


def test_beethoven_op14_contradicts_op22():
    side = text_signals("Klaviersonate Nr. 9 E-Dur, op. 14, Nr. 1 : 3. Satz: Rondo")
    work = work_signals(["Sonaten, Klavier, op. 22 (B-Dur)"], None, "sonate")
    assert contradicts(side, work)


def test_bach_g_major_contradicts_f_minor_fugue():
    assert contradicts(text_signals("Praeludium G-Dur / Fuge a-Moll"),
                       work_signals(["Fuga", "Präludium und Fuge, Orgel, BWV 534 (f-Moll)"], "BWV 534/2", "fuge"))


def test_no_signals_no_contradiction():
    assert not contradicts(text_signals("Ständchen"), work_signals(["Ständchen"], None, None))


def test_catalogue_conflict_only_within_one_system():
    assert catalogue_conflict(text_signals("BWV 696"), text_signals("BWV 697"))
    assert not catalogue_conflict(text_signals("BWV 696"), text_signals("op. 3"))


def test_key_spellings():
    assert text_signals("Sonate a-Moll").keys == {("a", False)}
    assert text_signals("Symphony in A minor").keys == {("a", False)}
    assert text_signals("Quartett B-Dur").keys == text_signals("Quartet in B flat major").keys == {("b", True)}
    assert text_signals("Quartet in B major").keys == text_signals("Quartett H-Dur").keys == {("h", True)}
    assert text_signals("Suite in F sharp minor").keys == text_signals("Suite fis-Moll").keys == {("fis", False)}


def test_catalogue_systems():
    s = text_signals("Sonate KV 331; K. 457; Hob. XVI:34; D. 845; WoO 59; HWV 56; RV 269; B. 163; S. 244; J. 277")
    assert {("kv", "331"), ("kv", "457"), ("hob", "XVI:34"), ("d", "845"), ("woo", "59"), ("hwv", "56"),
            ("rv", "269"), ("b", "163"), ("s", "244"), ("j", "277")} <= s.catalogue


def test_opus_sub_number_is_member():
    s = text_signals("Preludes, op. 64, Nr. 6")
    assert s.catalogue == {("op", "64")} and s.members == {"6"}


def test_genre_needs_a_word():
    assert text_signals("Patriotic song").genres == frozenset()
    assert text_signals("Streichquartette und Klaviertrios").genres == {"quartet", "trio"}
    assert text_signals("Missa solemnis").genres == {"mass"}


def test_merged_and_empty():
    a, b = text_signals("op. 3"), text_signals("Sonate")
    m = a.merged(b)
    assert m.catalogue == a.catalogue and m.genres == b.genres
    assert Signals.merged(text_signals(None), text_signals("")).keys == frozenset()


def test_english_key_needs_a_capital_letter_or_in():
    assert text_signals("a major role").keys == frozenset()
    assert text_signals("Symphony in a minor").keys == {("a", False)}


def test_trio_as_movement_label_is_no_genre():
    sonata = work_signals(["Sonaten, Klavier, op. 2"], None, "sonate")
    for t in ("Menuetto and Trio", "III. Menuetto und Trio", "Scherzo - Trio", "Scherzo – Trio", "Menuett, Trio"):
        assert text_signals(t).genres == frozenset(), t
    assert not contradicts(text_signals("Menuetto and Trio"), sonata)
    assert text_signals("Klaviertrio Nr. 1").genres == {"trio"}


def test_pitch_letter_d_is_no_catalogue_number():
    assert text_signals("Sonate in D 2. Satz").catalogue == frozenset()
    assert text_signals("Concerto in D 3. movement").catalogue == frozenset()
    assert text_signals("Sonate D 845").catalogue == {("d", "845")}
    assert text_signals("Sonate D. 959").catalogue == {("d", "959")}


def test_members_compare_only_within_one_numbering():
    sonata = work_signals(["Sonaten, Klavier, op. 14. Nr. 1"], None, "sonate")
    assert not contradicts(text_signals("Klaviersonate Nr. 9"), sonata)
    assert contradicts(text_signals("Humoreske, op. 101, no. 7"), work_signals(["Humoresken, op. 101. Nr. 8"], None, None))
    assert contradicts(text_signals("Sinfonie Nr. 5"), work_signals(["Sinfonie Nr. 6"], None, None))


def test_leading_zeros_are_stripped():
    assert text_signals("op. 05").catalogue == text_signals("op. 5").catalogue == {("op", "5")}


def test_take_and_catalogue_numbers_are_no_members():
    assert text_signals("Take No. 2").members == frozenset()
    assert text_signals("Cat. No. 12345").members == frozenset()
    assert text_signals("Matrix no. 77").members == frozenset()
