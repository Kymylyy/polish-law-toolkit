"""What the independent count of article headers counts and what it reports (K9.9)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from polish_law_toolkit.verify.content import _check_article_recount


def doc(*texts):
    return SimpleNamespace(lines=[SimpleNamespace(kind="body", text=t, page=1, x0=72.0, centered=False)
                                  for t in texts])


def rows(*numbers):
    return [{"unit_type": "article", "number_raw": n} for n in numbers]


@pytest.mark.parametrize("header", ["<Art. 86a. Nowy przepis.", "< Art. 86a. Nowy przepis.", "[Art. 86a. Stary przepis."])
def test_a_header_behind_a_change_bracket_is_counted_as_an_article(header):
    check = _check_article_recount(doc("Art. 1. Pierwszy.", header), rows("1"))
    assert not check.passed and check.items == ["86a"]


def test_a_header_set_after_foreign_text_on_its_line_is_still_reported():
    check = _check_article_recount(doc("Art. 1. Pierwszy.", "Zdanie konczy sie kropka.Art. 2. Drugi przepis."), rows("1"))
    assert check.items == ["2"]


def test_an_article_stored_with_no_header_in_the_file_is_not_hidden_by_the_count():
    check = _check_article_recount(doc("Art. 1. Pierwszy."), rows("1", "2"))
    # Both directions are asked: the extra stored article is the question of
    # `article_order`; here the count says only that nothing in the file is missing.
    assert check.passed


def test_a_range_header_is_one_key_on_both_sides():
    check = _check_article_recount(doc("Art. 29–36. (uchylone)"), rows("29–36"))
    assert check.passed


def test_article_defects_are_named_by_class():
    from polish_law_toolkit.verify.content import article_findings
    quote_open = "„Art. 14t. Cudzy."
    fake = SimpleNamespace(lines=[
        SimpleNamespace(kind="body", text=t, page=p, x0=72.0, centered=False, bbox_y0=0.0, bbox_y1=0.0, x1=0.0)
        for p, t in [(1, "Art. 1. Pierwszy."), (1, "Zdanie konczy sie kropka.Art. 2. Drugi."),
                     (2, "[Art. 3. Trzeci."), (2, "Art. 5. Wstawia się:"), (2, quote_open), (2, "Art. 14u. Drugi cytowany.”;"),
                     (2, "Art. 6. Szósty.")]])
    found = article_findings(fake, rows("1", "9"))
    by_kind = {}
    for d in found:
        by_kind.setdefault(d.kind, []).append(d.stored_text)
    assert any("przyklejony" in t for t in by_kind["article_missing"])
    assert any("nawiasie zmiany" in t for t in by_kind["article_missing"])
    assert by_kind["article_no_header"] == ["art. 9 jest zapisany, a w pliku nie ma jego nagłówka"]
    assert any("14u" in t for t in by_kind["article_quoted"])
