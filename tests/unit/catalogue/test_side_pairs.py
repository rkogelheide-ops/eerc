# Which title belongs to which matrix of a record with two of each (#278).

from catalogue.side_pairs import KEEP, SWAP, by_names, by_titles, name_words, surname


def test_titles_decide():
    ours = ("Conga Brava", "Ko-Ko")
    assert by_titles(ours, (["Ko-Ko"], ["Conga Brava"])) == SWAP
    assert by_titles(ours, (["Conga brava"], [])) == KEEP          # one side is enough
    assert by_titles(ours, ([], ["Conga brava"])) == SWAP
    assert by_titles(ours, ([], [])) is None
    assert by_titles(ours, (["La Cumparsita"], [])) is None


def test_the_best_of_several_titles_counts():
    ours = ("Holde Aida", "O du süßestes Mädchen")
    assert by_titles(ours, (["O soave fanciulla", "O du süssestes Mädchen"], ["Celeste Aida", "Holde Aida"])) == SWAP


def test_both_titles_on_one_matrix_decide_nothing():
    assert by_titles(("Jealous", "Yours"), (["Yours", "Jealous"], [])) is None


def test_alike_titles_are_never_swapped():
    assert by_titles(("Faust, part 1", "Faust, part 2"), (["Faust, part 2"], ["Faust, part 1"])) is None


def test_names_decide_only_without_contradiction():
    dnb = ({"edvard", "grieg"}, set())                              # matrix 38266, matrix 38843
    assert by_names(({"leschetizky"}, {"grieg"}), dnb) == SWAP
    assert by_names(({"grieg"}, {"leschetizky"}), dnb) == KEEP
    assert by_names(({"grieg"}, {"grieg"}), dnb) is None            # on both of our sides
    assert by_names(({"verdi"}, {"puccini"}), ({"verdi", "puccini"}, {"puccini", "verdi"})) is None
    assert by_names(({"gigli", "verdi"}, {"puccini"}), ({"gigli", "puccini"}, set())) is None   # mixed
    assert by_names((set(), {""}), dnb) is None                     # a name without Latin letters folds to ""


def test_names_are_compared_folded():
    assert surname("Waldteufel, Émile") == "waldteufel" and surname("Minghini-Cattaneo, Irene") == "minghini cattaneo"
    assert name_words("Königliches Opernhaus <Berlin> / Chor") == {"konigliches", "opernhaus", "berlin", "chor"}
    assert by_names(({"minghini cattaneo"}, set()), (set(), {"irene", "minghini", "cattaneo"})) == SWAP
