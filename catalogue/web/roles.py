"""Display labels for the role categories (the mapping lives in `catalogue.roles`)."""

# Aliased to "_" so pybabel extracts the labels.
from flask_babel import lazy_gettext as _


def category_label(category: str) -> str:
    return _LABELS.get(category, _LABELS["other"])


_LABELS = {
    "vocal": _("Vocal"),
    "instrumental": _("Instrument"),
    "conductor": _("Conductor"),
    "ensemble": _("Ensemble"),
    "accompanist": _("Accompaniment"),
    "performer": _("Performer"),
    "composer": _("Composition"),
    "lyricist": _("Lyrics"),
    "author": _("Composer / text"),
    "arranger": _("Arrangement"),
    "other": _("Other"),
}
