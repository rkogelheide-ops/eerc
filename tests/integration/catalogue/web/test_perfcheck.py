"""perfcheck's cases for the heaviest person and work pages (#161)."""

from catalogue.web import perfcheck
from tests.catalogue_web_data import add_person, add_statement, add_work, link_work


def test_perfcheck_has_the_heaviest_person_and_work_pages(catalogue_db):
    verdi = add_person(catalogue_db, "Giuseppe Verdi", gnd=perfcheck.VERDI_GND)
    cajkovskij = add_person(catalogue_db, "Pëtr Ilʹič Čajkovskij", gnd=perfcheck.CAJKOVSKIJ_GND)
    donau = add_work(catalogue_db, "An der schönen, blauen Donau", gnd=perfcheck.DONAU_GND)
    _, m = add_statement(catalogue_db, external_id="a", credits=(("Verdi", "Komponist", verdi, "composer"),
                                                                 ("Tschaikowsky", "Komponist", cajkovskij, "composer")))
    link_work(catalogue_db, m, donau)
    catalogue_db.commit()
    names = [name for name, _target, _call in perfcheck._cases(catalogue_db)]
    assert f"get_person {verdi} (most credits) page 1" in names
    assert f"get_person {cajkovskij} (Čajkovskij) page 1" in names
    assert f"get_work {donau} (most links, own and derived) page 1" in names
