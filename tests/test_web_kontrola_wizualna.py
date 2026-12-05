"""What the visual check (BETA) may and may not do to a version.

Shaped after the other soft check's page tests: the check is soft, so the properties
worth pinning are the negative ones - it moves no verdict, count or badge, it
survives a re-verification, and it says BETA wherever it is named.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.evidence import checks_with_items
from polish_law_toolkit.verify import CHECK_LABELS, NEEDS_A_PDF, Report
from polish_law_toolkit.verify.model import Check
from polish_law_toolkit.visual.check import visual_check
from polish_law_toolkit.web.app import create_app
from helpers.acts import store

KONTROLA = "/act/DU/1992/86/kontrola"
BLOB = {"x0": 90.0, "top": 160.0, "x1": 470.0, "bottom": 176.0, "area": 1900}


@pytest.fixture
def settings(tmp_path):
    s = Settings(root=tmp_path)
    s.ensure_dirs()
    return s


@pytest.fixture
def act(settings):
    db = Database(settings.database_url)
    act_id, text_id, _ = store(db, source_lines=True)
    yield db, act_id, text_id
    db.close()


def seen(db, text_id, *pages):
    db.replace_page_visual(text_id, "20260101T000000", "0.1.0", list(pages))
    db.conn.commit()


def unread(n=3):
    return {"page": n, "ink_ratio": 0.04, "blobs": [BLOB]}


def clean(n=1):
    return {"page": n, "ink_ratio": 0.0, "blobs": []}


def test_a_version_nobody_looked_at_shows_no_visual_check(act):
    db, _, text_id = act
    assert visual_check(db, text_id) is None
    assert "visual" not in {c["name"] for c in checks_with_items(db, 1, text_id)}


def test_unread_ink_is_reported_per_page_as_a_soft_finding(act):
    db, _, text_id = act
    seen(db, text_id, clean(1), clean(2), unread(3))
    check = visual_check(db, text_id)
    assert check.soft and not check.passed
    assert check.value == 1.0
    assert check.items[0].startswith("strona 3 — nieodczytany tusz 4.0%")


def test_clean_pages_pass_without_items(act):
    db, _, text_id = act
    seen(db, text_id, clean(1), clean(2))
    check = visual_check(db, text_id)
    assert check.passed and check.items == []
    assert "bez uwag" in check.detail


def test_a_missing_amount_is_reported_even_when_the_ink_is_all_accounted_for(act):
    db, _, text_id = act
    seen(db, text_id, {**clean(2), "ocr_status": "ok",
                       "numbers_missing": ["1 250,00"]})
    check = visual_check(db, text_id)
    assert not check.passed
    assert "1 250,00" in check.items[0]


def test_a_page_ocr_could_not_read_is_said_to_be_unchecked_not_clean(act):
    db, _, text_id = act
    seen(db, text_id, {**clean(1), "ocr_status": "niedostepny"})
    assert "OCR niedostępny" in visual_check(db, text_id).detail


def test_the_visual_check_never_counts_towards_the_outstanding_findings(act):
    db, _, text_id = act
    before = db.outstanding_checks(text_id)
    seen(db, text_id, unread(1), unread(2))
    assert db.outstanding_checks(text_id) == before


def test_the_visual_check_is_left_out_of_the_versions_own_verdict():
    hard = Check("coverage", "Pokrycie", True, "99,8%")
    soft = Check("visual", CHECK_LABELS["visual"], False, "1", soft=True)
    assert Report([hard, soft]).passed


def test_re_running_verification_does_not_erase_the_visual_check(act):
    db, act_id, text_id = act
    seen(db, text_id, unread())
    db.replace_checks(act_id, text_id,
                      Report([Check("coverage", "Pokrycie", True, "99,8%")]))
    db.conn.commit()
    assert visual_check(db, text_id) is not None


def test_the_check_says_beta_in_its_caption_and_needs_a_pdf():
    assert CHECK_LABELS["visual"].startswith("BETA")
    assert "visual" in NEEDS_A_PDF


def test_the_kontrola_summary_does_not_draw_the_visual_check_at_all(settings, act):
    """What the picture was read as is the subject of the OCR tab; the summary of
    the import's checks does not list it, soft or otherwise."""
    db, _, text_id = act
    seen(db, text_id, unread())
    body = TestClient(create_app(settings)).get(KONTROLA).text
    assert "Zgodność z obrazem strony" not in body


# ------------------------------------------------------------ the page view


@pytest.fixture
def cached(settings, act):
    """The fixture PDF, put where `EliClient.cached` looks for this version."""
    from conftest import FIXTURES
    from polish_law_toolkit.eli_client import EliClient, TextRendition
    from polish_law_toolkit.ids import parse_act_id

    db, _, text_id = act
    text = db.get_text(text_id)
    path = EliClient(settings)._cache_file_for(
        parse_act_id("DU/1992/86"),
        TextRendition(text["text_type"], text["file_name"], text["source_url"]))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((FIXTURES / "cit_excerpt.pdf").read_bytes())


def test_the_page_view_draws_the_picture_with_a_box_over_the_unread_ink(
        settings, act, cached):
    db, _, text_id = act
    seen(db, text_id, unread(3))
    client = TestClient(create_app(settings))
    body = client.get("/act/DU/1992/86/strona/3").text
    assert "BETA" in body
    assert "strona/3/obraz.png" in body
    assert 'stroke="#b3261e"' in body
    png = client.get("/act/DU/1992/86/strona/3/obraz.png")
    assert png.status_code == 200 and png.content[:8] == b"\x89PNG\r\n\x1a\n"


def test_a_page_the_file_does_not_have_is_a_404(settings, act, cached):
    client = TestClient(create_app(settings))
    assert client.get("/act/DU/1992/86/strona/99").status_code == 404
    assert client.get("/act/DU/1992/86/strona/99/obraz.png").status_code == 404


def test_the_page_view_does_not_fetch_a_file_the_cache_lacks(settings, act):
    response = TestClient(create_app(settings)).get("/act/DU/1992/86/strona/1")
    assert response.status_code == 404
    assert "pamięci podręcznej" in response.text




def test_the_kontrola_summary_neither_lists_the_visual_pages_nor_points_at_them(
        settings, act):
    """The summary carried the pages as glued sentences, then a link to them; the
    results are on the OCR tab and the summary no longer mentions them."""
    db, _, text_id = act
    seen(db, text_id, clean(1), unread(3))
    body = TestClient(create_app(settings)).get(KONTROLA).text
    assert "/act/DU/1992/86/strona/3" not in body
    assert "/act/DU/1992/86/wizualna#wyniki" not in body
    assert "wersja kontroli" not in body and "--zalegle" not in body




# ------------------------------------------ findings against the stored lines

def finding(level="mocne", kind="word_missing", unit_id=None, **kw):
    return {"kind": kind, "level": level, "ordinal": 2, "unit_id": unit_id,
            "box": [90.0, 160.0, 120.0, 172.0], "ocr": "nie", "stored": "Ustawa reguluje",
            "words": ["nie"], "confidence": 93, **kw}


def compared(n, *findings, **kw):
    return {**clean(n), "ocr_status": "ok", "ocr_method": "wiersze",
            "findings": list(findings), **kw}


def test_a_strong_finding_lists_its_page_and_names_the_provision(act):
    db, _, text_id = act
    unit = db.get_units(text_id)[1]
    seen(db, text_id, compared(1), compared(
        2, finding(unit_id=unit["id"])))
    check = visual_check(db, text_id)
    assert not check.passed and check.value == 1.0
    assert check.items == [
        f"strona 2 — OCR pewny (≥ 85%): brak słowa „nie” ({unit['citation']})"]


def test_a_page_with_only_hints_is_not_listed_but_the_hints_are_counted(act):
    db, _, text_id = act
    seen(db, text_id, compared(1, finding("wskazowka"), finding("wskazowka")),
         compared(2, finding("poprawione"), finding("informacja", kind="skipped_text")))
    check = visual_check(db, text_id)
    assert check.passed and check.items == []
    assert "wskazówek: 2" in check.detail and "poprawionych ręcznie: 1" in check.detail


def test_a_page_compared_as_a_whole_keeps_the_older_rule(act):
    db, _, text_id = act
    seen(db, text_id, {**clean(2), "ocr_status": "ok", "ocr_method": "strona",
                       "numbers_missing": ["1 250,00"],
                       "findings": [finding("wskazowka", kind="page_unaligned")]})
    check = visual_check(db, text_id)
    assert check.items and "1 250,00" in check.items[0]


def test_the_wide_word_list_no_longer_decides_a_page_compared_line_by_line(act):
    db, _, text_id = act
    seen(db, text_id, compared(1, numbers_missing=["987654"],
                               ocr_missing=list("abcdefghij")))
    assert visual_check(db, text_id).items == []


def test_the_page_view_draws_a_box_for_each_finding_with_its_level_and_both_readings(
        settings, act, cached):
    db, _, text_id = act
    seen(db, text_id, compared(3, finding(), finding("poprawione", kind="number_differs")))
    body = TestClient(create_app(settings)).get("/act/DU/1992/86/strona/3").text
    assert 'class="znal znal-mocne"' in body and 'class="znal znal-poprawione"' in body
    assert "na obrazie (OCR, pewność 93%)" in body and "<strong>nie</strong>" in body
    assert "w bazie:" in body and "„Ustawa reguluje”" in body
    assert "brak słowa" in body and "inna liczba" in body
    assert "wiersz po wierszu" in body


def test_a_stored_line_the_import_filed_as_an_orphan_is_marked_on_the_page_view(
        settings, act, cached):
    db, _, text_id = act
    db.conn.execute("UPDATE source_lines SET role = 'orphan', page = 3 "
                    "WHERE text_id = %s AND ordinal = 1", (text_id,))
    db.conn.commit()
    seen(db, text_id, compared(3))
    body = TestClient(create_app(settings)).get("/act/DU/1992/86/strona/3").text
    assert "[bez jednostki]" in body


def test_findings_move_no_badge_or_verdict(act):
    db, act_id, text_id = act
    before = db.outstanding_checks(act_id) if hasattr(db, "outstanding_checks") else None
    seen(db, text_id, compared(2, finding(), finding("mocne", kind="number_differs")))
    after = db.outstanding_checks(act_id) if hasattr(db, "outstanding_checks") else None
    assert before == after
    assert visual_check(db, text_id).soft


# ---------------------------------------------- the results on the visual tab


WIZUALNA = "/act/DU/1992/86/wizualna"


def stored_line_of(db, text_id, unit_index=1):
    """A stored line of the act and the provision it reached."""
    unit = db.get_units(text_id)[unit_index]
    line = next(row for row in db.get_source_lines(text_id) if row["unit_id"] == unit["id"])
    return line, unit


def cards(body: str) -> list[str]:
    return body.split('class="panel diff-card"')[1:]




def test_a_finding_on_a_line_the_import_set_aside_says_so_and_names_its_role(settings, act):
    db, _, text_id = act
    line, _unit = stored_line_of(db, text_id)
    db.conn.execute("UPDATE source_lines SET role = 'running_head', unit_id = NULL "
                    "WHERE text_id = %s AND ordinal = %s", (text_id, line["ordinal"]))
    db.conn.commit()
    seen(db, text_id, compared(2, finding(ordinal=line["ordinal"], unit_id=None)))
    [card] = cards(TestClient(create_app(settings)).get(WIZUALNA).text)
    assert "wiersz pominięty przy imporcie: nagłówek lub stopka strony" in card
    # Still the file's lines around it, though no provision holds it.
    assert line["text"] in card


def test_a_finding_with_no_stored_line_says_it_stands_outside_them(settings, act):
    db, _, text_id = act
    seen(db, text_id, compared(2, finding(kind="outside_lines", ordinal=None, ocr="słowa")))
    [card] = cards(TestClient(create_app(settings)).get(WIZUALNA).text)
    assert "poza zapisanymi wierszami" in card


def test_a_card_marks_the_fragment_inside_the_ocr_block(settings, act):
    db, _, text_id = act
    seen(db, text_id, compared(2, finding(
        ocr_block="Ustawa nie reguluje\nzasad opodatkowania", ocr_mark=[7, 10],
        ocr_block_box=[80.0, 150.0, 400.0, 190.0])))
    [card] = cards(TestClient(create_app(settings)).get(WIZUALNA).text)
    assert "Ustawa <mark>nie</mark> reguluje\nzasad opodatkowania" in card


def test_a_finding_card_without_the_cached_file_still_shows_the_text(settings, act):
    db, _, text_id = act
    seen(db, text_id, compared(2, finding()))
    [card] = cards(TestClient(create_app(settings)).get(WIZUALNA).text)
    assert 'class="wycinek"' not in card and "<mark>nie</mark>" in card




def test_the_hints_filter_lists_the_hints_and_the_default_lists_what_needs_review(settings, act):
    db, _, text_id = act
    seen(db, text_id, compared(2, finding(), finding("wskazowka", ocr="tak", words=["tak"])))
    client = TestClient(create_app(settings))
    review = client.get(WIZUALNA).text
    hints = client.get(WIZUALNA, params={"poziom": "wskazowki"}).text
    assert len(cards(review)) == 1 and "<mark>nie</mark>" in cards(review)[0]
    assert len(cards(hints)) == 1 and "<mark>tak</mark>" in cards(hints)[0]
    assert "Do przejrzenia (1)" in review and "Wskazówki (1)" in review


def test_a_page_says_it_was_compared_with_the_lines_stored_in_the_database(
        settings, act, cached):
    db, _, text_id = act
    seen(db, text_id, compared(3, finding()))
    body = TestClient(create_app(settings)).get("/act/DU/1992/86/strona/3").text
    assert "Z czym porównano." in body
    assert "wierszami tej strony zapisanymi w bazie" in body
    assert "Nie z ostatecznym brzmieniem" in body
    assert "Wiersze tej strony zapisane w bazie" in body


def test_a_strong_finding_is_labelled_by_how_sure_the_ocr_was(settings, act, cached):
    """"mocne" said strength without saying of what."""
    db, _, text_id = act
    seen(db, text_id, compared(3, finding()))
    page = TestClient(create_app(settings)).get("/act/DU/1992/86/strona/3").text
    tab = TestClient(create_app(settings)).get("/act/DU/1992/86/wizualna").text
    for body in (page, tab):
        assert "OCR pewny (≥ 85%)" in body
        assert ">mocne<" not in body and "mocne:" not in body


def test_the_page_view_marks_the_visual_tab(settings, act, cached):
    db, _, text_id = act
    seen(db, text_id, compared(3, finding()))
    body = TestClient(create_app(settings)).get("/act/DU/1992/86/strona/3").text
    marked = [tab for tab in body.split("<a ") if 'class="on"' in tab.split(">", 1)[0]]
    assert any("/wizualna" in tab for tab in marked)


def test_the_visual_check_reads_a_file_only_an_archive_holds(settings, act, monkeypatch):
    """A tekst ujednolicony's PDF is kept in the module's archive, not in the
    download cache, and reading the cache alone left every such text with its
    pages "w kolejce" and nothing able to read them."""
    from conftest import FIXTURES
    from polish_law_toolkit.eli_client import EliClient
    from polish_law_toolkit.ids import parse_act_id
    from polish_law_toolkit.visual import act as visual_act

    db, _, text_id = act
    payload = (FIXTURES / "cit_excerpt.pdf").read_bytes()
    sha = db.get_text(text_id)["sha256"]
    monkeypatch.setattr(visual_act.modules, "loaded",
                        lambda name: ([lambda _db, _act_id, wanted: payload if wanted == sha else None]
                                      if name == "stored_pdf" else []))
    done = visual_act.generate_for_act(
        db, EliClient(settings), db.get_act("DU/1992/86"), parse_act_id("DU/1992/86"),
        ocr=False, only_text_id=text_id)
    assert [d.failure for d in done] == [None]
    assert db.get_page_visual(text_id)


def test_without_ocr_the_visual_tab_says_only_the_ink_was_looked_at(settings, act):
    db, _, text_id = act
    seen(db, text_id, {**clean(1), "ocr_status": "niedostepny"})
    body = TestClient(create_app(settings)).get("/act/DU/1992/86/wizualna").text
    assert "tylko z tuszu" in body
    assert "OCR niedostępny" not in body
