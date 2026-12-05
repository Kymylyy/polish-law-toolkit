"""Pairings the matcher can be sure of although the wording moved (K22.3)."""

from __future__ import annotations

from polish_law_toolkit.identity.match import CONFIDENT, SURE_PREFIX, reconcile, sure_class


def row(id, text, path="art_1", parent=None, citation="art. 1"):
    return {"id": id, "parent_id": parent, "unit_type": "article", "path": path, "citation": citation,
            "number": "1", "text": text, "intro_text": None, "heading": None, "outro_text": None}


def link_of(old_text, new_text):
    links = reconcile([row(1, old_text)], [row(2, new_text)])
    return next(l for l in links if l.how == "kept")


def test_a_provision_repealed_under_the_same_address_is_a_sure_pairing():
    link = link_of("Przepisu § 9 nie stosuje się w przypadku zasięgania opinii.", "(uchylony)")
    assert link.confident and link.note.startswith(SURE_PREFIX + "uchylenie")


def test_a_wording_that_simply_goes_on_into_the_next_is_a_sure_pairing():
    link = link_of("Podmioty powiązane:", "Podmioty powiązane: składają naczelnikowi urzędu skarbowego właściwemu według siedziby informację o transakcjach kontrolowanych oraz o wszystkich pozostałych zdarzeniach gospodarczych, wraz z dokumentacją cen transferowych sporządzoną na podstawie odrębnych przepisów.")
    assert link.confident and "rozszerzenie" in link.note


def test_a_rewritten_provision_with_no_such_shape_still_waits_for_a_person():
    link = link_of("Podstawę opodatkowania stanowi przychód odpowiadający wartości rynkowej.",
                   "Przychód, o którym mowa w ust. 1, stanowi ustalona cena sprzedaży towaru.")
    assert not link.confident and link.score < CONFIDENT


def test_another_address_is_never_made_sure_by_these_rules():
    assert sure_class(row(1, "(uchylony)", path="art_1"), row(2, "Treść.", path="art_2"), 0.4) == ""
