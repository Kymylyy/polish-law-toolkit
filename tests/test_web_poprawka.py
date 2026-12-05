"""The correction editor, as a reviewer meets it.

`test_corrections.py` asserts what a correction *does* to the reading.  This
file asserts that a person can get one made: that the page opens on the line
they came about, inside a frame that shows where it could go, with the
likeliest answer already offered; that what they press is recorded against
the edition they were reading and said back to them by name; that a refusal
is said beside the box it came from, with what they typed still in it; and
that the queue takes them back to the same place.

The act is the little enumeration of `helpers.acts.TREE_LINES`, whose lines
are numbered from zero: 0 opens art. 1 ust. 1, 1 ust. 2, 2 and 3 its punkty,
4 and 5 the litery of pkt 2, and 6 is the część wspólna closing them.
"""

from __future__ import annotations

import re
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from fastapi.testclient import TestClient

from helpers.acts import TREE_LINES, store
from helpers.pdf import LADDER, line, numbered
from polish_law_toolkit import corrections as C
from polish_law_toolkit import evidence
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.db.corrections import scope_key_of
from polish_law_toolkit.diffing import Difference
from polish_law_toolkit.evidence import suggested_marker
from polish_law_toolkit.pdf.model import PdfDocument
from polish_law_toolkit.web import documents
from polish_law_toolkit.web.app import create_app

BASE = "/act/DU/1992/86"

#: The same act with the Kancelaria's square bracket before `b)`, printed
#: before a provision losing force.  The parser opens lit. b from it exactly
#: as it would without the bracket - see `polish_law_toolkit.parsing.builder`.
BRACKETED = [*TREE_LINES[:5], line(97, "[b) z hodowli;"), TREE_LINES[6]]


def _fresh(lines):
    """Copies, because `numbered` and the builder write onto the lines."""
    return [line(ln.x0, ln.text) for ln in lines]


def _settings(tmp_path, lines=TREE_LINES):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        store(db, lines=_fresh(lines), source_lines=True)
    return settings


@pytest.fixture
def settings(tmp_path):
    return _settings(tmp_path)


@pytest.fixture
def client(settings):
    return TestClient(create_app(settings))


def _text(settings):
    with Database(settings.database_url) as db:
        act = db.get_act("DU/1992/86")
        return act["id"], db.primary_text(act["id"])


def _in_force(settings):
    act_id, text = _text(settings)
    with Database(settings.database_url) as db:
        return db.corrections_in_force(act_id, "text", scope_key_of(text))


def _save(client, **form):
    data = {"back": f"{BASE}/poprawka?wiersz={form.get('wiersz', 5)}#w{form.get('wiersz', 5)}",
            **form}
    return client.post(f"{BASE}/poprawka/zapisz", data=data, follow_redirects=False)


# ------------------------------------------------------------ where it opens


def test_the_editor_opened_on_a_line_alone_finds_the_unit_it_fed(client):
    """The queue's "otwórz w edytorze" sends the line and nothing else, and
    the page used to caption it "wiersze poza jednostkami" with "Ten wiersz nie
    trafił do żadnej jednostki" beside it - over a line that sat in lit. b."""
    page = client.get(f"{BASE}/poprawka", params={"wiersz": 5}).text
    assert "wiersze poza przepisami" not in page
    assert "<strong>nie trafił do żadnego przepisu</strong>" not in page
    assert "zaczyna art. 1 ust. 2 pkt 2 lit. b" in page
    assert 'id="w5"' in page and 'class="here' in page


def test_the_editor_frames_a_long_article_around_the_line(client, monkeypatch):
    """The frame is the largest unit above the line that stays short; the whole
    article is a link away rather than what every visit opens."""
    monkeypatch.setattr(evidence, "FRAME_LINES", 4)
    page = client.get(f"{BASE}/poprawka", params={"wiersz": 5}).text
    assert "<strong>art. 1 ust. 2 pkt 2</strong>" in page
    assert "cały art. 1 →" in page and "zakres=artykul" in page

    whole = client.get(f"{BASE}/poprawka", params={"wiersz": 5, "zakres": "artykul"}).text
    assert "<strong>art. 1</strong>" in whole
    assert "tylko okolica wiersza" in whole


def test_a_provision_named_without_a_line_opens_on_the_line_it_begins(client):
    """The reading view's ✏ names a provision; the editor used to open it with
    nothing to type into."""
    page = client.get(f"{BASE}/poprawka", params={"jednostka": "art_1/ust_2/pkt_2/lit_a"}).text
    assert 'id="w4" class="here' in page
    assert 'name="wartosc"' in page


def test_lines_are_cited_relative_to_the_frame(client, monkeypatch):
    """A column of full citations wrapped into a tower beside every line."""
    monkeypatch.setattr(evidence, "FRAME_LINES", 4)
    page = client.get(f"{BASE}/poprawka", params={"wiersz": 5}).text
    row = page.split('id="w4"')[1].split("</tr>")[0]
    assert "zaczyna lit. a" in row and "art. 1 ust. 2" not in row.split('title="')[0]


# ---------------------------------------------------------- what it offers


def test_a_bracket_before_a_marker_needs_no_suggestion_the_parser_reads_it_itself(tmp_path):
    """The suggestion box exists for a line the parser missed entirely; a
    bracketed marker is not one of those - see `BRACKETED`."""
    client = TestClient(create_app(_settings(tmp_path, BRACKETED)))
    page = client.get(f"{BASE}/poprawka", params={"wiersz": 5}).text
    assert "zaczyna art. 1 ust. 2 pkt 2 lit. b" in page
    assert "Ten wiersz zaczyna lit. b" not in page


@pytest.mark.parametrize("text, expected", [
    ("[b) dofinansowania pracownikowi", "lit. b"),
    ("b) z hodowli;", "lit. b"),
    ("3) dochody", "pkt 3"),
    ("„2a. Przepis stosuje się", "ust. 2a"),
    ("pracownika opieką sprawowaną", None),
    ("", None),
])
def test_the_suggested_marker_looks_past_brackets_and_quotes(text, expected):
    assert suggested_marker(text) == expected


def test_the_opens_box_takes_one_step_not_the_whole_citation(client):
    """`marker_named` refuses "art. 1 ust. 2 pkt 2 lit. b", so prefilling it
    would offer an answer the save turns down."""
    page = client.get(f"{BASE}/poprawka", params={"wiersz": 5}).text
    assert 'placeholder="lit. b"\n               value="lit. b"' in page


def test_every_provision_in_the_frame_is_offered_for_belongs_to(client):
    page = client.get(f"{BASE}/poprawka", params={"wiersz": 5}).text
    options = re.findall(r'<option value="([^"]+)">', page.split('<datalist id="cytaty">')[1])
    assert "art. 1 ust. 2 pkt 2" in options and "art. 1 ust. 2 pkt 2 lit. a" in options


# ------------------------------------------------------------ what it records


def test_a_form_that_does_not_carry_the_edition_takes_it_from_its_own_address(client):
    """Two of the three forms sent no `wydanie`, and the route read it from the
    form alone - so a correction made while reading one edition went onto the
    default one.  An edition this act does not have, named only in the action's
    query string, has to be refused rather than silently swapped."""
    r = client.post(f"{BASE}/poprawka/zapisz?wydanie=T", follow_redirects=False,
                    data={"przycisk": "brzmi", "wiersz": 5, "wartosc": "b) z hodowli",
                          "back": f"{BASE}/poprawka"})
    assert r.status_code == 404


def test_every_correction_form_carries_the_edition_being_viewed(client):
    page = client.get(f"{BASE}/poprawka", params={"wiersz": 5}).text
    forms = re.findall(r'<form method="post" action="[^"]*/poprawka/zapisz[^"]*">(.*?)</form>',
                       page, re.S)
    assert forms
    for form in forms:
        assert 'name="wydanie"' in form and 'name="na"' in form and 'name="powod"' in form


def test_a_saved_correction_is_confirmed_by_name(client, settings):
    r = _save(client, przycisk="zaczyna", wiersz=5, wartosc="lit. c")
    assert r.status_code == 303
    target = r.headers["location"]
    assert "zapisano=" in target and target.endswith("#w5")

    page = client.get(target).text
    assert "Zapisano." in page
    assert "Wiersz otworzy „lit. c” zamiast" in page
    assert "cofnij tę poprawkę" in page
    [row] = _in_force(settings)
    assert row["kind"] == "line_opens" and row["value"] == "lit. c"


def test_a_refused_correction_is_said_beside_its_form_and_keeps_what_was_typed(client):
    r = _save(client, przycisk="nalezy-do", wiersz=5, wartosc="art. 99 ust. 1")
    query = parse_qs(urlsplit(r.headers["location"]).query)
    assert query["wartosc"] == ["art. 99 ust. 1"] and query["przycisk"] == ["nalezy-do"]

    page = client.get(r.headers["location"]).text
    panel = page.split('class="fix-panel"')[1]
    assert "nie jest przepisem tego wydania" in panel
    assert 'value="art. 99 ust. 1"' in panel
    assert '<details class="fix-opt" open>\n    <summary>Ten tekst należy do innego przepisu' in panel


def test_a_second_press_does_not_repeat_the_first_ones_refusal(client):
    first = _save(client, przycisk="nalezy-do", wiersz=5, wartosc="art. 99")
    back = unquote(first.headers["location"])
    second = _save(client, przycisk="zaczyna", wiersz=5, wartosc="lit. c", back=back)
    assert "blad=" not in second.headers["location"]
    assert "wartosc=" not in second.headers["location"]


def test_a_units_wording_can_be_corrected_from_the_editor(client, settings):
    """`unit_wording` had a route and no form anywhere in the application."""
    page = client.get(f"{BASE}/poprawka", params={"wiersz": 5}).text
    assert 'name="przycisk" value="brzmienie"' in page
    assert 'name="slot" value="outro"' in page         # the część wspólna of pkt 2

    r = _save(client, przycisk="brzmienie", wiersz=5, jednostka="art_1/ust_2/pkt_2/lit_b",
              slot="text", wartosc="z hodowli zwierząt;", uwaga="brakujące słowo")
    assert "blad=" not in r.headers["location"]
    [row] = _in_force(settings)
    assert (row["kind"], row["slot"], row["value"], row["note"]) == \
        ("unit_wording", "text", "z hodowli zwierząt;", "brakujące słowo")


def test_the_steps_to_the_stored_text_are_said_as_steps(client):
    _save(client, przycisk="zaczyna", wiersz=5, wartosc="lit. c")
    page = client.get(f"{BASE}/poprawka", params={"wiersz": 5}).text
    assert '<ol class="kroki">' in page
    assert "1 czeka na przebudowę" in page
    assert "Przebuduj tekst z poprawkami (1)" in page




def test_a_line_taken_for_a_footer_is_offered_only_to_be_read(settings, client):
    """Nothing else means anything for a line that is not in the text: it has
    no provision to open, move out of or be misspelt in."""
    _act_id, text = _text(settings)
    with Database(settings.database_url) as db:
        db.conn.execute("UPDATE source_lines SET role = 'running_head', unit_id = NULL "
                        "WHERE text_id = %s AND ordinal = 6", (text["id"],))
        db.conn.commit()
    page = client.get(f"{BASE}/poprawka", params={"wiersz": 6}).text
    panel = page.split('class="fix-panel"')[1]
    assert "Program uznał go za <strong>nagłówek lub stopkę strony</strong>" in panel
    assert 'value="czytaj"' in panel
    assert 'value="zaczyna"' not in panel and 'value="pomin"' not in panel


# ------------------------------------------------------------ the preview


def test_the_preview_marks_what_the_corrections_change(client, monkeypatch):
    """A preview that differs from the tree above it in one place asks the
    reviewer to find the place; it says which provisions are new or gone."""
    _save(client, przycisk="nie-zaczyna", wiersz=5)
    document = PdfDocument(page_count=1, body_size=12.0,
                           lines=numbered(_fresh(TREE_LINES)), indent_ladder=list(LADDER))
    monkeypatch.setattr(documents, "peek", lambda text: (b"", document))

    fragment = client.get(f"{BASE}/poprawka/podglad", params={"wiersz": 4}).text
    assert "Po poprawkach zniknie" in fragment
    assert "art. 1 ust. 2 pkt 2 lit. b" in fragment
    assert "zmieniona" in fragment                      # lit. a took its words


def test_a_preview_not_yet_in_hand_is_fetched_after_the_page(client):
    _save(client, przycisk="zaczyna", wiersz=5, wartosc="lit. c")
    page = client.get(f"{BASE}/poprawka", params={"wiersz": 5}).text
    assert 'id="podglad"' in page and "/poprawka/podglad?" in page
    assert "Czytam plik" in page


# ------------------------------------------------------------ finding a line


def test_the_editor_opened_on_nothing_offers_the_search_not_the_title_page(client):
    """With no line and no provision it used to show the first lines of the
    file - the Kancelaria's stamp and the title - which nobody came to fix."""
    page = client.get(f"{BASE}/poprawka").text
    assert "Co chcesz poprawić?" in page
    assert 'name="szukaj"' in page
    assert 'id="w0"' not in page and "wiersze poza przepisami" not in page


def test_a_search_by_citation_opens_that_provision(client):
    page = client.get(f"{BASE}/poprawka", params={"szukaj": "art. 1 ust. 2 pkt 2 lit. b"}).text
    assert 'id="w5" class="here' in page


def test_a_search_by_words_lists_the_lines_that_hold_them(client):
    page = client.get(f"{BASE}/poprawka", params={"szukaj": "DOCHODY"}).text
    assert "2 wiersze" in page
    assert "#w2" in page and "#w3" in page


def test_a_search_that_finds_one_line_opens_it(client):
    page = client.get(f"{BASE}/poprawka", params={"szukaj": "z  hodowli"}).text
    assert 'id="w5" class="here' in page


def test_words_are_found_whatever_their_case_and_spacing(settings):
    _act_id, text = _text(settings)
    with Database(settings.database_url) as db:
        found = db.find_source_lines(text["id"], "ZWALNIA   się")
    assert [r["ordinal"] for r in found] == [1]


# ------------------------------------------------------ the ways in


def test_the_review_queue_opens_a_correction_on_its_own_edition(client):
    """It sent `wiersz` alone, so the editor opened on whatever edition the
    queue was being read on, and a wording correction - which has no line -
    on line zero."""
    _save(client, przycisk="zaczyna", wiersz=5, wartosc="lit. c")
    _save(client, przycisk="brzmienie", wiersz=-1, jednostka="art_1/ust_2/pkt_2/lit_a",
          slot="text", wartosc="z uprawy zbóż i roślin,")
    page = client.get(f"{BASE}/poprawki").text
    links = re.findall(r'href="([^"]*/poprawka\?[^"]*)"', page)
    by_line = next(h for h in links if "wiersz=5" in h)
    assert "wydanie=" in by_line and by_line.endswith("#w5")
    by_unit = next(h for h in links if "jednostka=" in h)
    assert "wiersz=" not in by_unit

    opened = client.get(by_unit.replace("&amp;", "&")).text
    assert 'id="w4" class="here' in opened


def test_the_queue_filters_by_state(client):
    _save(client, przycisk="zaczyna", wiersz=5, wartosc="lit. c")
    page = client.get(f"{BASE}/poprawki").text
    assert "czeka na przebudowę (1)" in page
    assert "Wiersz otworzy „lit. c”" in client.get(f"{BASE}/poprawki", params={"stan": "czeka"}).text
    assert "Żadna poprawka nie jest w tym stanie" in \
        client.get(f"{BASE}/poprawki", params={"stan": "cofnieta"}).text


def test_a_difference_card_opens_the_editor_on_the_line_it_is_about(settings, client):
    """It opened on the first line of the card's context window - six lines
    before the provision, which is to say a line of the provision next door."""
    _act_id, text = _text(settings)
    with Database(settings.database_url) as db:
        lit_b = db.get_unit_by_path(text["id"], "art_1/ust_2/pkt_2/lit_b")
        db.replace_diffs(text["act_id"], text["id"], [
            Difference(lit_b["id"], 1, "unexplained", "b) z hodowli;", "z hodowli"),
        ])
        db.conn.commit()
    page = client.get(f"{BASE}/roznice").text
    href = re.search(r'href="([^"]*/poprawka\?[^"]*)"', page).group(1).replace("&amp;", "&")
    assert parse_qs(urlsplit(href).query)["wiersz"] == ["5"]


def test_the_unit_view_says_in_words_where_to_correct_it(client):
    page = client.get(f"{BASE}/unit/art_1/ust_2/pkt_2/lit_b").text
    assert "popraw odczyt →" in page


def test_a_correction_that_stopped_fitting_is_offered_the_line_that_now_reads_like_its_old_one(client, settings):
    """K21.1: a proposal on the queue, moved only when a person presses the button."""
    assert _save(client, przycisk="zaczyna", wiersz=5, wartosc="lit. c").status_code == 303
    act_id, text = _text(settings)
    with Database(settings.database_url) as db:
        # The Kancelaria republishes the file: the same line, set a little differently.
        db.conn.execute("UPDATE source_lines SET text = text || ' ' WHERE text_id = %s AND ordinal = 5",
                        (text["id"],))
        db.conn.execute("UPDATE source_lines SET text = replace(text, ';', ' ;') WHERE text_id = %s AND ordinal = 5",
                        (text["id"],))
        db.conn.execute("UPDATE text_corrections SET lapsed = 'nie ma już wiersza o tej treści' WHERE act_id = %s",
                        (act_id,))
        db.conn.commit()
    page = client.get(f"{BASE}/poprawki").text
    assert "Propozycja nowego miejsca" in page and "Przenieś poprawkę tutaj" in page
    with Database(settings.database_url) as db:
        old = db.corrections_for_act(act_id)[0]
    moved = client.post(f"{BASE}/poprawki/przenies", data={"poprawka": old["id"], "wiersz": 5},
                        follow_redirects=False)
    assert moved.status_code == 303
    with Database(settings.database_url) as db:
        rows = db.corrections_for_act(act_id)
    assert len(rows) == 2 and sum(1 for r in rows if r["withdrawn_at"]) == 1
    assert any("przeniesiona z poprawki" in (r["note"] or "") for r in rows)


def _bbox_and_page(settings, ordinal=5, page=3):
    _act_id, text = _text(settings)
    with Database(settings.database_url) as db:
        db.conn.execute(
            "UPDATE source_lines SET page = %s, bbox_x0 = 90, bbox_y1 = 500 "
            "WHERE text_id = %s AND ordinal = %s", (page, text["id"], ordinal))
        db.conn.commit()




def test_a_correction_that_no_longer_matches_the_file_says_so_instead_of_showing_a_page(client, settings):
    assert _save(client, przycisk="zaczyna", wiersz=5, wartosc="lit. c").status_code == 303
    _bbox_and_page(settings)
    _act_id, text = _text(settings)
    with Database(settings.database_url) as db:
        db.conn.execute("UPDATE source_lines SET text = 'zupełnie inny wiersz' "
                        "WHERE text_id = %s AND ordinal = 5", (text["id"],))
        db.conn.commit()
    page = client.get(f"{BASE}/poprawki").text
    assert "Nie pokazuję strony PDF" in page
    assert "Oryginalny PDF — s." not in page


def test_a_correction_card_without_a_stored_box_opens_the_page_and_says_so(client, settings):
    assert _save(client, przycisk="zaczyna", wiersz=5, wartosc="lit. c").status_code == 303
    _act_id, text = _text(settings)
    with Database(settings.database_url) as db:
        db.conn.execute("UPDATE source_lines SET page = 2, bbox_x0 = NULL, bbox_y1 = NULL "
                        "WHERE text_id = %s AND ordinal = 5", (text["id"],))
        db.conn.commit()
    page = client.get(f"{BASE}/poprawki").text
    assert "Oryginalny PDF — s. 2" in page and "bez wskazania wiersza" in page


def test_after_a_wording_is_saved_the_line_is_closed_and_shows_the_correction_under_the_original(client):
    """The page used to come back with the same form open and the status "otwarty",
    the correction visible only in a tooltip, and the "Zapisano" banner above the
    screen the anchor had scrolled to."""
    r = _save(client, przycisk="brzmi", wiersz=5, wartosc="b) z hodowli poprawione")
    page = client.get(r.headers["location"]).text

    assert "→ po poprawce: b) z hodowli poprawione" in page
    assert 'class="saved-line"' in page
    assert "otwarty ↓" not in page
    assert 'class="fix-panel"' not in page
    assert page.count("<strong>Zapisano.</strong>") == 1
    assert "poprawiony</span>" in page


def test_a_saved_line_can_be_reopened_for_another_correction(client):
    _save(client, przycisk="brzmi", wiersz=5, wartosc="b) z hodowli poprawione")
    page = client.get(f"{BASE}/poprawka", params={"wiersz": 5}).text

    assert 'class="fix-panel"' in page
    assert "otwarty ↓" in page
    assert "→ po poprawce: b) z hodowli poprawione" in page
