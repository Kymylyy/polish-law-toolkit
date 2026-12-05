"""The offline export: Tekst, Kontrola, and the plain <ul><li> rendering."""

import re
import zipfile

import pytest

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.web import export as export_mod
from polish_law_toolkit.web.export import export_act, render_plain_html, zip_export
from helpers.acts import store


@pytest.fixture(autouse=True)
def no_network_download(monkeypatch):
    """`export_act` fetches the source PDF too; keep that off the network."""
    monkeypatch.setattr(export_mod.EliClient, "download", lambda self, act, rend: (b"%PDF", None))


@pytest.fixture
def settings(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        store(db)
    return settings


def test_export_writes_plain_html_alongside_the_usual_pages(settings, tmp_path):
    out_dir = export_act(settings, "DU/1992/86", tmp_path / "out")
    plain = (out_dir / "plain.html").read_text(encoding="utf-8")

    assert plain.startswith("<!doctype html>")
    assert '<ul><li data-name="art. 1">Art. 1.' in plain
    assert "Ustawa reguluje opodatkowanie dochodów osób prawnych." in plain
    # a punkt nested under the ustęp it belongs to, not flattened alongside it
    assert '<li data-name="pkt 1">1) dochody z gospodarki leśnej;</li>' in plain
    # the lettered sub-points of "2) dochody rolnicze:" nest one level deeper still
    assert plain.index("2) dochody rolnicze:") < plain.index("a) z uprawy zbóż,")


def test_plain_html_is_well_nested_ul_li(settings, tmp_path):
    """Every open tag this renderer writes is one this renderer also closes."""
    out_dir = export_act(settings, "DU/1992/86", tmp_path / "out")
    plain = (out_dir / "plain.html").read_text(encoding="utf-8")

    assert plain.count("<ul>") == plain.count("</ul>")
    assert len(re.findall(r"<li[ >]", plain)) == plain.count("</li>")


def test_plain_html_escapes_provision_text(settings, tmp_path):
    """A provision containing `<`/`&` must not reopen a tag in the output."""
    with Database(settings.database_url) as db:
        db.conn.execute(
            "UPDATE units SET text = %s WHERE path = 'art_1'",
            ("Stawka wynosi < 5% & > 0%",),
        )
        db.conn.commit()

    out_dir = export_act(settings, "DU/1992/86", tmp_path / "out")
    plain = (out_dir / "plain.html").read_text(encoding="utf-8")
    assert "Stawka wynosi &lt; 5% &amp; &gt; 0%" in plain
    assert "< 5%" not in plain


def test_zip_export_bundles_plain_html(settings, tmp_path):
    out_dir = export_act(settings, "DU/1992/86", tmp_path / "out")
    archive = zip_export(out_dir)

    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
        assert "plain.html" in names
        assert "index.html" in names and "kontrola.html" in names


def test_render_plain_html_marks_up_a_derived_version_too(settings):
    """The plain export does not need a PDF - `render_plain_html` runs on the
    tree alone, so a version that has none (see `export_act`'s own guard)
    still gets a plain.html."""
    from polish_law_toolkit.web.app import nest

    with Database(settings.database_url) as db:
        act = db.get_act("DU/1992/86")
        text = db.primary_text(act["id"])
        roots = nest(db.get_units(text["id"]))

    html = render_plain_html(act, roots)
    assert html.startswith("<!doctype html>")
    assert '<ul><li data-name="art. 1">Art. 1.' in html


def test_an_interlude_is_exported_as_a_li_flagged_data_no_marker_with_no_leading_space():
    """A wrzutka carries its own dash and has no marker, so the list item says
    so and starts straight at the text - it used to read `<li> – zwane...`."""
    from polish_law_toolkit.web.export.single import _render_plain_node

    class Node(dict):
        children: list = []

    def node(unit_type, **fields):
        base = {"unit_type": unit_type, "number": "1", "label": None, "heading": None,
                "intro_text": None, "text": None, "outro_text": None}
        return Node({**base, **fields})

    ust = node("section", number="2", intro_text="Środki trwałe:")
    ust.children = [
        node("point", number="3", text="budynki;"),
        node("interlude", text="– zwane także środkami trwałymi;"),
        node("point", number="4", text="lokale;"),
    ]
    html = _render_plain_node(ust)
    assert "<li data-no-marker>– zwane także środkami trwałymi;</li>" in html
    assert "<li> " not in html
    assert '<li data-name="pkt 4">4) lokale;</li>' in html


def test_the_single_version_export_really_carries_no_script(settings, tmp_path):
    """What `export.py`, `web/app.py` and `base.html` all say it carries.

    `kontrola.html` opened a `<script>` inside its content block, outside every
    `export_mode` guard, so the claim was false on the one page most likely to
    be handed to somebody outside the building - and the existing test asked
    only about the text page, which never had one.
    """
    out_dir = export_act(settings, "DU/1992/86", tmp_path / "out")
    for name in ("index.html", "kontrola.html", "plain.html"):
        assert "<script" not in (out_dir / name).read_text(encoding="utf-8"), name


# ------------------------------------------- the kontrola as pages, opened from disk


@pytest.fixture
def settings_with_diffs(tmp_path):
    """The act with source lines and two differences on one provision, so the
    kontrola has something to link to and `/roznice` has cards to write."""
    from polish_law_toolkit.diffing import Difference
    from polish_law_toolkit.verify import Check, Report

    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        store(db, source_lines=True)
        act = db.get_act("DU/1992/86")
        text = db.primary_text(act["id"])
        unit = db.get_unit_by_path(text["id"], "art_1/ust_2/pkt_1")
        db.replace_diffs(act["id"], text["id"], [
            Difference(unit["id"], 3, "hyphenation", "gospodar- ki", "gospodarki"),
            Difference(unit["id"], 3, "unexplained", "zdanie z PDF", ""),
        ])
        db.replace_checks(act["id"], text["id"], Report(checks=[
            Check("line_order", "Kolejność i kompletność", True, "sekwencja odtworzona"),
        ]))
        db.conn.commit()
    return settings


def _html_files(out_dir):
    return sorted(out_dir.rglob("*.html"))


def _addresses(html):
    import re

    return re.findall(r'(?:href|src|action)="([^"]*)"', html)


def test_the_kontrola_summary_carries_no_cards_and_the_differences_are_files_of_their_own(
        settings_with_diffs, tmp_path):
    out_dir = export_act(settings_with_diffs, "DU/1992/86", tmp_path / "out")

    assert 'class="card' not in (out_dir / "kontrola.html").read_text(encoding="utf-8")
    differences = out_dir / "kontrola" / "roznice.html"
    assert differences.exists()
    assert "gospodar- ki" in differences.read_text(encoding="utf-8")
    # a filter is a file whose name carries the filter, not a query
    assert any(p.name.startswith("roznice--karta-") for p in (out_dir / "kontrola").iterdir())


def test_every_link_and_source_of_every_exported_page_is_a_relative_file_that_exists(
        settings_with_diffs, tmp_path):
    out_dir = export_act(settings_with_diffs, "DU/1992/86", tmp_path / "out")

    pages = _html_files(out_dir)
    assert len(pages) > 4
    for page in pages:
        html = page.read_text(encoding="utf-8")
        assert "<script" not in html and "<form" not in html, page.name
        for address in _addresses(html):
            where = f"{page.relative_to(out_dir)}: {address!r}"
            assert not address.startswith(("/", "http:", "https:", "//")), where
            if address.startswith(("#", "data:")):
                continue
            assert "?" not in address, where
            assert (page.parent / address.split("#")[0]).resolve().is_file(), where


def test_a_page_in_the_subdirectory_links_up_to_the_text_the_pdf_and_the_summary(
        settings_with_diffs, tmp_path):
    out_dir = export_act(settings_with_diffs, "DU/1992/86", tmp_path / "out")
    addresses = _addresses((out_dir / "kontrola" / "roznice.html").read_text(encoding="utf-8"))

    assert "../index.html" in addresses
    assert "../kontrola.html" in addresses
    assert any(a.startswith("../index.html#art_1") for a in addresses)
    assert any(a.startswith("../act.pdf#page=") for a in addresses)


def test_the_bar_of_a_page_of_the_kontrola_offers_only_the_pages_that_were_written(
        settings_with_diffs, tmp_path):
    import re

    out_dir = export_act(settings_with_diffs, "DU/1992/86", tmp_path / "out")
    html = (out_dir / "kontrola" / "roznice.html").read_text(encoding="utf-8")
    bar = re.search(r'<div class="bar sub">.*?</nav>', html, flags=re.S).group(0)
    tabs = re.findall(r'<a href="([^"]*)"', bar)

    assert "../kontrola.html" in tabs and "roznice.html" in tabs
    assert all((out_dir / "kontrola" / t).resolve().is_file() for t in tabs)


def test_a_link_to_a_page_of_the_server_with_no_file_loses_its_address_and_keeps_its_words(
        settings_with_diffs, tmp_path):
    out_dir = export_act(settings_with_diffs, "DU/1992/86", tmp_path / "out")
    html = (out_dir / "kontrola.html").read_text(encoding="utf-8")

    # the glossary is not exported: the label is text with its explanation on hover
    assert 'href="/objasnienia' not in html
    assert "Kolejność i kompletność" in html


def test_the_exported_directory_works_when_moved_somewhere_else(settings_with_diffs, tmp_path):
    import shutil

    out_dir = export_act(settings_with_diffs, "DU/1992/86", tmp_path / "out")
    moved = tmp_path / "elsewhere" / "kopia"
    shutil.copytree(out_dir, moved)
    shutil.rmtree(out_dir)

    for page in _html_files(moved):
        for address in _addresses(page.read_text(encoding="utf-8")):
            if address.startswith(("#", "data:")):
                continue
            assert (page.parent / address.split("#")[0]).resolve().is_file(), (page.name, address)


def test_the_zip_of_an_export_holds_the_subdirectory_of_the_kontrola(settings_with_diffs, tmp_path):
    archive = zip_export(export_act(settings_with_diffs, "DU/1992/86", tmp_path / "out"))

    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
    assert "kontrola.html" in names and "kontrola/roznice.html" in names


def test_the_same_page_gets_the_same_file_name_whatever_order_its_query_is_in():
    from polish_law_toolkit.web.export.single import _local_name, _page_key

    one = _page_key("roznice", "?kind=poprawki&amp;karta=uwaga&amp;strona=3&amp;na=2020-01-01")
    two = _page_key("roznice", "?karta=uwaga&kind=poprawki&wydanie=ujednolicony")
    assert one == two
    assert _local_name(*one) == "roznice--karta-uwaga--kind-poprawki.html"
    assert _local_name(*_page_key("strona/12", "")) == "strona-12.html"
    # an old address of the list is the list
    assert _page_key("kontrola", "?kind=x")[0] == "roznice"


def test_the_export_carries_the_pdf_with_a_box_on_every_omitted_line_and_links_to_it(
        settings, tmp_path, monkeypatch):
    """The link „pominięte” of the exported kontrola opened the plain PDF, so no
    export showed which lines the import had set aside."""
    from pathlib import Path

    from pypdf import PdfReader
    from polish_law_toolkit.eli_client import EliClient
    import io
    from test_pdf_highlight import PDF

    with Database(settings.database_url) as db:
        act = db.get_act("DU/1992/86")
        text = db.primary_text(act["id"])
        db.conn.execute(
            "INSERT INTO source_lines (act_id, text_id, ordinal, page, kind, text, role, "
            "set_aside_by, bbox_x0, bbox_y0, bbox_x1, bbox_y1) VALUES (%s, %s, 900, 1, 'body', "
            "'Poz. 86', 'running_head', 'running_head', 40, 800, 200, 812)",
            (act["id"], text["id"]))
        db.conn.commit()
    monkeypatch.setattr(EliClient, "cached", lambda self, act, rendition: (PDF, Path("x.pdf")))
    monkeypatch.setattr(export_mod.EliClient, "download", lambda self, act, rend: (PDF, None))

    out_dir = export_act(settings, "DU/1992/86", tmp_path / "out")

    marked = out_dir / "act-pominiete.pdf"
    assert marked.is_file()
    page = PdfReader(io.BytesIO(marked.read_bytes())).pages[0]
    assert [a for a in (x.get_object() for x in page.get("/Annots", []))
            if a.get("/Subtype") == "/Square"]
    assert not [a for a in (x.get_object() for x in PdfReader(
        io.BytesIO((out_dir / "act.pdf").read_bytes())).pages[0].get("/Annots", []))
        if a.get("/Subtype") == "/Square"]
    assert any(a.startswith("../act-pominiete.pdf") for a in _addresses(
        (out_dir / "kontrola" / "pominiete.html").read_text(encoding="utf-8")))


def test_without_a_saved_pdf_the_link_to_the_marked_one_says_there_is_no_pdf(
        settings_with_diffs, tmp_path):
    """No file on disk, so no marked PDF: the link keeps its words, loses its
    address and says „brak PDF” rather than opening the plain PDF."""
    out_dir = export_act(settings_with_diffs, "DU/1992/86", tmp_path / "out")

    assert not (out_dir / "act-pominiete.pdf").exists()
    html = (out_dir / "kontrola" / "pominiete.html").read_text(encoding="utf-8")
    assert "(brak PDF)" in html
    assert "act-pominiete.pdf" not in html


def _changed_text(settings):
    """art. 138 of the KKS in miniature: a paragraph rewritten from 26.12.2026, with points."""
    from helpers.acts import store
    from conftest import line

    lines = [
        line(97.0, "Art. 1. [1. Stawka wynosi 20%.]"),
        line(97.0, "<1. Stawka wynosi:"),
        line(97.0, "1) 19% od dochodu;"),
        line(97.0, "2) 21% od przychodu.>"),
        line(97.0, "2. Ustęp drugi: [stary zwrot zdania] <nowy zwrot zdania> i dalej."),
    ]
    notes = [
        "Nowe brzmienie ust. 1 w art. 1 wejdzie w życie z dn. 26.12.2026 r. (Dz. U. z 2026 r. poz. 846).",
        "Nowe brzmienie zdania pierwszego w ust. 2 w art. 1 wejdzie w życie z dn. 26.12.2026 r. (Dz. U. z 2026 r. poz. 846).",
    ]
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db, lines=lines)
        db.insert_margin_notes(act_id, text_id, notes)
        db.conn.commit()
        return db.get_act("DU/1992/86"), nest_units(db, text_id), db.get_margin_notes(text_id)


def nest_units(db, text_id):
    from polish_law_toolkit.web.rendering import nest
    return nest(db.get_units(text_id))


def test_a_change_is_carried_in_the_plain_html_by_styles_an_editor_keeps(settings):
    """Brackets stay in the words; the old wording is struck through, the new one bold, and an italic note says from when."""
    act, roots, notes = _changed_text(settings)
    html = render_plain_html(act, roots, notes)
    assert "<s>[Stawka wynosi 20%.]</s>" in html
    assert "<strong>&lt;" in html
    assert "<em>(zmiana od 26.12.2026 r. (Dz. U. 2026 poz. 846): nowe brzmienie ust. 1 w art. 1)</em>" in html
    assert "<s>[stary zwrot zdania]</s> <strong>&lt;nowy zwrot zdania&gt;</strong>" in html
    for tag in ("<ins", "<del", "class=", "data-od"):
        assert tag not in html


def test_the_wording_to_come_follows_the_provision_and_the_note_comes_last_all_in_one_item(settings):
    """One `<li>` for ust. 1: the wording in force, then the new one with a line to each point, then "(zmiana od …)"."""
    act, roots, notes = _changed_text(settings)
    html = render_plain_html(act, roots, notes)
    nbsp = "\u00a0" * 4
    assert ('<li data-name="ust. 1">1. <s>[Stawka wynosi 20%.]</s>'
            "<p><strong>&lt;Stawka wynosi:</strong>"
            f"<br>{nbsp}1) <strong>19% od dochodu;</strong>"
            f"<br>{nbsp}2) <strong>21% od przychodu.&gt;</strong> "
            "<em>(zmiana od 26.12.2026 r. (Dz. U. 2026 poz. 846): nowe brzmienie ust. 1 w art. 1)</em></p></li>") in html
    assert html.count('data-name="ust. 1"') == 1
    # The points of the wording to come are lines of the note, not units of the act.
    assert 'data-name="pkt 1"' not in html


def test_the_wording_to_come_does_not_repeat_the_number_of_the_provision(settings):
    act, roots, notes = _changed_text(settings)
    html = render_plain_html(act, roots, notes)
    assert html.count("1. <") == 1
    assert "1. <strong>&lt;" not in html


def test_a_point_replaced_by_one_sentence_stays_one_line_of_one_item(settings):
    """art. 4 pkt 2 of the bank-tax act: "2) [old;] <new;> (zmiana od …)" in a single `<li>`."""
    from helpers.acts import store
    from conftest import line

    lines = [
        line(97.0, "Art. 4. Podatnikami podatku są:"),
        line(97.0, "1) banki krajowe;"),
        line(97.0, "[2) oddziały banków zagranicznych;]"),
        line(97.0, "<2) oddziały z państw trzecich;>"),
        line(97.0, "3) oddziały instytucji kredytowych."),
    ]
    note = "Nowe brzmienie pkt 2 w art. 4 wejdzie w życie z dn. 11.01.2027 r. (Dz. U. z 2026 r. poz. 1206)."
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db, lines=lines)
        db.insert_margin_notes(act_id, text_id, [note])
        db.conn.commit()
        html = render_plain_html(db.get_act("DU/1992/86"), nest_units(db, text_id),
                                 db.get_margin_notes(text_id))

    assert ('<li data-name="pkt 2">2) <s>[oddziały banków zagranicznych;]</s> '
            "<strong>&lt;oddziały z państw trzecich;&gt;</strong> "
            "<em>(zmiana od 11.01.2027 r. (Dz. U. 2026 poz. 1206): nowe brzmienie pkt 2 w art. 4)</em></li>"
            '<li data-name="pkt 3">') in html
    assert html.count('data-name="pkt 2"') == 1
    assert "<p>" not in html


def test_words_changed_inside_a_provision_are_followed_by_the_note_not_preceded_by_it(settings):
    act, roots, notes = _changed_text(settings)
    html = render_plain_html(act, roots, notes)
    assert ("i dalej. <em>(zmiana od 26.12.2026 r. (Dz. U. 2026 poz. 846): "
            "nowe brzmienie zdania pierwszego w ust. 2 w art. 1)</em></li>") in html


def test_the_points_under_a_changed_paragraph_do_not_repeat_its_line(settings):
    act, roots, notes = _changed_text(settings)
    html = render_plain_html(act, roots, notes)
    assert html.count("nowe brzmienie ust. 1 w art. 1") == 1
    assert "nota nieodczytana" not in html


def test_a_change_without_a_readable_note_says_so_in_the_plain_html(settings):
    act, roots, _ = _changed_text(settings)
    assert "<em>(zmiana: nota nieodczytana)</em>" in render_plain_html(act, roots, [])


def test_an_article_of_changes_is_one_paragraph_with_a_line_to_each_unit_not_nested_lists(settings):
    from helpers.acts import store
    from conftest import line

    lines = [
        line(97, "Art. 145. W ustawie z dnia 9 marca 2017 r. wprowadza się następujące zmiany:"),
        line(71, "1) w art. 75t w ust. 4 pkt 3 otrzymuje brzmienie: „3) adres elektroniczny;”;"),
        line(71, "2) w art. 75u w ust. 3:"),
        line(97, "a) w pkt 1 lit. c otrzymuje brzmienie: „c) adres elektroniczny,”,"),
        line(97, "b) w pkt 2 w lit. g dodaje się wyrazy."),
        line(97, "Art. 146. Ustawa wchodzi w życie z dniem ogłoszenia."),
    ]
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db, lines=lines)
        act = db.get_act("DU/1992/86")
        roots = nest_units(db, text_id)
    html = render_plain_html(act, roots)
    changes = html[html.index("Art. 145."):html.index("Art. 146.")]
    assert "<ul>" not in changes
    assert changes.count("<br>") == 4
    assert ("<br>" + "\u00a0" * 4 + "2) w art. 75u w ust. 3:<br>" + "\u00a0" * 8 + "a) w pkt 1 lit. c") in changes
    # an ordinary article keeps its list
    assert '<li data-name="art. 146">Art. 146.' in html


def _formula_node(text, blocks, *, bracket=None, unit_type="section"):
    class Node(dict):
        children: list = []

    return Node({"unit_type": unit_type, "number": "1", "label": None, "heading": None,
                 "intro_text": None, "text": text, "outro_text": None,
                 "blocks": blocks, "bracket": bracket})


def test_a_fraction_is_exported_as_the_inline_node_of_the_tiptap_mathematics_extension():
    """The editor reads `span[data-type="inline-math"]` and its `data-latex`; the
    words of the formula are prose, so they go through `\\text{}` and only the
    operators between them are math.  The closing full stop is the sentence's."""
    import json

    from polish_law_toolkit.web.export.single import _render_plain_node

    blocks = json.dumps([{
        "kind": "fraction",
        "parts": ["suma podatków", "dochód netto", "∙100 %."],
        "text": "(suma podatków) / (dochód netto)∙100 %.",
    }])
    html = _render_plain_node(_formula_node(
        "Wskaźnik oblicza się według wzoru: (suma podatków) / (dochód netto)∙100 %.", blocks))
    assert ('<span data-type="inline-math" data-latex="\\displaystyle '
            '\\frac{\\text{suma podatków}}{\\text{dochód netto}} \\cdot 100 \\%">'
            '(suma podatków) / (dochód netto)∙100 %</span>.</li>') in html
    assert html.startswith('<li data-name="ust. 1">1. Wskaźnik oblicza się według wzoru: <span ')


def test_a_stacked_formula_becomes_one_gathered_block_of_its_lines():
    import json

    from polish_law_toolkit.web.export.single import _render_plain_node

    blocks = json.dumps([{
        "kind": "stacked", "parts": ["(a∙b)+", "c,"], "text": "(a∙b)+ c,"}])
    html = _render_plain_node(_formula_node("według wzoru: (a∙b)+ c,", blocks))
    assert 'data-latex="\\begin{gathered} ( a \\cdot b ) + \\\\ c \\end{gathered}"' in html
    assert html.endswith("</span>,</li>")


def test_a_stacked_fraction_inside_an_equation_is_typeset_as_one_formula():
    """The excise act prints `Z = [K% - 3% over K%] x (S - 0,5 x W) x E x 0,85` as
    three lines with no bar.  The fraction belongs right after the equals sign,
    the printed `x` is a times sign, and 0,5 keeps its decimal comma."""
    from polish_law_toolkit.web.formulas import formula_latex

    made = formula_latex({"kind": "stacked", "parts": [
        "K % − 3 %", "Z = x ( S − 0,5 x W ) x E x 0,85", "K %."]})
    assert made == (
        "\\displaystyle Z = \\frac{K \\% - 3 \\%}{K \\%} \\cdot ( S - 0{,}5 \\cdot W )"
        " \\cdot E \\cdot 0{,}85", ".")


def test_the_excise_formula_found_by_its_bar_reaches_plain_html_in_the_order_of_the_formula():
    """The reader (`pdf.blocks`) finds the bar of the excise act's formula and hands on what
    stood before it, the numerator, the denominator and what stood after, so the
    node's text for a reader without the extension is the formula itself."""
    import json

    from polish_law_toolkit.web.export.single import _render_plain_node

    linear = "Z= (K %−3 %) / (K %) x (S−0,5 x W) x E x 0,85"
    blocks = json.dumps([{"kind": "equation_fraction", "text": linear, "parts": [
        "Z=", "K %−3 %", "K %", "x (S−0,5 x W) x E x 0,85"]}])
    html = _render_plain_node(_formula_node("Wzór: " + linear, blocks))
    assert ('<span data-type="inline-math" data-latex="\\displaystyle Z = '
            '\\frac{K \\% - 3 \\%}{K \\%} \\cdot ( S - 0{,}5 \\cdot W ) \\cdot E \\cdot 0{,}85">'
            'Z= (K %−3 %) / (K %) x (S−0,5 x W) x E x 0,85</span></li>') in html


def test_an_index_in_a_change_note_is_set_as_a_superscript_like_every_other_index():
    """The note of a change is printed as the act has it, so its index is `300[32]`.  Left
    as it was it reached the page as those brackets, while every index of the text is a
    `<sup>`: the note is set the same way (`_change_in_parentheses`)."""
    from polish_law_toolkit.text import superscripts_as_sup
    from polish_law_toolkit.web.export.single import _render_plain_node

    class Node(dict):
        children: list = []

    node = Node({"unit_type": "paragraph", "number": "1", "label": None, "heading": None,
                 "intro_text": None, "text": "Tekst.", "outro_text": None, "blocks": None,
                 "bracket": "wejdzie_w_zycie", "citation": "art. 300[32] § 1", "id": 1,
                 "parent_id": None})
    notes = {"art. 300[32] § 1": (
        "Dodany § 1[1] w art. 300[32] wejdzie w życie z dn. 18.02.2027 r. "
        "(Dz. U. z 2026 r. poz. 176).")}
    html = _render_plain_node(node, notes, {"lines": set(), "brackets": set()})
    assert "[32]" not in html and "[1]" not in html
    assert "300³²" in html
    assert "300<sup>32</sup>" in superscripts_as_sup(html)


def test_the_entries_of_a_formula_legend_are_lines_of_their_own_in_plain_html():
    """In HTML the entries of the legend would run together in one paragraph again; the
    block the reader kept for them (`parsing.builder._legend_block`) sets each on a line."""
    import json

    from polish_law_toolkit.web.export.single import _render_plain_node

    entries = ["Z – kwotę,", "K – udział."]
    blocks = json.dumps([{"kind": "legend", "parts": entries, "text": " ".join(entries)}])
    html = _render_plain_node(_formula_node("oznaczają: Z – kwotę, K – udział.", blocks))
    assert "oznaczają: <br>Z – kwotę,<br>K – udział.</li>" in html


def test_newlines_outside_a_formula_legend_are_left_as_they_were_in_plain_html():
    """Quoted wording and annex lines keep their newlines in the text; the export turns none
    of them into `<br>` - only the legend of a formula is laid out."""
    from polish_law_toolkit.web.export.single import _render_plain_node

    html = _render_plain_node(_formula_node("„pierwszy wiersz\ndrugi wiersz”.", None))
    assert "<br>" not in html and "pierwszy wiersz\ndrugi wiersz" in html


def test_the_visible_text_of_an_equation_over_three_lines_reads_in_the_order_of_the_formula():
    """Without the extension the span's content is all there is to read.  It was the lines
    in the order the PDF set them - numerator, the line with the sign, denominator -
    "K % − 3 % Z = x (...) K %", which is no formula at all."""
    import json

    from polish_law_toolkit.web.export.single import _render_plain_node

    linear = "WB × SP KP = 100 + SP."
    blocks = json.dumps([{"kind": "stacked", "text": linear, "parts": [
        "WB × SP", "KP =", "100 + SP."]}])
    html = _render_plain_node(_formula_node("Wzór: " + linear, blocks))
    assert ">KP = (WB × SP) / (100 + SP)</span>." in html
    assert "WB × SP KP" not in html


def test_the_excise_formula_reaches_plain_html_as_the_editors_inline_math_node():
    """What the editor that consumes the plain HTML receives: the node the Mathematics extension reads, with
    the equation as one LaTeX string and the sentence's full stop outside it."""
    import json

    from polish_law_toolkit.web.export.single import _render_plain_node

    linear = "K % − 3 % Z = x ( S − 0,5 x W ) x E x 0,85 K %."
    blocks = json.dumps([{"kind": "stacked", "text": linear, "parts": [
        "K % − 3 %", "Z = x ( S − 0,5 x W ) x E x 0,85", "K %."]}])
    html = _render_plain_node(_formula_node("Kwotę oblicza się według wzoru: " + linear, blocks))
    assert ('<span data-type="inline-math" data-latex="\\displaystyle Z = '
            '\\frac{K \\% - 3 \\%}{K \\%} \\cdot ( S - 0{,}5 \\cdot W ) \\cdot E \\cdot 0{,}85">'
            'Z = (K % − 3 %) / (K %) x ( S − 0,5 x W ) x E x 0,85</span>.</li>') in html
    assert "gathered" not in html


def test_a_lone_x_with_no_operand_before_it_stays_the_letter():
    from polish_law_toolkit.web.formulas import linear_to_latex

    assert linear_to_latex("x + y") == "x + y"
    assert linear_to_latex("a x b") == "a \\cdot b"


def test_the_asterisk_between_two_factors_is_a_times_sign_and_not_part_of_a_word():
    """The PIT act's IP Box index, art. 24d ust. 4, is `(a+b)∗1,3` over `a+b+c+d` in
    CambriaMath.  The asterisk was no operator, so `∗1,3` went into `\\text{}` and the
    factor 1,3 was set as a word."""
    from polish_law_toolkit.web.formulas import linear_to_latex

    assert linear_to_latex("(a+b)∗1,3") == "( a + b ) \\ast 1{,}3"
    assert linear_to_latex("(a+b) * 1,3") == "( a + b ) \\ast 1{,}3"


def test_symbols_set_in_mathematical_letters_are_drawn_as_plain_italic_names():
    """The VAT act sets `KP = (WB × SP) / (100 + SP)` in the italic letters of the
    Mathematical Alphanumeric Symbols block.  They went into `\\text{}` as they were,
    where KaTeX draws them from whatever font has them; a name of two such letters is
    one symbol, a single one a variable, and the visible text reads plain letters."""
    import json

    from polish_law_toolkit.web.export.single import _render_plain_node
    from polish_law_toolkit.web.formulas import formula_latex

    parts = ["𝑊𝐵 × 𝑆𝑃", "𝐾𝑃 =", "100 + 𝑆𝑃."]
    assert formula_latex({"kind": "stacked", "parts": parts}) == (
        "\\displaystyle \\mathit{KP} = \\frac{\\mathit{WB} \\times \\mathit{SP}}"
        "{100 + \\mathit{SP}}", ".")
    linear = "𝑊𝐵 × 𝑆𝑃 𝐾𝑃 = 100 + 𝑆𝑃."
    blocks = json.dumps([{"kind": "stacked", "text": linear, "parts": parts}])
    html = _render_plain_node(_formula_node("według wzoru: " + linear, blocks))
    assert ">KP = (WB × SP) / (100 + SP)</span>." in html
    assert "\\text{" not in html


def test_a_single_mathematical_letter_is_a_variable_that_a_printed_x_multiplies():
    from polish_law_toolkit.web.formulas import linear_to_latex

    assert linear_to_latex("𝑍 x 𝑟") == "Z \\cdot r"


def test_a_formula_whose_text_was_reworded_stays_plain_text_in_the_export():
    """Same rule as the live page: a recorded block that no longer appears
    verbatim is not guessed at."""
    import json

    from polish_law_toolkit.web.export.single import _render_plain_node

    blocks = json.dumps([{"kind": "fraction", "parts": ["A", "B", "."], "text": "(A) / (B)."}])
    html = _render_plain_node(_formula_node("Treść już inna, bez wzoru.", blocks))
    assert "inline-math" not in html
    assert "Treść już inna, bez wzoru." in html


def test_a_formula_in_a_provision_that_is_struck_through_keeps_the_strike():
    import json

    from polish_law_toolkit.web.export.single import _render_plain_node

    blocks = json.dumps([{"kind": "fraction", "parts": ["A", "B", ""], "text": "(A) / (B)"}])
    html = _render_plain_node(_formula_node("wzór (A) / (B)", blocks, bracket="traci_moc"))
    assert html.startswith('<li data-name="ust. 1">1. <s>wzór <span data-type="inline-math"')
    assert html.endswith("</span></s></li>")


def test_a_formula_survives_the_plain_html_export_of_a_whole_act(settings, tmp_path):
    import json

    with Database(settings.database_url) as db:
        db.conn.execute(
            "UPDATE units SET text = %s, blocks = %s WHERE path = 'art_1'",
            ("Podatek: (A) / (B) < 5%", json.dumps([{
                "kind": "fraction", "parts": ["A", "B", ""], "text": "(A) / (B)"}])),
        )
        db.conn.commit()

    out_dir = export_act(settings, "DU/1992/86", tmp_path / "out")
    plain = (out_dir / "plain.html").read_text(encoding="utf-8")
    assert 'data-latex="\\displaystyle \\frac{A}{B}"' in plain
    assert "</span> &lt; 5%" in plain


def test_the_explanation_of_a_formula_names_its_symbols_in_plain_letters_in_plain_html(
        settings, tmp_path):
    """The explanation under the VAT formula reads "𝐾𝑃 – oznacza kwotę podatku, 𝑊B –
    …": the same symbols as the formula, in mathematical letters, one of them half
    plain.  The formula is drawn with plain letters, so its explanation is too."""
    with Database(settings.database_url) as db:
        db.conn.execute(
            "UPDATE units SET text = %s WHERE path = 'art_1'",
            ("gdzie: 𝐾𝑃 – oznacza kwotę podatku, 𝑊B – oznacza wartość sprzedaży brutto",),
        )
        db.conn.commit()

    out_dir = export_act(settings, "DU/1992/86", tmp_path / "out")
    plain = (out_dir / "plain.html").read_text(encoding="utf-8")
    assert "gdzie: KP – oznacza kwotę podatku, WB – oznacza wartość sprzedaży brutto" in plain


_ART_15C_PKT_2 = (
    "2) kwotę obliczoną według następującego wzoru: [(P – Po) – (K – Am – Kfd)] × 30 % "
    "w którym poszczególne symbole oznaczają: P – zsumowaną wartość przychodów ze wszystkich "
    "źródeł przychodów, Po – przychody o charakterze odsetkowym, K – sumę kosztów uzyskania "
    "przychodów, Am – odpisy amortyzacyjne, Kfd – koszty finansowania dłużnego.")


def test_a_formula_in_running_text_gets_a_line_of_its_own_indented_as_the_act_sets_it():
    """Art. 15c ust. 1 pkt 2 of the CIT act: the formula sits after "według następującego
    wzoru:", on a line of its own, drawn as one node; the explanation follows on its own
    line and each symbol is a line of its own under it.  The indent is sixteen no-break
    spaces, as the PDF has the formula set off the text."""
    from polish_law_toolkit.web.export.single import _render_plain_node

    html = _render_plain_node(_formula_node(_ART_15C_PKT_2, None))
    indent = "\u00a0" * 16
    assert ("obliczoną według następującego wzoru:<br>" + indent
            + '<span data-type="inline-math" data-latex="\\displaystyle [ ( P - \\mathit{Po} ) '
            '- ( K - \\mathit{Am} - \\mathit{Kfd} ) ] \\times 30 \\%">'
            '[(P – Po) – (K – Am – Kfd)] × 30 %</span>'
            "<br>w którym poszczególne symbole oznaczają:"
            "<br>P – zsumowaną wartość przychodów ze wszystkich źródeł przychodów,"
            "<br>Po – przychody o charakterze odsetkowym,"
            "<br>K – sumę kosztów uzyskania przychodów,"
            "<br>Am – odpisy amortyzacyjne,"
            "<br>Kfd – koszty finansowania dłużnego.</li>") in html


def test_a_formula_whose_brackets_look_like_a_struck_change_is_not_struck():
    """`[ ]` with a space inside is a change of wording where a note says so.  A formula
    is not one: its brackets stay brackets, and nothing in it is struck through."""
    from polish_law_toolkit.web.export.single import _render_plain_node

    node = _formula_node(_ART_15C_PKT_2, None)
    node["citation"] = "pkt 2"
    html = _render_plain_node(node, notes={"pkt 2": None}, shown={"lines": set(), "brackets": set()})
    assert "<s>" not in html
    assert "inline-math" in html


def test_a_formula_whose_words_are_not_all_symbols_stays_text_on_its_line():
    """The WKW index of the social insurance act (art. 40c ust. 5) is printed as a quotient
    with "WRW" next to "100 %" and no operator between them.  Drawn as math it would be a
    wrong formula, so it stays the text the act printed, on a line of its own."""
    from polish_law_toolkit.web.export.single import _render_plain_node

    html = _render_plain_node(_formula_node(
        "według następującego wzoru: WRW−100 % WKW=+100 % 4 – "
        "gdzie poszczególne symbole oznaczają: WKW – wskaźnik kwartalnej waloryzacji, "
        "WRW – wskaźnik rocznej waloryzacji.", None))
    assert "inline-math" not in html
    assert "wzoru:<br>" + "\u00a0" * 16 + "WRW−100 % WKW=+100 % 4<br>gdzie poszczególne" in html
    assert "<br>WKW – wskaźnik kwartalnej waloryzacji,<br>WRW – wskaźnik" in html


def test_a_formula_without_an_explanation_is_left_as_the_act_printed_it():
    """Without "w którym …:" or "gdzie:" after it there is nothing to say which letters are
    symbols, so the sentence is not taken apart."""
    from polish_law_toolkit.web.export.single import _render_plain_node

    text = "Kwotę oblicza się według wzoru: a + b, co daje wynik."
    html = _render_plain_node(_formula_node(text, None))
    assert html == '<li data-name="ust. 1">1. ' + text + "</li>"


def test_the_symbols_of_a_formula_set_in_mathematical_letters_are_plain_in_the_export():
    """The VAT act prints `𝐾𝑃 = (𝑊𝐵 × 𝑆𝑃) / (100 + 𝑆𝑃)` in the italic mathematical letters
    and explains them in the same letters.  The formula is drawn with `KP`, `WB`, `SP`
    in italics, and the explanation carries the same plain letters."""
    from polish_law_toolkit.web.export.single import _render_plain_node

    html = _render_plain_node(_formula_node(
        "według wzoru: 𝐾𝑃 = (𝑊𝐵 × 𝑆𝑃) / (100 + 𝑆𝑃) gdzie: 𝐾𝑃 – oznacza kwotę podatku, "
        "𝑊𝐵 – oznacza wartość sprzedaży brutto, 𝑆𝑃 – oznacza stawkę podatku.", None))
    # The page is written through `plain_math_letters` as a whole (`render_plain_html`);
    # the node itself keeps the act's letters, so the same step is applied here.
    from polish_law_toolkit.web.formulas import plain_math_letters

    html = plain_math_letters(html)
    assert ('data-latex="\\displaystyle \\mathit{KP} = ( \\mathit{WB} \\times \\mathit{SP} ) '
            '/ ( 100 + \\mathit{SP} )"' in html)
    assert "wzoru:<br>" in html
    assert ("<br>KP – oznacza kwotę podatku,<br>WB – oznacza wartość sprzedaży brutto,"
            "<br>SP – oznacza stawkę podatku.</li>") in html
    assert "\\text{" not in html


def test_a_formula_the_reader_already_drew_keeps_its_node_and_gets_its_own_line(settings, tmp_path):
    """A formula recorded in `blocks` is the node the reader made; the export does not draw
    it a second time, it only sets it on a line of its own, with its explanation."""
    import json

    from polish_law_toolkit.web.export.single import _render_plain_node

    recorded = json.dumps([{"kind": "stacked", "text": "(A + B) × 2 A + B",
                            "parts": ["(A + B) × 2", "A + B"]}])
    html = _render_plain_node(_formula_node(
        "według wzoru: (A + B) × 2 A + B gdzie: A – pierwsza, B – druga.", recorded))
    assert html.count('data-type="inline-math"') == 1
    assert "wzoru:<br>" + "\u00a0" * 16 + '<span data-type="inline-math"' in html
    assert "</span><br>gdzie:<br>A – pierwsza,<br>B – druga.</li>" in html


def test_a_formula_of_a_whole_act_is_laid_out_on_lines_in_plain_html(settings, tmp_path):
    """Through `export_act`: the provision with "według wzoru:" and its explanation reaches
    the file on lines of their own, with the formula indented and drawn as a node."""
    with Database(settings.database_url) as db:
        db.conn.execute(
            "UPDATE units SET text = %s WHERE path = 'art_1'",
            ("Podatek oblicza się według wzoru: [(P – Po) – (K – Am)] × 30 % "
             "w którym poszczególne symbole oznaczają: P – przychody, Po – odsetki, "
             "K – koszty, Am – odpisy.",),
        )
        db.conn.commit()

    out_dir = export_act(settings, "DU/1992/86", tmp_path / "out")
    plain = (out_dir / "plain.html").read_text(encoding="utf-8")
    assert "według wzoru:<br>" + "\u00a0" * 16 + '<span data-type="inline-math"' in plain
    assert "</span><br>w którym poszczególne symbole oznaczają:<br>P – przychody,<br>Po – odsetki," in plain
