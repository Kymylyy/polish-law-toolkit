"""Reading the PDF a second time, with another engine, and comparing.

Every other check sets the stored provisions against the lines the importer
itself read, so a line it deleted is missing from both sides of every
comparison.  These tests take a faithful import of a real excerpt and break
the stored side the way the audit found it broken - a sentence dropped, a
note's words spliced in, a chapter heading lost - and ask whether the
independent reading sees it.
"""

import copy

import pytest

from conftest import FIXTURES
from helpers.acts import META
from polish_law_toolkit.db import Database
from polish_law_toolkit.parsing import build_tree
from polish_law_toolkit.pdf import extract_document
from polish_law_toolkit.verify import verify_text
from polish_law_toolkit.verify.independent import independent_reading

TITLE = ("Ustawa z dnia 6 listopada 2024 r. o opodatkowaniu wyrównawczym jednostek "
         "składowych grup międzynarodowych i krajowych")


@pytest.fixture(scope="module")
def excerpt(tmp_path_factory):
    """The excerpt parsed and stored as an import stores it, units read back."""
    pdf = (FIXTURES / "gloge_excerpt.pdf").read_bytes()
    doc = extract_document(pdf)
    parsed = build_tree(doc)
    with Database(tmp_path_factory.mktemp("independent") / "acts.sqlite3") as db:
        act_id = db.upsert_act(META)
        text_id = db.replace_text(
            act_id, text_type="U", text_type_label="tekst ujednolicony",
            file_name="f.pdf", source_url="", source_format="pdf",
            sha256="x" * 64, byte_size=len(pdf), page_count=doc.page_count,
            basis_note=None, stats=parsed.stats, warnings=[])
        db.insert_units(act_id, text_id, parsed.root)
        db.conn.commit()
        rows = [dict(r) for r in db.get_units(text_id)]
    footnotes = [{"number": f.number, "text": f.text} for f in doc.footnotes]
    margin = [getattr(m, "text", m) for m in doc.margin_notes]
    return pdf, doc, rows, footnotes, margin


def read(excerpt, rows=None):
    pdf, _doc, default_rows, footnotes, margin = excerpt
    return independent_reading(pdf, rows if rows is not None else default_rows,
                               footnotes=footnotes, margin_notes=margin, title=TITLE)


def unit(rows, citation):
    return next(r for r in rows if r["citation"] == citation)


def test_a_faithful_import_reads_the_same_the_second_time(excerpt):
    assert read(excerpt) == []


def test_a_sentence_missing_from_a_provision_is_found_in_the_pdf(excerpt):
    """What deleting a line as page furniture does: the words are gone from
    the provision and from every line any other check compares it with."""
    rows = copy.deepcopy(excerpt[2])
    victim = unit(rows, "art. 1 ust. 1 pkt 3")
    victim["text"] = "podatkiem."
    findings = read(excerpt, rows)
    assert [f.kind for f in findings] == ["pdf_only"]
    assert "niedostatecznie opodatkowanych" in findings[0].source_text
    assert findings[0].unit_id == victim["id"]


def test_words_the_pdf_does_not_print_are_found_in_the_program(excerpt):
    """What a margin note clustered into a body line does."""
    rows = copy.deepcopy(excerpt[2])
    victim = unit(rows, "art. 1 ust. 1 pkt 1")
    victim["text"] = "globalnym podatkiem Nowe brzmienie art. 82 wejdą wyrównawczym;"
    findings = read(excerpt, rows)
    assert [f.kind for f in findings] == ["program_only"]
    assert "Nowe brzmienie" in findings[0].stored_text
    assert findings[0].unit_id == victim["id"]


def test_a_chapter_printed_on_its_own_line_but_not_stored_is_found(excerpt):
    """The GloBE act lost three `Rozdział 2` headings this way; their titles
    were glued to the provision before, so the words themselves still aligned."""
    rows = copy.deepcopy(excerpt[2])
    chapter = next(r for r in rows if r["unit_type"] == "chapter")
    rows = [r for r in rows if r is not chapter]
    for r in rows:
        if r["parent_id"] == chapter["id"]:
            r["parent_id"] = chapter["parent_id"]
    kinds = [f.kind for f in read(excerpt, rows)]
    assert "heading_count" in kinds


def test_the_check_is_recorded_as_not_asked_without_the_file(excerpt):
    pdf, doc, rows, footnotes, margin = excerpt
    without = verify_text(doc, rows, stats={}, footnotes=footnotes, margin_notes=margin)
    check = without.get("independent_reading")
    assert check is not None and not check.applicable

    broken = copy.deepcopy(rows)
    unit(broken, "art. 1 ust. 1 pkt 3")["text"] = "podatkiem."
    report = verify_text(doc, broken, stats={}, footnotes=footnotes, margin_notes=margin,
                         pdf_bytes=pdf, title=TITLE)
    check = report.get("independent_reading")
    assert check.applicable and not check.passed
    assert any(d.kind == "pdf_only" for d in report.differences)


def test_text_the_importer_set_aside_as_front_matter_is_not_taken_on_trust(excerpt):
    """Whatever follows the act's own title is the act, whatever the importer
    decided.  Trusting its `front_matter` hid the first page of the GloBE
    act's O rendition, art. 1 included."""
    from polish_law_toolkit.diffing import SourceLine

    pdf, _doc, rows, footnotes, margin = excerpt
    kept = [r for r in rows if not r["citation"].startswith("art. 1")]
    set_aside = [SourceLine(ordinal=0, page=1, role="front_matter", kind="front_matter",
                            text="1) globalnym podatkiem wyrównawczym;")]
    findings = independent_reading(pdf, kept, footnotes=footnotes, margin_notes=margin,
                                   title=TITLE, source_lines=set_aside)
    assert any(f.kind == "pdf_only" and "globalnym podatkiem" in f.source_text
               for f in findings)


# --------------------------------------------------------------------------- #
# what PDFium reads, stated directly: the reader's quirks, one at a time
# --------------------------------------------------------------------------- #


def _article(uid, number, text):
    return {"id": uid, "parent_id": None, "unit_type": "article", "label": f"Art. {number}.",
            "number": str(number), "number_raw": str(number), "heading": None,
            "intro_text": None, "text": text, "outro_text": None, "page_from": 1,
            "citation": f"art. {number}"}


def _read_as(monkeypatch, page_text, rows):
    """`independent_reading` with PDFium's page text replaced by `page_text`."""
    from polish_law_toolkit.verify import independent
    monkeypatch.setattr(independent, "_page_texts", lambda _pdf, _pages: [(1, page_text)])
    return independent.independent_reading(b"", rows)


RATES = ("Art. 1. Stawki wynoszą miesięcznie w złotych dla usług kowalskich "
         "i ślusarskich wykonywanych w miejscowościach o liczbie mieszkańców")


def test_a_row_of_rates_in_a_table_is_compared_not_dropped_as_page_furniture(monkeypatch):
    """A line of numbers alone was dropped as page furniture on the PDF side,
    so every row of the ryczałt act's rate tables came out as 1,400 numbers
    the program has and the PDF supposedly does not - and a row the import
    lost could not have been seen at all."""
    page = RATES + "\n0 324 324 324\n1 556 556 556\n2 741 741 741\nkoniec tabeli stawek podatku"
    whole = [_article(1, 1, RATES[8:] + " 0 324 324 324 1 556 556 556 2 741 741 741 "
                                        "koniec tabeli stawek podatku")]
    assert _read_as(monkeypatch, page, whole) == []

    lost = [_article(1, 1, RATES[8:] + " 0 324 324 324 2 741 741 741 koniec tabeli stawek podatku")]
    findings = _read_as(monkeypatch, page, lost)
    assert [f.kind for f in findings] == ["pdf_only"]
    assert "556 556 556" in findings[0].source_text


def test_a_tables_column_numbering_is_not_reported_as_the_programs_own_text(monkeypatch):
    """"1 2 3" at the head of every page of a table is furniture on the PDF
    side; kept inside the stored table it is the same furniture, not text."""
    page = RATES + "\n1 2 3 4\n0 324 324 324\nkoniec tabeli stawek podatku"
    rows = [_article(1, 1, RATES[8:] + " 1 2 3 4 0 324 324 324 koniec tabeli stawek podatku")]
    assert _read_as(monkeypatch, page, rows) == []


GLYPHS = " ".join(["spółki", "których", "różnicy", "dochodów", "udziałów", "środków",
                   "przepisów", "wydatków", "kwotę równą", "spółek", "źródła przychodów",
                   "zakładów", "żłobków", "stołówek", "szkół", "bufetów", "udziałowców",
                   "akcjonariuszy", "o której mowa", "w którym", "w ciągu roku"] * 2)


def test_a_letter_the_two_readers_decode_differently_throughout_is_not_text_lost(monkeypatch):
    """One U text of the CIT act prints "ó" in a font PDFium decodes as "Û":
    3,800 findings, each the same word read twice."""
    rows = [_article(1, 1, GLYPHS)]
    page = "Art. 1. " + GLYPHS.replace("ó", "Û")
    assert _read_as(monkeypatch, page, rows) == []


def test_a_letter_the_importer_decodes_wrongly_throughout_is_reported_not_hidden(monkeypatch):
    """The mirror image (K15.1).  The 2004 VAT act (`O`) prints "ł" in a font
    pdfplumber reads as "∏": 31 stored provisions held "∏", none held "ł", and
    the map that excuses a letter PDFium decodes differently - written for the
    other direction - turned PDFium's correct "ł" into the importer's "∏" and
    let all of it pass.  Now it is one finding for the pair, not a word each."""
    rows = [_article(1, 1, GLYPHS.replace("ó", "∏"))]
    page = "Art. 1. " + GLYPHS
    findings = _read_as(monkeypatch, page, rows)
    assert [f.kind for f in findings] == ["encoding_error"]
    assert findings[0].needs_attention
    assert "„∏” zamiast „ó”" in findings[0].stored_text
    assert "plik drukuje „ó”" in findings[0].source_text


def test_a_character_both_readers_agree_on_is_not_an_encoding_error(monkeypatch):
    rows = [_article(1, 1, GLYPHS)]
    assert _read_as(monkeypatch, "Art. 1. " + GLYPHS, rows) == []


def test_a_sentence_lost_from_a_text_with_such_a_letter_is_still_found(monkeypatch):
    rows = [_article(1, 1, GLYPHS)]
    page = ("Art. 1. " + GLYPHS.replace("ó", "Û")
            + " Podatnicy są obowiązani prowadzić ewidencję środków trwałych")
    findings = _read_as(monkeypatch, page, rows)
    assert [f.kind for f in findings] == ["pdf_only"]
    assert "ewidencję" in findings[0].source_text


def test_a_word_the_ocr_layer_splits_differently_is_the_same_text(monkeypatch):
    """The 1964 KPC is a scan: PDFium reads its OCR layer as "oświadcz nie
    osoby k tóra", pdfplumber as "oświadczenie osoby która"."""
    text = ("albo twierdzi że zawarte w nim oświadczenie osoby która je podpisała "
            "od niej nie pochodzi obowiązany jest to udowodnić")
    page = ("Art. 1. albo twierdzi że zawarte w nim oświadcz nie osoby k tóra je podpisała "
            "od niej nie pochodzi obowiązany jest to udowodnić")
    assert _read_as(monkeypatch, page, [_article(1, 1, text)]) == []


def test_a_number_read_differently_is_never_the_same_text(monkeypatch):
    """One character apart, and a different provision."""
    text = "stosuje się przepisy art. 30 ust. 2 ustawy o podatku dochodowym od osób prawnych"
    page = "Art. 1. stosuje się przepisy art. 31 ust. 2 ustawy o podatku dochodowym od osób prawnych"
    kinds = sorted(f.kind for f in _read_as(monkeypatch, page, [_article(1, 1, text)]))
    assert kinds == ["pdf_only", "program_only"]


def test_a_preposition_one_reader_glues_to_the_next_word_is_the_same_text(monkeypatch):
    """pdfplumber reads the 2004 VAT act as "iinfrastrukturą", "zwyjątkiem";
    PDFium keeps the words apart."""
    text = ("roboty związane zbudownictwem mieszkaniowym iinfrastrukturą towarzyszącą "
            "zwyjątkiem lokali użytkowych realizowanych wramach budownictwa")
    page = ("Art. 1. roboty związane z budownictwem mieszkaniowym i infrastrukturą towarzyszącą "
            "z wyjątkiem lokali użytkowych realizowanych w ramach budownictwa")
    assert _read_as(monkeypatch, page, [_article(1, 1, text)]) == []


def test_a_word_lost_outright_is_not_explained_away_as_glued(monkeypatch):
    text = "roboty związane z budownictwem mieszkaniowym i towarzyszącą infrastrukturą"
    page = ("Art. 1. roboty związane z budownictwem mieszkaniowym i towarzyszącą infrastrukturą "
            "komunalną oraz drogową")
    findings = _read_as(monkeypatch, page, [_article(1, 1, text)])
    assert [f.kind for f in findings] == ["pdf_only"]
    assert "komunalną oraz drogową" in findings[0].source_text


def test_a_glued_word_is_split_keeping_the_printed_case_and_footnote_digit():
    """`_split_glued`'s fallback used to show the lower-cased comparison key
    whenever a glued word's printed and comparison forms differed in length -
    which happens for every glued word carrying a footnote-ref digit, since
    `_words` strips that digit from the key but not from what is shown. The
    split point still lines up in the printed word (the digit only ever
    trails), so splitting it directly keeps the case and the digit."""
    from polish_law_toolkit.verify.independent import _Stream, _split_glued

    stream = _Stream()
    stream.keys = ["przepisamiinfrastrukturą"]
    stream.shown = ["PrzepisamiInfrastrukturą3"]
    stream.origin = [1]
    _split_glued(stream, {"przepisami", "infrastrukturą"})
    assert stream.keys == ["przepisami", "infrastrukturą"]
    assert stream.shown == ["Przepisami", "Infrastrukturą3"]


def test_a_scan_the_two_readers_do_not_read_alike_is_reported_page_by_page(monkeypatch):
    """The 1964 KPC's OCR layer, which PDFium reads with letters missing,
    gave 3,400 findings a word each; a reviewer can look at 60 pages."""
    from polish_law_toolkit.verify import independent
    words = [f"wyraz{n}" for n in range(600)]
    stored = " ".join(words)
    # Every fifth word read with a letter gone, as PDFium reads the scan.
    printed = " ".join(w[:2] + " " + w[3:] if n % 5 == 0 else w for n, w in enumerate(words))
    pages = [(1, "Art. 1. " + printed[:len(printed) // 2]), (2, printed[len(printed) // 2:])]
    monkeypatch.setattr(independent, "_page_texts", lambda _pdf, _pages: pages)
    findings = independent.independent_reading(b"", [_article(1, 1, stored)])
    assert findings
    assert {f.kind for f in findings} == {"scan_page"}
    sides = [(f.page, bool(f.stored_text)) for f in findings]
    assert len(sides) == len(set(sides))
    assert any("więcej na tej stronie" in (f.source_text + f.stored_text) for f in findings)


def test_every_leftover_is_labelled_with_what_it_most_likely_is(monkeypatch):
    """A running head spliced into a provision, a table's rows in another
    order, a note's words found among the stored notes out of their order:
    each is still reported, under a label saying which."""
    from polish_law_toolkit.diffing import SourceLine
    from polish_law_toolkit.verify import independent
    body = ("Stawki ryczałtu wynoszą miesięcznie dla usług wymienionych w załączniku "
            "i obowiązują od początku roku podatkowego w każdej gminie")
    page = ("Art. 1. " + body + "\n0 324 555 741\n"
            "Zmiana w art. 94g wejdzie w życie z dn. 1.07.2021 r.\nkoniec przepisu o stawkach")
    stored = [_article(1, 1, body + " 4475 Dziennik Ustaw Nr 83 741 555 324 0 "
                               "koniec przepisu o stawkach")]
    monkeypatch.setattr(independent, "_page_texts", lambda _pdf, _pages: [(1, page)])
    found = independent.independent_reading(
        b"", stored, margin_notes=["Zmiana w art. 10 wejdzie w życie z dn. 1.07.2021 r.",
                                   "Zmiana w art. 94g wejdzie w życie z dn. 1.07.2021 r."])
    kinds = sorted(f.kind for f in found)
    assert "furniture_in_text" in kinds
    assert all(k in ("furniture_in_text", "table_order", "in_notes") for k in kinds), kinds


def test_a_range_the_parser_expanded_is_its_own_correction_not_text_it_made_up(monkeypatch):
    """"4l)–4o) (uchylone)" printed once is four provisions stored - already
    under "Poprawki parsera" as `range_expanded`."""
    from polish_law_toolkit.diffing import SourceLine
    rows = [_article(1, 1, "Wolne od podatku są dochody z tytułu świadczeń rodzinnych oraz")]
    for n, letter in enumerate("lmno", start=2):
        rows.append({**_article(n, 1, "(uchylone)"), "unit_type": "point", "parent_id": 1,
                     "label": None, "number": f"4{letter}", "number_raw": f"4{letter})",
                     "citation": f"art. 1 pkt 4{letter}"})
    page = ("Art. 1. Wolne od podatku są dochody z tytułu świadczeń rodzinnych oraz\n"
            "4l)–4o) (uchylone)")
    from polish_law_toolkit.verify import independent
    monkeypatch.setattr(independent, "_page_texts", lambda _pdf, _pages: [(1, page)])
    lines = [SourceLine(ordinal=1, page=1, text="4l)–4o) (uchylone)", role="marker",
                        opened_ids=(2, 3, 4, 5))]
    found = independent.independent_reading(b"", rows, source_lines=lines)
    assert found and {f.kind for f in found} == {"parser_decision"}


def test_an_explained_finding_passes_the_check_until_a_person_unticks_it(excerpt, monkeypatch):
    """Written as approved, as `replace_diffs` will store it - or the check
    would be recorded failing beside a finding shown ticked."""
    from polish_law_toolkit.diffing import Difference
    from polish_law_toolkit.verify import run
    pdf, doc, rows, footnotes, margin = excerpt
    note = Difference(rows[0]["id"], 1, "in_notes", "⟦wejdzie w życie z dn. 1.07.2021 r.⟧", "")
    monkeypatch.setattr(run, "independent_reading", lambda *_a, **_k: [note])
    ticked = verify_text(doc, rows, stats={}, footnotes=footnotes, margin_notes=margin,
                         pdf_bytes=pdf, title=TITLE).get("independent_reading")
    assert ticked.passed
    unticked = verify_text(doc, rows, stats={}, footnotes=footnotes, margin_notes=margin,
                           pdf_bytes=pdf, title=TITLE,
                           rejected={note.fingerprint}).get("independent_reading")
    assert not unticked.passed


def test_pdfium_refusing_the_file_fails_the_check_instead_of_the_whole_report(excerpt, monkeypatch):
    """`independent_reading` used to be able to take the whole `verify_text`
    call down with it - every other check in the report unrun, not just this
    one. A file PDFium cannot read is worth knowing about as a failed check,
    not a reason nothing else got checked."""
    from polish_law_toolkit.verify import run

    pdf, doc, rows, footnotes, margin = excerpt

    def refuse(*_a, **_k):
        raise ValueError("PDF contains no extractable text (is it a scan?)")

    monkeypatch.setattr(run, "independent_reading", refuse)
    report = verify_text(doc, rows, stats={}, footnotes=footnotes, margin_notes=margin,
                         pdf_bytes=pdf, title=TITLE)
    check = report.get("independent_reading")
    assert check.applicable and not check.passed
    assert "PDFium nie odczytał pliku" in check.detail
    assert "no extractable text" in check.detail
    # Everything else in the report still ran.
    assert report.get("coverage") is not None
    assert len(report.checks) > 1


def _two_articles(monkeypatch, page, stored_numbers):
    rows = [_article(i, n, GLYPHS) for i, n in enumerate(stored_numbers, start=1)]
    return _read_as(monkeypatch, page, rows)


def test_an_article_header_the_file_prints_but_the_program_lacks_is_counted_from_the_pdf(monkeypatch):
    """K9.2: the second article counter, from PDFium's own lines.  The Ordynacja
    lost `<Art. 299c.` this way, behind a bracket the importer's own recount did
    not see until K9.1 - and PDFium never knew about the importer's rules."""
    page = "Art. 1. " + GLYPHS + "\n<Art. 2. " + GLYPHS
    findings = [f for f in _two_articles(monkeypatch, page, ["1"]) if f.kind == "heading_count"]
    assert [f.source_text for f in findings] == ["art. 2"]
    assert findings[0].needs_attention


def test_an_article_stored_but_never_printed_as_a_header_is_counted_too(monkeypatch):
    """K9.4: both directions.  A header the importer invented from running text."""
    page = "Art. 1. " + GLYPHS
    findings = [f for f in _two_articles(monkeypatch, page, ["1", "7"]) if f.kind == "heading_count"]
    assert [f.stored_text for f in findings] == ["„art. 7” nie stoi w PDF-ie jako nagłówek"]


def test_a_header_with_a_letter_suffix_and_a_polish_letter_is_the_same_key(monkeypatch):
    page = "Art. 22ł. " + GLYPHS + "\nArt. 119zfma. " + GLYPHS
    assert [f for f in _two_articles(monkeypatch, page, ["22ł", "119zfma"])
            if f.kind == "heading_count"] == []


def test_a_line_set_aside_as_a_running_head_that_stands_in_the_middle_of_a_page_is_not_explained(monkeypatch):
    """K16.4: furniture is first or last on its page, so the words round it lie
    on the page before and the page after.  A line with words of its own page on
    both sides is running text the importer took for a head - the explanation
    `at_page_edge` used to give it rested on `edge_text` alone."""
    from polish_law_toolkit.diffing import SourceLine
    from polish_law_toolkit.verify import independent

    text = "podlega karze grzywny za wykroczenie skarbowe"
    page_one = "Art. 1. " + GLYPHS + " " + text + " " + GLYPHS
    monkeypatch.setattr(independent, "_page_texts", lambda _pdf, _pages: [(1, page_one)])
    set_aside = [SourceLine(ordinal=0, page=1, text=text, role="running_head", kind="header")]
    findings = independent.independent_reading(
        b"", [_article(1, 1, GLYPHS + " " + GLYPHS)], source_lines=set_aside)
    assert [f.kind for f in findings] == ["edge_in_sentence"]
    assert findings[0].needs_attention


def test_a_head_that_opens_its_page_is_still_explained_as_a_head(monkeypatch):
    from polish_law_toolkit.diffing import SourceLine
    from polish_law_toolkit.verify import independent

    head = "Rozdział podatkowy ogólny"
    pages = [(1, "Art. 1. " + GLYPHS), (2, head + " " + GLYPHS)]
    monkeypatch.setattr(independent, "_page_texts", lambda _pdf, _pages: pages)
    set_aside = [SourceLine(ordinal=0, page=2, text=head, role="running_head", kind="header")]
    findings = independent.independent_reading(
        b"", [_article(1, 1, GLYPHS + " " + GLYPHS)], source_lines=set_aside)
    assert [f.kind for f in findings] == ["at_page_edge"]


def test_words_missing_from_a_page_are_explained_by_a_note_only_when_the_note_stands_near_that_page(monkeypatch):
    """K15.3: found in a footnote on page 40, they are a coincidence, not an explanation."""
    from polish_law_toolkit.diffing import SourceLine
    from polish_law_toolkit.verify import independent
    body = ("Stawki ryczałtu wynoszą miesięcznie dla usług wymienionych w załączniku "
            "i obowiązują od początku roku podatkowego w każdej gminie")
    extra = "Zmiany rozporządzenia zostały ogłoszone w Dzienniku Urzędowym Unii Europejskiej"
    page = "Art. 1. " + body + "\n" + extra
    stored = [_article(1, 1, body)]
    monkeypatch.setattr(independent, "_page_texts", lambda _pdf, _pages: [(1, page)])
    note = [{"number": 3, "text": extra}]

    def kinds(page_of_note):
        lines = [SourceLine(ordinal=1, page=page_of_note, text=extra, role="footnote", note_number=3)]
        found = independent.independent_reading(b"", stored, footnotes=note, source_lines=lines)
        return sorted(f.kind for f in found)

    assert "in_notes" in kinds(1) or kinds(1) == []        # the note is on the page: explained
    assert "in_notes" not in kinds(40) and kinds(40)       # far away: reported, not explained


def test_text_on_a_page_that_the_importers_reader_never_saw_is_its_own_class(monkeypatch):
    """K1.3d: no rule of the importer lost it, so no other view would ever show it."""
    from polish_law_toolkit.diffing import SourceLine
    from polish_law_toolkit.verify import independent
    body = ("Stawki ryczałtu wynoszą miesięcznie dla usług wymienionych w załączniku "
            "i obowiązują od początku roku podatkowego w każdej gminie")
    unseen = "Zupełnie osobny akapit którego pdfplumber nie odczytał wcale"
    page = "Art. 1. " + body + "\n" + unseen
    stored = [_article(1, 1, body)]
    monkeypatch.setattr(independent, "_page_texts", lambda _pdf, _pages: [(1, page)])
    lines = [SourceLine(ordinal=0, page=1, text="Art. 1. " + body, role="marker", unit_id=1)]
    found = independent.independent_reading(b"", stored, source_lines=lines)
    assert "outside_reader" in {f.kind for f in found}
    # The same words present among the importer's lines (set aside, say) are not "outside".
    lines.append(SourceLine(ordinal=1, page=1, text=unseen, role="running_head"))
    again = independent.independent_reading(b"", stored, source_lines=lines)
    assert "outside_reader" not in {f.kind for f in again}


def test_gaps_close_together_in_one_provision_are_one_finding(monkeypatch):
    """K15.4: three words missing at three places of one sentence is one question, not three cards."""
    from polish_law_toolkit.verify import independent
    words = [f"słowo{n}" for n in range(40)]
    stored = " ".join(words)
    pdf = list(words)
    # Insert three extra printed words close together (PDFium reads more than we stored).
    for at in (30, 20, 10):
        pdf.insert(at, f"dodatek{at}")
    monkeypatch.setattr(independent, "_page_texts", lambda _pdf, _pages: [(1, "Art. 1. " + " ".join(pdf))])
    found = independent.independent_reading(b"", [_article(1, 1, stored)])
    # The three single-word gaps are 9 words apart: not neighbours, so still three; closer ones merge.
    closer = list(words)
    for at in (12, 10, 8):
        closer.insert(at, f"dodatek{at}")
    monkeypatch.setattr(independent, "_page_texts", lambda _pdf, _pages: [(1, "Art. 1. " + " ".join(closer))])
    merged = independent.independent_reading(b"", [_article(1, 1, stored)])
    assert len(merged) < len(found) or len(merged) == 1
