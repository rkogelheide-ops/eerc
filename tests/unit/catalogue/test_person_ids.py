# Authority ID helpers for persons.

from catalogue.persons import bnf_check_char, normalise_isni


def test_bnf_check_char_matches_real_arks():
    assert bnf_check_char("37898358") == "n"     # ark:/12148/cb37898358n
    assert bnf_check_char("37850073") == "z"     # ark:/12148/cb37850073z


def test_normalise_isni():
    assert normalise_isni("ISNI0000000513352029") == normalise_isni("0000 0005 1335 2029") == "0000000513352029"
