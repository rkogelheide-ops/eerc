from catalogue.roles import CATEGORIES
from catalogue.web.roles import category_label


def test_category_label_known_for_all():
    for c in CATEGORIES:
        assert str(category_label(c))
