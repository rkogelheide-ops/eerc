from catalogue.roles import CATEGORIES
from catalogue.web.roles import category_label


def test_category_label_known_for_all():
    for c in CATEGORIES:
        assert str(category_label(c))


def test_term_label_translated():
    from flask_babel import force_locale

    from catalogue.web import create_app

    from catalogue.roles import TERMS
    from catalogue.web.roles import term_label

    app = create_app({"DATABASE_URL": "postgresql://x/none_test"})
    with app.test_request_context():
        with force_locale("de"):
            assert str(term_label("tenor")) == "Tenor"
            assert str(term_label("soprano")) == "Sopran"
            assert str(term_label("double-bass")) == "Kontrabass"
        with force_locale("en"):
            assert str(term_label("double-bass")) == "Double bass"
            assert str(term_label("mezzo-soprano")) == "Mezzo-soprano"
        assert all(str(term_label(t)) for t in TERMS)
