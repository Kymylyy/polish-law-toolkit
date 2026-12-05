"""Error messages Word left in the consolidated texts - cut off, and said so.

The case behind it is DU 1997/926, art. 86a of the Ordynacja podatkowa, where
"Nie znaleziono żadnych pozycji spisu treści." is printed in front of the
article's own header, in the same line.  Everything else of the chapter then went
wrong with it, which is why two of these tests build a whole document.
"""

import re

from polish_law_toolkit.diffing import Difference, SourceLine, chapter_opening
from polish_law_toolkit.parsing.builder import build_tree
from polish_law_toolkit.pdf import artefakty, extract_document
from polish_law_toolkit.verify.content import _check_article_recount
from polish_law_toolkit.verify.repairs import parser_corrections

MESSAGE = "Nie znaleziono żadnych pozycji spisu treści."


def _tiny_pdf(lines: list[str]) -> bytes:
    """One page of Helvetica lines, flush left at 72 pt - ASCII only."""
    stream = "BT /F1 12 Tf 14 TL 72 760 Td\n" + "\n".join(
        "(" + text.replace("(", r"\(").replace(")", r"\)") + ") Tj T*" for text in lines) + "\nET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        "/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{offset:010d} 00000 n \n" for offset in offsets).encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n").encode()
    return out


def _with_ascii_message(monkeypatch, message: str) -> None:
    """The real message has letters Helvetica's plain encoding cannot carry, so a
    stand-in with the same shape is what the document under test prints."""
    monkeypatch.setattr(artefakty, "FIELD_ERRORS", (message,))
    monkeypatch.setattr(artefakty, "_FIELD_ERROR_RE", re.compile(
        r"^(?P<message>" + re.escape(message) + r")\s*(?=\S)"))


GLUED_ACT = [
    "Art. 86. Pierwszy artykul.",
    "Blad! brak spisu.Art. 86a. 1. Ilekroc w rozdziale jest mowa o:",
    "1) pierwszym;",
    "2) drugim;",
    "Art. 86b. Trzeci artykul.",
]


# ------------------------------------------------------------------ the cut


def test_a_word_field_error_in_front_of_an_article_header_is_cut_off():
    text, removed = artefakty.strip_field_error(f"{MESSAGE}Art. 86a. § 1. Ilekroć")
    assert text == "Art. 86a. § 1. Ilekroć"
    assert removed == MESSAGE


def test_the_same_words_in_the_middle_of_a_sentence_are_left_alone():
    sentence = f"Komunikat „{MESSAGE}” nie jest częścią aktu."
    assert artefakty.strip_field_error(sentence) == (sentence, None)


def test_a_line_that_is_nothing_but_the_message_is_left_for_the_usual_accounting():
    assert artefakty.strip_field_error(MESSAGE) == (MESSAGE, None)


def test_a_word_field_error_glued_before_an_article_does_not_swallow_the_article(monkeypatch):
    _with_ascii_message(monkeypatch, "Blad! brak spisu.")
    doc = extract_document(_tiny_pdf(GLUED_ACT))
    root = build_tree(doc).root
    articles = [u.number for u in root.walk() if u.unit_type == "article"]
    assert articles == ["86", "86a", "86b"]
    first = next(u for u in root.walk() if u.unit_type == "article" and u.number == "86a")
    assert [c.number for c in first.children] == ["1"]
    assert [c.number for c in first.children[0].children] == ["1", "2"]
    assert "Blad" not in " ".join(line.text for line in doc.lines)


def test_removing_a_word_field_error_is_reported_with_the_original_words(monkeypatch):
    _with_ascii_message(monkeypatch, "Blad! brak spisu.")
    doc = extract_document(_tiny_pdf(GLUED_ACT))
    ordinals = {line.ordinal: line for line in doc.lines}
    found = parser_corrections(doc, [
        SourceLine(ordinal=o, page=ln.page, text=ln.text, role="text", unit_id=1)
        for o, ln in ordinals.items()])
    assert [d.kind for d in found] == ["word_field_error"]
    assert "Blad! brak spisu." in found[0].stored_text
    assert found[0].source_text.startswith("Art. 86a.")


# ---------------------------------------------------------- the cause, asked


def _row(id_, parent, unit_type, number, citation):
    return {"id": id_, "parent_id": parent, "unit_type": unit_type, "number": number,
            "number_raw": number, "citation": citation, "page_from": 1}


def test_a_chapter_that_holds_points_instead_of_articles_is_reported():
    rows = [_row(1, None, "chapter", "11a", "rozdz. 11a"),
            _row(2, 1, "point", "1", "pkt 1"),
            _row(3, 1, "point", "2", "pkt 2")]
    found = chapter_opening(rows)
    assert [d.kind for d in found] == ["chapter_opening"]
    assert "pkt 1" in found[0].stored_text and "1 takich" in found[0].stored_text


def test_a_chapter_of_articles_is_not_reported():
    rows = [_row(1, None, "chapter", "11a", "rozdz. 11a"),
            _row(2, 1, "article", "86a", "art. 86a"),
            _row(3, 2, "point", "1", "art. 86a pkt 1"),
            _row(4, 1, "article", "86b", "art. 86b")]
    assert chapter_opening(rows) == []


def test_article_recount_names_a_header_glued_to_the_sentence_before_it():
    doc = extract_document(_tiny_pdf([
        "Art. 86. Pierwszy artykul.",
        "Zdanie konczy sie kropka.Art. 86a. 1. Ilekroc w rozdziale jest mowa o:",
    ]))
    rows = [{"unit_type": "article", "number_raw": "86"}]
    check = _check_article_recount(doc, rows)
    assert not check.passed
    assert check.items == ["86a"]
    assert "w środku wiersza" in check.detail and "kropka." in check.detail


def test_without_the_cut_the_glued_article_is_lost_and_the_recount_says_why(monkeypatch):
    """The failure the cut repairs, so the recount's independence is on record:
    with no cut the builder loses art. 86a, and the recount - which does not use
    the builder - names it, and where it stands."""
    monkeypatch.setattr(artefakty, "FIELD_ERRORS", ())
    monkeypatch.setattr(artefakty, "_FIELD_ERROR_RE", re.compile(r"(?!x)x"))
    doc = extract_document(_tiny_pdf(GLUED_ACT))
    root = build_tree(doc).root
    stored = [{"unit_type": "article", "number_raw": u.number}
              for u in root.walk() if u.unit_type == "article"]
    assert [r["number_raw"] for r in stored] == ["86", "86b"]
    check = _check_article_recount(doc, stored)
    assert check.items == ["86a"]
    assert "Blad! brak spisu." in check.detail


def test_article_headers_inside_a_quotation_are_named_and_not_counted_as_this_acts():
    from types import SimpleNamespace

    def ln(text, x0=72.0):
        return SimpleNamespace(kind="body", text=text, page=1, x0=x0, centered=False)

    doc = SimpleNamespace(lines=[
        ln("Art. 1. W ustawie wprowadza się zmiany:"),
        ln("„Art. 14t. § 1. Nowy przepis cudzej ustawy.", 90.0),
        ln("Art. 14u. Drugi.”;", 90.0),
        ln("Art. 2. Ustawa wchodzi w życie."),
    ])
    rows = [{"unit_type": "article", "number_raw": "1"},
            {"unit_type": "article", "number_raw": "2"}]
    check = _check_article_recount(doc, rows)
    assert check.passed
    assert "w cytacie" in check.detail and "14u" in check.detail


def test_a_footnote_line_standing_above_the_text_of_its_page_is_reported():
    from polish_law_toolkit.diffing import SourceLine
    from polish_law_toolkit.verify.content import _check_footnote_text

    def ln(ordinal, role, y0, text="x", note=None):
        return SourceLine(ordinal=ordinal, page=3, text=text, role=role, y0=y0, note_number=note)

    footnotes = [{"number": 1, "text": "przypis"}]
    placed = [ln(1, "text", 300.0), ln(2, "footnote", 90.0, "przypis", 1)]
    assert _check_footnote_text(footnotes, placed).passed
    above = placed + [ln(3, "footnote", 800.0, "Dziennik Ustaw", 1)]
    check = _check_footnote_text(footnotes, above)
    assert not check.passed and any("Dziennik Ustaw" in i for i in check.items)


def test_a_word_field_error_glued_after_a_paragraph_marker_is_cut_with_its_stray_bracket():
    text, removed = artefakty.strip_field_error(
        "§ 1a." + MESSAGE + ") Skazując sprawcę, który popełnił przestępstwo o")
    assert text == "§ 1a. Skazując sprawcę, który popełnił przestępstwo o"
    assert removed == MESSAGE


def test_a_bracket_the_act_itself_opened_is_not_cut_with_a_mid_line_field_error():
    text, _removed = artefakty.strip_field_error("pkt 2 (zwane dalej:" + MESSAGE + ") dalej")
    assert text == "pkt 2 (zwane dalej: ) dalej"
