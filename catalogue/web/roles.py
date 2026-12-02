"""Display labels for the role categories (the mapping lives in `catalogue.roles`)."""

# Aliased to "_" so pybabel extracts the labels.
from flask_babel import lazy_gettext as _


def category_label(category: str) -> str:
    return _LABELS.get(category, _LABELS["other"])


def term_label(term: str) -> str:
    """Label of a role term (a key of `_TERM_LABELS`); an unknown term is shown as written."""
    return _TERM_LABELS.get(term) or term.replace("-", " ").capitalize()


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


_TERM_LABELS = {
    "soprano": _("Soprano"),
    "mezzo-soprano": _("Mezzo-soprano"),
    "contralto": _("Contralto"),
    "countertenor": _("Countertenor"),
    "tenor": _("Tenor"),
    "baritone": _("Baritone"),
    "bass-baritone": _("Bass-baritone"),
    "bass": _("Bass"),
    "voice": _("Voice"),
    "piano": _("Piano"),
    "violin": _("Violin"),
    "viola": _("Viola"),
    "cello": _("Cello"),
    "double-bass": _("Double bass"),
    "flute": _("Flute"),
    "clarinet": _("Clarinet"),
    "oboe": _("Oboe"),
    "trumpet": _("Trumpet"),
    "trombone": _("Trombone"),
    "horn": _("Horn"),
    "saxophone": _("Saxophone"),
    "guitar": _("Guitar"),
    "banjo": _("Banjo"),
    "harp": _("Harp"),
    "organ": _("Organ"),
    "accordion": _("Accordion"),
    "bandoneon": _("Bandoneon"),
    "percussion": _("Percussion"),
    "drums": _("Drums"),
    "xylophone": _("Xylophone"),
    "conductor": _("Conductor"),
    "composer": _("Composer"),
    "lyricist": _("Lyricist"),
    "arranger": _("Arranger"),
}
