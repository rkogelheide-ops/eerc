import pytest

from catalogue.sides import normalise_side


@pytest.mark.parametrize("raw", ["A", "a", " a ", "1", "01", "Side 1", "seite 1", "Face 1", "face A"])
def test_side_a(raw):
    assert normalise_side(raw) == "A"


@pytest.mark.parametrize("raw", ["B", "2", "02", "side 2", "Seite 2", "face 2"])
def test_side_b(raw):
    assert normalise_side(raw) == "B"


@pytest.mark.parametrize("raw", [None, "", "C", "AA", "3", "S", "L", "AB", "II"])
def test_not_a_or_b(raw):
    assert normalise_side(raw) is None
