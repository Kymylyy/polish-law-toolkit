"""The browsing interface, over an in-memory client."""

import re

import pytest
from fastapi.testclient import TestClient

from conftest import FIXTURES, build, line
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.parsing.model import Unit
from polish_law_toolkit.web.app import create_app, nest
from helpers.acts import META, TREE_LINES, store

KPC_LINES = [
    line(230, "KSIĘGA PIERWSZA", centered=True),
    line(250, "PROCES", centered=True),
    line(97, "Art. 4[1]. Z uprawnienia nie wolno czynić użytku niezgodnego z celem."),
    line(97, "Art. 5. § 1. Sąd poucza stronę występującą bez adwokata."),
]


def store_act_with_annex(db):
    """An act carrying a Załącznik - annexes never come out of `build()`."""
    root = build([line(97, "Art. 1. Ustawa reguluje opodatkowanie towarów i usług.")])
    root.children.append(
        Unit(unit_type="annex", number="1", number_raw="1",
             heading="Załącznik nr 1", text="Poz. 1\nPoz. 2", page_from=9, page_to=9)
    )
    for i, child in enumerate(root.children, start=1):
        child.ordinal = i
        child.finalise()

    act_id = db.upsert_act(dict(META, ELI="DU/2004/535", pos=535, year=2004, volume=54,
                                displayAddress="Dz.U. 2004 nr 54 poz. 535",
                                title="Ustawa o podatku od towarów i usług"))
    text_id = db.replace_text(
        act_id, text_type="U", text_type_label="tekst ujednolicony", file_name="v.pdf",
        source_url="", source_format="pdf", sha256="v" * 64, byte_size=1,
        page_count=9, basis_note=None, stats={}, warnings=[])
    db.insert_units(act_id, text_id, root)
    db.conn.commit()


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    return made


@pytest.fixture
def client(settings):
    with Database(settings.database_url) as db:
        store(db)
        store(db, meta=dict(META, ELI="DU/1964/296", pos=296, year=1964, volume=43,
                            displayAddress="Dz.U. 1964 nr 43 poz. 296",
                            title="Kodeks postępowania cywilnego"),
              lines=KPC_LINES)
        store_act_with_annex(db)
    yield TestClient(create_app(settings))


def test_every_gap_action_field_is_a_form_field_of_aktualizuj(client):
    """A gap's button posts names; FastAPI silently drops the ones it lacks.

    `jobs.labels` already has a test that every gap key is a known job, and
    that one passes whether or not the endpoint can receive the field.  This
    is the companion it never had - and the reason `action_extra` needs one:
    an extra hidden input nobody declared would post nothing and the button
    would run a job with the wrong options.
    """
    import inspect

    from polish_law_toolkit.completeness import assess

    everything = {
        "unified_text_id": None, "original_text_id": None, "official_have": 0,
        "announcements_known": 4, "announcements_missing": 2,
        "amendments_have": 3, "amendments_expected": 5, "amendments_read": 1,
        "instructions_have": 0, "instructions_blocked": 2,
        "versions_incomplete": 1, "derived_have": 1, "reconstructions_have": 0,
        "checks_total": 0, "eli_checked_at": None,
        "texts_republished": 2, "republished_unified": 0,
        "change_date": "2026-09-05T00:00:00",
        "unified_parsed_at": "2026-09-01T10:00:00+00:00",
    }
    from polish_law_toolkit import modules

    wanted = set()
    extras: list[tuple[str, str, str]] = []
    for row in (everything, {**everything, "republished_unified": 2}):
        # Both branches of the republished gap, which one row cannot produce.
        for gap in assess(row).gaps:
            if gap.action_field:
                wanted.add(gap.action_field)
                extras += [(gap.action_field, gap.action_value, name)
                           for name, _value in gap.action_extra]

    # FastAPI wraps an included router, so the mounted objects are not the
    # routes themselves - `original_router` is where the endpoints are.
    update = next(
        route.endpoint
        for mounted in client.app.router.routes
        for route in getattr(getattr(mounted, "original_router", None),
                             "routes", [mounted])
        if getattr(route, "path", "").endswith("/aktualizuj"))
    accepted = set(inspect.signature(update).parameters)
    # What the endpoint does not declare, a module reads out of the posted form
    # (`Module.update_actions`): the field has to start something there.
    assert wanted, "no gap offers a button"
    unread = {name for name in wanted - accepted
              if modules.update_action({name: "1"}) is None}
    assert not unread, unread
    for field, value, name in extras:
        if name not in accepted:
            plain = modules.update_action({field: value or "1"})
            extra = modules.update_action({field: value or "1", name: "1"})
            assert plain is not None and extra.variant != plain.variant, (field, name)


def test_metadata_page_shows_metadata_and_outline(client):
    r = client.get("/act/DU/1964/296/akt")
    assert r.status_code == 200
    assert "Kodeks postępowania cywilnego" in r.text
    assert "Księga PIERWSZA" in r.text or "PROCES" in r.text
    assert "tekst ujednolicony" in r.text




def test_act_url_shows_the_whole_text(client):
    """The act's own address is the act, not its apparatus."""
    r = client.get("/act/DU/1992/86")
    assert r.status_code == 200
    # every provision of the fixture act, on one page
    assert "Ustawa reguluje opodatkowanie dochodów osób prawnych." in r.text
    assert "Zwalnia się od podatku:" in r.text
    assert "dochody z gospodarki leśnej;" in r.text
    assert "z uprawy zbóż," in r.text
    assert "w zakresie określonym w odrębnych przepisach." in r.text


def test_text_page_contents_use_in_page_anchors(client):
    """The whole act is on the page, so the outline should not navigate away."""
    r = client.get("/act/DU/1964/296")
    assert 'href="#ks_PIERWSZA"' in r.text
    assert 'id="ks_PIERWSZA"' in r.text


def test_annexes_are_collapsed_and_keep_their_line_breaks(client):
    r = client.get("/act/DU/2004/535")
    assert r.status_code == 200
    assert "Ustawa reguluje opodatkowanie towarów i usług." in r.text
    assert "<details" in r.text and "Załącznik nr 1" in r.text
    # An annex is a table kept verbatim, so its rows must not collapse into a blob.
    assert "annex-body" in r.text
    assert "Poz. 1\nPoz. 2" in r.text


def test_unit_page_renders_the_subtree(client):
    r = client.get("/act/DU/1992/86/unit/art_1/ust_2")
    assert r.status_code == 200
    assert "Zwalnia się od podatku:" in r.text
    assert "dochody z gospodarki leśnej;" in r.text
    assert "z uprawy zbóż," in r.text
    # The common part is rendered as the act prints it, with no caption of ours.
    assert "część wspólna" not in r.text
    assert "w zakresie określonym w odrębnych przepisach." in r.text




def test_superscript_number_survives_the_url(client):
    r = client.get("/act/DU/1964/296/unit/art_4-1")
    assert r.status_code == 200
    assert "Art. 4¹" in r.text
    assert "Z uprawnienia nie wolno czynić użytku" in r.text


def test_unknown_act_and_unit_give_404(client):
    assert client.get("/act/DU/1999/1").status_code == 404
    assert client.get("/act/DU/1992/86/unit/art_999").status_code == 404


# ------------------------------------------------------ fraction formulas


def test_unit_with_a_fraction_block_renders_it_piecewise():
    import json as _json
    from polish_law_toolkit.web.app import render_unit_text

    text = "Krajowy podatek oblicza się według wzoru: (A ∙ B) / (C)."
    blocks = _json.dumps([{
        "kind": "fraction", "parts": ["A ∙ B", "C", "."],
        "text": "(A ∙ B) / (C).",
    }])
    html = str(render_unit_text(text, blocks))
    assert '<span class="frac">' in html
    assert '<span class="frac-num">A ∙ B</span>' in html
    assert '<span class="frac-den">C</span>' in html
    assert html.endswith(".")
    assert "(A ∙ B) / (C)" not in html  # the linear form was replaced


def test_a_formula_carries_its_latex_for_the_page_script_and_keeps_a_fallback():
    """`/static/formulas.js` hands `data-latex` to KaTeX; what stands inside the
    span is what the static export and a page without the script show."""
    import json as _json
    from polish_law_toolkit.web.app import render_unit_text

    text = "Podatek oblicza się według wzoru: (A ∙ B) / (C)."
    blocks = _json.dumps([{
        "kind": "fraction", "parts": ["A ∙ B", "C", "."], "text": "(A ∙ B) / (C).",
    }])
    html = str(render_unit_text(text, blocks))
    assert html.startswith('Podatek oblicza się według wzoru: <span class="tex" data-latex="')
    assert 'data-latex="\\displaystyle \\frac{A \\cdot B}{C}"' in html
    assert html.endswith("</span>.")


def test_a_stacked_formula_is_one_equation_with_its_fraction_after_the_equals_sign():
    import json as _json
    from polish_law_toolkit.web.app import render_unit_text

    linear = "K % − 3 % Z = x ( S − 0,5 x W ) x E x 0,85 K %."
    blocks = _json.dumps([{"kind": "stacked", "text": linear, "parts": [
        "K % − 3 %", "Z = x ( S − 0,5 x W ) x E x 0,85", "K %."]}])
    html = str(render_unit_text("Wzór: " + linear, blocks))
    assert ("data-latex=\"\\displaystyle Z = \\frac{K \\% - 3 \\%}{K \\%} \\cdot ( S - 0{,}5 "
            "\\cdot W ) \\cdot E \\cdot 0{,}85\"") in html
    assert html.endswith("</span>.")
    # The fallback, for a page where KaTeX does not run, reads in the order of the formula
    # and not in the order the PDF was read in ("K % − 3 % Z = x (...) K %").
    assert ">Z = (K % − 3 %) / (K %) x ( S − 0,5 x W ) x E x 0,85</span>" in html
    assert "K % − 3 % Z" not in html


def test_a_fraction_the_reader_found_by_its_bar_is_typeset_with_its_fallback_in_order():
    """`equation_fraction` is what the reader makes of a bar inside an equation line: the
    parts are what stands before the bar, numerator, denominator and what stands after."""
    import json as _json
    from polish_law_toolkit.web.app import render_unit_text

    linear = "Z= (K %−3 %) / (K %) x (S−0,5 x W) x E x 0,85."
    blocks = _json.dumps([{"kind": "equation_fraction", "text": linear, "parts": [
        "Z=", "K %−3 %", "K %", "x (S−0,5 x W) x E x 0,85."]}])
    html = str(render_unit_text("Wzór: " + linear, blocks))
    assert ("data-latex=\"\\displaystyle Z = \\frac{K \\% - 3 \\%}{K \\%} \\cdot ( S - 0{,}5 "
            "\\cdot W ) \\cdot E \\cdot 0{,}85\"") in html
    assert ">Z= (K %−3 %) / (K %) x (S−0,5 x W) x E x 0,85</span>." in html


def test_unit_without_blocks_renders_plain_text():
    from polish_law_toolkit.web.app import render_unit_text

    html = str(render_unit_text("Zwykłe zdanie bez wzoru.", None))
    assert html == "Zwykłe zdanie bez wzoru."


def test_a_block_whose_text_no_longer_matches_is_left_as_plain_text():
    """A later amendment rewording the provision must not crash the view."""
    import json as _json
    from polish_law_toolkit.web.app import render_unit_text

    blocks = _json.dumps([{"kind": "fraction", "parts": ["A", "B", "."], "text": "(A) / (B)."}])
    html = str(render_unit_text("Treść już inna, bez wzoru.", blocks))
    assert html == "Treść już inna, bez wzoru."


def test_search_page(client):
    r = client.get("/search", params={"q": "gospodarki leśnej"})
    assert r.status_code == 200
    assert "art. 1 ust. 2 pkt 1" in r.text
    assert "<mark>" in r.text


def test_search_scoped_to_one_act(client):
    r = client.get("/search", params={"q": "uprawnienia", "act": "DU/1964/296"})
    assert "art. 4¹" in r.text
    r = client.get("/search", params={"q": "uprawnienia", "act": "DU/1992/86"})
    assert "Brak dopasowań" in r.text


def test_a_word_in_another_form_is_found_with_its_ending_left_open(client):
    """The act says "gospodarki"; a reader types the dictionary form."""
    r = client.get("/search", params={"q": "gospodarka leśna"})
    assert "art. 1 ust. 2 pkt 1" in r.text
    assert "pokazuję wyniki dla innych końcówek" in r.text
    assert "gospodar* leśn*" in r.text


def test_a_query_that_finds_nothing_even_widened_does_not_claim_to_show_results(client):
    r = client.get("/search", params={"q": "xyzqqw"})
    assert "pokazuję wyniki" not in r.text
    assert "Brak dopasowań, także dla innych końcówek" in r.text


def test_a_query_that_finds_as_typed_is_not_widened(client):
    r = client.get("/search", params={"q": "gospodarki leśnej"})
    assert "innych końcówek" not in r.text


@pytest.mark.parametrize("typed, widened", [
    ("amortyzacja", "amortyzac*"),
    ("Art. 7", None),
    ("koszty uzyskania", "kosz* uzyskan*"),
    ("przychod*", None),
    ('"koszty uzyskania"', None),
    ("koszty AND przychody", None),
    ("ust", None),
])
def test_only_plain_words_get_their_endings_left_open(typed, widened):
    from polish_law_toolkit.web.routes.home import any_ending
    assert any_ending(typed) == widened


@pytest.mark.parametrize("typed", [
    'niedomknięty "cudzysłów AND', '"', '((', ')', 'AND', 'NOT', 'a OR', "o'brien",
    "back\\slash", "a:b", "!!!", "*", "x*", "art. 7)", "NEAR(a b)",
])
def test_a_malformed_query_is_read_as_words_and_never_fails(client, typed):
    """There is no query that cannot run: what is typed is turned into one that
    always parses (`_prepare_fts_query`), because after a failed statement
    PostgreSQL refuses everything else on the connection - including the
    list of acts this very page shows under the results."""
    r = client.get("/search", params={"q": typed})
    assert r.status_code == 200
    assert "Tego zapytania nie da się wykonać" not in r.text


def test_json_api(client):
    acts = client.get("/api/acts").json()
    assert {a["eli"] for a in acts} == {"DU/1992/86", "DU/1964/296", "DU/2004/535"}

    payload = client.get("/api/acts/DU/1992/86").json()
    assert payload["act"]["title"].startswith("Ustawa")
    assert payload["text"]["text_type"] == "U"
    citations = [u["citation"] for u in payload["units"]]
    assert "art. 1 ust. 2 pkt 2 lit. b" in citations

    subtree = client.get("/api/acts/DU/1992/86/unit/art_1/ust_2").json()
    assert [u["citation"] for u in subtree][0] == "art. 1 ust. 2"

    hits = client.get("/api/search", params={"q": "hodowli"}).json()
    assert hits[0]["citation"] == "art. 1 ust. 2 pkt 2 lit. b"


def test_nest_rebuilds_the_tree_from_flat_rows(tmp_path):
    with Database(tmp_path / "t.sqlite3") as db:
        act_id = db.upsert_act(META)
        text_id = db.replace_text(
            act_id, text_type="U", text_type_label="t", file_name="f.pdf",
            source_url="", source_format="pdf", sha256="x", byte_size=1,
            page_count=1, basis_note=None, stats={}, warnings=[])
        db.insert_units(act_id, text_id, build(TREE_LINES))
        db.conn.commit()
        roots = nest(db.get_units(text_id))
    assert len(roots) == 1                       # one article
    assert len(roots[0].children) == 2           # two ustępy
    assert [c["number"] for c in roots[0].children[1].children] == ["1", "2"]




def test_a_second_import_of_the_same_act_watches_the_first(client, monkeypatch):
    """One act, one downloader.

    Nothing used to stop a second click - or a reloaded form post, or somebody
    else on the same server - from starting a second import of an act already
    being fetched.  Both were recorded as running and both worked the same
    PDFs, the later one writing over what the earlier had just stored.  The
    second request is now sent to watch the first instead.
    """
    from polish_law_toolkit import jobs

    started = []
    monkeypatch.setattr(
        jobs, "start_full_import_job",
        lambda settings, run_id, reference, **kw: started.append(run_id),
    )

    first = client.post("/import", data={"reference": "Dz.U. 1992 nr 21 poz. 86"},
                        follow_redirects=False)
    # The same act, spelled the way the API spells it.
    second = client.post("/import", data={"reference": "DU/1992/86"},
                         follow_redirects=False)

    assert len(started) == 1
    assert second.headers["location"] == f"/importy/{started[0]}?juz_trwa=1"
    assert first.headers["location"] == f"/importy/{started[0]}"

    page = client.get(second.headers["location"])
    assert "To zadanie już trwa" in page.text


def test_od_nowa_makes_the_import_bypass_the_download_cache(client, monkeypatch):
    """The act's own `U` is republished under the same file name after every
    amendment, so a re-import that trusted the cache re-read the old text -
    and the web had no way to ask for anything else."""
    from polish_law_toolkit import jobs

    started = []
    monkeypatch.setattr(
        jobs, "start_full_import_job",
        lambda settings, run_id, reference, **kw: started.append(kw),
    )
    r = client.post("/import",
                    data={"reference": "Dz.U. 1992 nr 21 poz. 86", "od_nowa": "1"},
                    follow_redirects=False)
    assert r.status_code == 303
    assert started[0]["refresh"] is True

    client.post("/import", data={"reference": "Dz.U. 2004 nr 54 poz. 535"},
                follow_redirects=False)
    assert started[1]["refresh"] is False


def test_od_nowa_reaches_the_full_import_from_the_act_page_too(client, monkeypatch):
    from polish_law_toolkit import jobs

    started = []
    monkeypatch.setattr(
        jobs, "start_full_import_job",
        lambda settings, run_id, reference, **kw: started.append(kw),
    )
    r = client.post("/act/DU/1992/86/aktualizuj",
                    data={"wszystko": "1", "od_nowa": "1"}, follow_redirects=False)
    assert r.status_code == 303
    assert started[0]["refresh"] is True


def test_the_old_history_checkbox_still_means_everything(client, monkeypatch):
    """A bookmarked form must not silently do less than it used to."""
    from polish_law_toolkit import jobs

    started = []
    monkeypatch.setattr(
        jobs, "start_full_import_job",
        lambda settings, run_id, reference, **kw: started.append(reference),
    )
    r = client.post("/import",
                    data={"reference": "Dz.U. 1992 nr 21 poz. 86", "mode": "history"},
                    follow_redirects=False)
    assert r.status_code == 303
    assert started == ["Dz.U. 1992 nr 21 poz. 86"]


def test_job_status_page_reports_a_finished_run(client, tmp_path):
    settings = Settings(root=tmp_path)
    with Database(settings.database_url) as db:
        act_id = db.get_act("DU/1992/86")["id"]
        run_id = db.start_run("Dz.U. 1992 nr 21 poz. 86", "DU/1992/86", "U",
                              kind="history", act_id=act_id)
        db.finish_run(run_id, "ok", eli="DU/1992/86", act_id=act_id,
                      stats={"versions_imported": 2, "versions_total": 2})

    r = client.get(f"/importy/{run_id}")
    assert r.status_code == 200
    assert "zakończone" in r.text
    assert "/act/DU/1992/86" in r.text


def test_unknown_job_gives_404(client):
    assert client.get("/importy/999999").status_code == 404


def _with_diffs(tmp_path):
    """A database carrying one approved-pending difference on a known unit."""
    from polish_law_toolkit.diffing import Difference
    from polish_law_toolkit.verify import Check, Report

    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        store(db)
        act = db.get_act("DU/1992/86")
        text = db.primary_text(act["id"])
        unit = db.get_unit_by_path(text["id"], "art_1/ust_2/pkt_1")
        diffs = [
            Difference(unit["id"], 3, "hyphenation", "gospodar- ki", "gospodarki"),
            Difference(unit["id"], 3, "unexplained", "zdanie z PDF", ""),
        ]
        db.replace_diffs(act["id"], text["id"], diffs)
        # A verified act, so the list badge reflects the differences rather than
        # falling back to "nie sprawdzono".
        db.replace_checks(act["id"], text["id"], Report(checks=[
            Check("line_order", "Kolejność i kompletność", True, "sekwencja odtworzona"),
        ]))
        db.conn.commit()
    return settings, [d.fingerprint for d in diffs]


def _with_source_lines(tmp_path):
    """An act whose PDF lines are on file, one of which reached no unit.

    The case the evidence view exists for: a `heading` line the parser dropped,
    sitting between the lines of the provision the card is about, so the card
    can show what a view assembled out of units cannot.
    """
    from polish_law_toolkit.diffing import Difference, SourceLine
    from polish_law_toolkit.verify import Check, Report

    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db)
        unit = db.get_unit_by_path(text_id, "art_1/ust_2/pkt_1")
        other = db.get_unit_by_path(text_id, "art_1/ust_2/pkt_2")
        db.replace_source_lines(act_id, text_id, [
            SourceLine(1, 3, "Art. 1. 1. Ustawa reguluje", "marker", None),
            SourceLine(2, 3, "2. Zwalnia się od podatku:", "marker", None),
            SourceLine(3, 3, "1) dochody z gospodarki", "marker", unit["id"]),
            SourceLine(4, 3, "Oddział 2", "heading", None),
            SourceLine(5, 3, "leśnej;", "text", unit["id"]),
            SourceLine(6, 3, "2) dochody rolnicze:", "marker", other["id"]),
            SourceLine(40, 9, "wiersz daleko poza oknem", "text", None),
        ])
        db.replace_diffs(act_id, text_id, [
            Difference(unit["id"], 3, "unit_ending", "leśnej;",
                       "treść urywa się na „…dochody z gospodarki leśnej;”"),
        ])
        db.replace_checks(act_id, text_id, Report(checks=[
            Check("line_order", "Kolejność i kompletność", True, "sekwencja odtworzona"),
        ]))
        db.conn.commit()
    return settings


def _review_page(settings):
    """Every difference card of the version: the three tabs of `/roznice`."""
    client = TestClient(create_app(settings))
    pages = [client.get("/act/DU/1992/86/roznice", params={"karta": karta})
             for karta in ("uwaga", "zatwierdzone", "wyjasnione")]
    assert all(r.status_code == 200 for r in pages)
    return "\n".join(r.text for r in pages)


def test_the_pdf_lines_around_a_finding_are_shown_in_file_order(tmp_path):
    page = _review_page(_with_source_lines(tmp_path))
    for text in ("Art. 1. 1. Ustawa reguluje", "1) dochody z gospodarki",
                 "leśnej;", "2) dochody rolnicze:"):
        assert text in page
    # a line outside the window is not context, it is another part of the act
    assert "wiersz daleko poza oknem" not in page


def test_a_line_that_reached_no_unit_is_shown_in_the_context(tmp_path):
    """The finding itself, in the usual case: a dropped heading whose title
    was glued onto the provision above it.  A view built from a unit's own
    lines cannot show it, which is why this one is not built that way."""
    page = _review_page(_with_source_lines(tmp_path))
    assert "Oddział 2" in page
    assert "orphan" in page


def test_a_stray_line_is_described_in_words_rather_than_by_its_role_code(tmp_path):
    """The role on the stray-lines view is the program's enum (`heading`); the
    editor already has the words for it, and this page now uses them."""
    settings = _with_source_lines(tmp_path)
    page = TestClient(create_app(settings)).get(
        "/act/DU/1992/86/kontrola", params={"kind": "orphan"}).text
    card = page.split("wiersz PDF-u bez przepisu", 1)[1]
    assert "Oddział 2" in card
    assert ">nagłówek<" in card
    assert ">heading<" not in card and "heading · " not in card


def test_a_ratio_is_not_printed_beside_a_check_as_a_bare_one(tmp_path):
    """`coverage` stores 1.0 for a full text, which rendered as "(1)" - read,
    beside a sentence, as "one" rather than as a hundred per cent."""
    from polish_law_toolkit.verify import Check, Report

    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db)
        db.replace_checks(act_id, text_id, Report(checks=[
            Check("coverage", "Pokrycie tekstu", True,
                  "100,00% znaków PDF-u (10 z 10)", 1.0),
        ]))
        db.conn.commit()
    page = TestClient(create_app(settings)).get("/act/DU/1992/86/kontrola").text
    assert "100,00% znaków PDF-u" in page
    assert "(1)</span>" not in page


def test_differences_are_counted_in_the_right_form(tmp_path):
    settings, _fps = _with_diffs(tmp_path)
    # The export of the differences lists every one at once, under one count.
    page = TestClient(create_app(settings)).get("/act/DU/1992/86/roznice",
                                                params={"export": 1}).text
    assert "2 różnice" in page
    assert "2 różnic" not in page.replace("2 różnice", "")


def test_approving_a_whole_kind_says_it_can_be_undone_and_asks_first_for_the_unexplained(
        tmp_path):
    settings, _fps = _with_diffs(tmp_path)
    page = _review_page(settings)
    buttons = re.findall(r'<button class="ghost" type="submit"(.*?)>Zatwierdź wszystkie',
                         page, flags=re.S)
    assert buttons and all("Każdą można potem cofnąć osobno" in b for b in buttons)
    asking = [b for b in buttons if "return confirm(" in b]
    assert len(asking) == 1 and "niewyjaśnione" in asking[0]


def test_the_line_the_finding_quotes_is_marked(tmp_path):
    page = _review_page(_with_source_lines(tmp_path))
    row = [ln for ln in page.splitlines() if "here" in ln and "<tr" in ln]
    assert len(row) == 1
    assert "in-unit" in row[0]


def test_the_provision_a_card_is_about_is_marked_in_the_database_column(tmp_path):
    """And marked as *that*: `attn` means a difference nobody approved, which
    is a different question and must not be answered by accident."""
    page = _review_page(_with_source_lines(tmp_path))
    assert 'class="unit point here"' in page
    assert 'class="attn"' not in page
    # the passage the finding quotes, inside the provision
    assert "<mark>" in page


def test_the_evidence_is_visible_without_opening_anything(tmp_path):
    page = _review_page(_with_source_lines(tmp_path))
    card = page.split('class="panel diff-card"')[1]
    assert card.index("wiersze wokół różnicy") < card.index("<details")


def test_a_version_without_stored_source_lines_still_explains_the_finding(tmp_path):
    """Nothing on the card prints `source_text` once the quotation columns are
    gone, so the empty-window fallback has to."""
    settings, _fps = _with_diffs(tmp_path)
    page = _review_page(settings)
    assert "Brak zapisanych wierszy źródłowych" in page
    assert "zdanie z PDF" in page


def test_a_repair_shows_the_evidence_for_both_readings(tmp_path):
    """A `reattached` finding names two provisions, and the card has to show
    the same evidence for each - the second one keyed to *its* unit, not the
    one the difference is filed under."""
    from polish_law_toolkit.diffing import Difference, SourceLine
    from polish_law_toolkit.verify import Check, Report

    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db)
        unit = db.get_unit_by_path(text_id, "art_1/ust_2/pkt_1")
        other = db.get_unit_by_path(text_id, "art_1/ust_2/pkt_2")
        db.replace_source_lines(act_id, text_id, [
            SourceLine(1, 3, "1) dochody z gospodarki leśnej;", "marker", unit["id"]),
            SourceLine(2, 3, "2) dochody rolnicze:", "marker", other["id"]),
        ])
        db.replace_diffs(act_id, text_id, [
            Difference(unit["id"], 3, "reattached", "1) dochody z gospodarki leśnej;",
                       "przeniesione do art. 1 ust. 2 pkt 1",
                       related_unit_id=other["id"]),
        ])
        db.replace_checks(act_id, text_id, Report(checks=[
            Check("line_order", "Kolejność i kompletność", True, "sekwencja odtworzona"),
        ]))
        db.conn.commit()

    page = _review_page(settings)
    assert "Jednostka, na którą wskazywało wcięcie" in page
    # one evidence block per reading, and each marks its own provision
    assert page.count("wiersze wokół różnicy") == 2
    assert 'class="unit point here" id="art_1/ust_2/pkt_1"' in page
    assert 'class="unit point here" id="art_1/ust_2/pkt_2"' in page


def test_a_provision_too_large_for_context_still_shows_the_pdf_lines(monkeypatch, tmp_path):
    """The window is bounded by position in the file, not by the size of the
    subtree, so the cap that used to empty both columns now empties one."""
    from polish_law_toolkit.web import rendering

    monkeypatch.setattr(rendering, "CONTEXT_UNIT_LIMIT", 1)
    page = _review_page(_with_source_lines(tmp_path))
    assert "za dużo" in page
    assert "Oddział 2" in page


def test_review_page_shows_each_difference_side_by_side(tmp_path):
    settings, _fps = _with_diffs(tmp_path)
    page = _review_page(settings)
    assert "gospodar- ki" in page and "gospodarki" in page
    assert "przeniesienie wyrazu" in page and "różnica bez wyjaśnienia" in page
    assert "art. 1 ust. 2 pkt 1" in page
    # the whole provision is there as context, not just the fragment
    assert "dochody z gospodarki leśnej;" in page


def test_a_failing_checks_full_item_list_renders_as_details(tmp_path):
    """A count-only check (no diff `kind` of its own) exposes its full,
    untruncated finding list as an inline expansion - and, since `checks` on
    this route is a plain dict, `c['items']` must be used rather than
    `c.items`, which Jinja resolves to `dict.items()` instead of the key."""
    from polish_law_toolkit.verify import Check, Report

    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        store(db)
        act = db.get_act("DU/1992/86")
        text = db.primary_text(act["id"])
        db.replace_checks(act["id"], text["id"], Report(checks=[
            Check("footnote_refs", "Odsyłacze do przypisów", False,
                  "1 bez przypisu: 9", items=["9"]),
        ]))
        db.conn.commit()
    r = TestClient(create_app(settings)).get("/act/DU/1992/86/kontrola")
    assert r.status_code == 200
    assert "szczegóły (1)" in r.text
    assert "<li>9</li>" in r.text




def test_approving_a_whole_kind_at_once(tmp_path):
    settings, _fps = _with_diffs(tmp_path)
    client = TestClient(create_app(settings))
    client.post("/act/DU/1992/86/kontrola/approve",
                data={"kind": "hyphenation"}, follow_redirects=True)
    r = client.get("/act/DU/1992/86/roznice", params={"karta": "zatwierdzone"})
    # the hyphenation one is settled, the unexplained one still is not
    assert "Cofnij zatwierdzenie" in r.text
    assert 'class="attn"' in client.get("/act/DU/1992/86").text


def test_an_approval_can_be_withdrawn(tmp_path):
    settings, fingerprints = _with_diffs(tmp_path)
    client = TestClient(create_app(settings))
    client.post("/act/DU/1992/86/kontrola/approve",
                data={"fingerprint": fingerprints[0]}, follow_redirects=True)
    client.post("/act/DU/1992/86/kontrola/unapprove",
                data={"fingerprint": fingerprints[0]}, follow_redirects=True)
    assert 'class="attn"' in client.get("/act/DU/1992/86").text


def test_review_page_can_be_filtered(tmp_path):
    settings, _fps = _with_diffs(tmp_path)
    client = TestClient(create_app(settings))
    r = client.get("/act/DU/1992/86/kontrola", params={"kind": "unexplained"})
    assert "zdanie z PDF" in r.text and "gospodar- ki" not in r.text


def _with_pdf(tmp_path, cached=True):
    """An act whose source PDF is on disk where the client caches it."""
    from polish_law_toolkit.diffing import Difference
    from polish_law_toolkit.verify import Check, Report

    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    pdf_bytes = (FIXTURES / "cit_excerpt.pdf").read_bytes()
    if cached:
        cache = settings.cache_dir / "DU" / "1992" / "86"
        cache.mkdir(parents=True, exist_ok=True)
        (cache / "U_D19920086Lj.pdf").write_bytes(pdf_bytes)

    with Database(settings.database_url) as db:
        act_id = db.upsert_act(META)
        text_id = db.replace_text(
            act_id, text_type="U", text_type_label="tekst ujednolicony",
            file_name="D19920086Lj.pdf", source_url="https://example/x.pdf",
            source_format="pdf", sha256="a" * 64, byte_size=len(pdf_bytes),
            page_count=405, basis_note=None, stats={}, warnings=[])
        db.insert_units(act_id, text_id, build(TREE_LINES))
        db.replace_diffs(act_id, text_id, [
            Difference(None, 175, "unexplained", "jeżeli umowy inne niż wymienione", "",
                       line_x0=96.5, line_y0=548.0, line_x1=460.0, line_y1=560.0),
            Difference(None, 12, "hyphenation", "uzasadnie- nie", "uzasadnienie"),
        ])
        db.replace_checks(act_id, text_id, Report(checks=[
            Check("line_order", "Kolejność i kompletność", True, "sekwencja odtworzona"),
        ]))
        db.conn.commit()
    return settings


def test_source_pdf_is_served_from_the_saved_copy(tmp_path):
    client = TestClient(create_app(_with_pdf(tmp_path)))
    r = client.get("/act/DU/1992/86/pdf")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    # The tag is the recorded fingerprint, so the browser keeps one copy.
    assert r.headers["etag"] == '"' + "a" * 64 + '"'
    assert "inline" in r.headers["content-disposition"]


def test_missing_pdf_fails_clearly_rather_than_hanging(tmp_path):
    client = TestClient(create_app(_with_pdf(tmp_path, cached=False)))
    r = client.get("/act/DU/1992/86/pdf")
    assert r.status_code == 503
    assert "D19920086Lj.pdf" in r.text






def test_the_pdf_is_not_sent_twice_to_a_browser_that_has_it(tmp_path):
    """The file never changes, so revalidation should cost nothing."""
    client = TestClient(create_app(_with_pdf(tmp_path)))
    first = client.get("/act/DU/1992/86/pdf")
    again = client.get("/act/DU/1992/86/pdf",
                       headers={"If-None-Match": first.headers["etag"]})
    assert again.status_code == 304
    assert again.content == b""


def test_an_old_run_variant_still_names_its_job():
    """Every string `_update_variant` has ever produced must keep parsing:
    the run log holds them and nothing migrates it."""
    from polish_law_toolkit.jobs import labels

    for variant, job in labels.FROM_VARIANT.items():
        assert labels.from_variant(variant) == job, variant
    for prefix, job in labels.FROM_VARIANT_PREFIX:
        assert labels.from_variant(f"{prefix} DU/2020/1") == job, prefix


def test_fetching_the_current_text_is_named_for_what_it_fetches(client, monkeypatch):
    from polish_law_toolkit import jobs

    seen: list[str] = []
    monkeypatch.setattr(jobs, "start_unified_job",
                        lambda s, r, ref, **kw: seen.append(kw["variant"]))
    client.post("/act/DU/1992/86/aktualizuj", data={"ujednolicony": "1"})
    assert seen == ["pobierz tekst ujednolicony"]


def test_the_metadane_panel_names_difference_kinds_in_polish(tmp_path):
    """The route passed no labels, so the badges read "1× unexplained" where
    `/kontrola` beside them says "różnica bez wyjaśnienia"."""
    settings, _fps = _with_diffs(tmp_path)
    page = TestClient(create_app(settings)).get("/act/DU/1992/86/metadane").text
    flat = re.sub(r"\s+", " ", page)
    assert "1× różnica bez wyjaśnienia" in flat
    assert "1× przeniesienie wyrazu" in flat
    assert "× unexplained" not in flat
    assert "× hyphenation" not in flat


def _register_publication(settings):
    """Put the act's current tekst ujednolicony in the register as publication 1."""
    with Database(settings.database_url) as db:
        act = db.get_act("DU/1992/86")
        db.add_unified_publication(
            act["id"], sha256="a" * 64, byte_size=1, file_name="u.pdf", source_url=None,
            archive_path="C:/somewhere/u.pdf", eli_change_date=None,
            seen_at="2026-10-01T00:00:00", text_id=db.unified_text(act["id"])["id"])
        db.conn.commit()


def test_the_api_serves_the_tekst_ujednolicony_as_html_and_lists_its_publications(client, settings):
    _register_publication(settings)

    listing = client.get("/api/unified/DU/1992/86").json()
    assert listing["current"] == 1
    [pub] = listing["publications"]
    assert pub["ordinal"] == 1 and pub["read"] and pub["has_file"]
    assert "archive_path" not in pub

    current = client.get("/api/unified/DU/1992/86/html")
    numbered = client.get("/api/unified/DU/1992/86/html", params={"wersja": 1, "download": 1})
    assert current.headers["content-type"].startswith("text/html")
    assert "<ul>" in current.text and "hodowli" in current.text
    assert numbered.text == current.text
    assert numbered.headers["content-disposition"] == 'attachment; filename="DU-1992-86-w1.html"'
    assert "content-disposition" not in current.headers


def test_the_html_export_of_a_version_the_act_does_not_have_is_a_404(client, settings):
    _register_publication(settings)
    assert client.get("/api/unified/DU/1992/86/html", params={"wersja": 7}).status_code == 404
    assert client.get("/api/unified/DU/1900/1").status_code == 404


def test_every_interface_page_ends_with_the_copyright_footer_but_the_export_does_not(client):
    # The author's notice belongs to the interface; the exported HTML is
    # loaded into another editor and must carry only the act's own text.
    page = client.get("/act/DU/1964/296/akt")
    assert "© 2026 Mikołaj Kondej, Poznań" in page.text
    assert 'href="/licencje"' in page.text            # one link; the page itself names each licence
    exported = client.get("/act/DU/1964/296/akt", params={"export": 1})
    assert "© 2026 Mikołaj Kondej" not in exported.text


def test_a_page_that_does_not_exist_is_refused_in_polish(client):
    page = client.get("/nie-ma-takiej", headers={"accept": "text/html"})
    assert page.status_code == 404
    assert "Nie ma takiej strony" in page.text
    assert "Not Found" not in page.text


def test_every_page_says_where_the_texts_come_from_and_that_they_are_not_official(client):
    page = client.get("/").text
    assert "serwisu ELI Sejmu" in page
    assert "bez mocy urzędowej" in page
    assert 'href="/objasnienia#o-programie"' in page


def test_every_page_header_says_which_version_of_the_program_the_server_runs(client):
    from polish_law_toolkit.web.version import server_version

    page = client.get("/")
    assert page.status_code == 200
    assert server_version()["label"] in page.text


def test_the_header_names_the_commit_written_into_the_source_and_asks_git_for_nothing(client, monkeypatch):
    import subprocess

    from polish_law_toolkit.build_commit import COMMIT

    def no_git(*_args, **_kwargs):
        raise AssertionError("the header must not run git")

    monkeypatch.setattr(subprocess, "run", no_git)
    page = client.get("/")
    assert f"wersja {COMMIT}</span>" in page.text      # in the footer: in the header it was an unexplained code


def test_the_commit_constant_is_a_short_hash():
    import re

    from polish_law_toolkit.build_commit import COMMIT

    assert re.fullmatch(r"[0-9a-f]{7,12}", COMMIT)




def test_the_second_header_row_keeps_to_the_column_of_the_menu_above_it(client):
    # `nav.subareas` is a child of the header, not of its `.inner` column, so
    # without the column's width and padding of its own it started at the
    # window's left edge.
    css = client.get("/static/base.css").text
    rule = re.search(r"header\.top nav\.subareas \{[^}]*\}", css).group(0)
    assert "max-width: 1180px" in rule and "margin: 0 auto" in rule
