"""The list of what the import read and did not file under a provision (K1.3a)."""

from __future__ import annotations

import pytest

from fastapi.testclient import TestClient

from helpers.acts import store
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.web.app import create_app

BASE = "/act/DU/1992/86"


def test_lines_set_aside_are_listed_under_their_role_with_a_link_into_the_pdf(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db)
        for ordinal, (role, text) in enumerate([("running_head", "Dziennik Ustaw – 3 – Poz. 86"),
                                                ("running_head", "Dziennik Ustaw – 4 – Poz. 86"),
                                                ("orphan", "linia, której nic nie tłumaczy")]):
            db.conn.execute("INSERT INTO source_lines (act_id, text_id, ordinal, page, kind, text, role, "
                            "bbox_x0, bbox_y1) VALUES (%s, %s, %s, 3, 'body', %s, %s, 40, 800)",
                            (act_id, text_id, 900 + ordinal, text, role))
        db.conn.commit()
    page = TestClient(create_app(settings)).get(f"{BASE}/pominiete").text
    assert "nagłówek lub stopka strony" in page and "nigdzie" in page
    assert page.index("nigdzie") < page.index("nagłówek lub stopka strony")
    assert "2 wiersze" in page and "page=3" in page


def test_lines_are_grouped_by_the_rule_that_set_them_aside_and_unknown_ones_say_so(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db)
        for ordinal, rule in enumerate(["running_head", "running_head", None]):
            db.conn.execute("INSERT INTO source_lines (act_id, text_id, ordinal, page, kind, text, role, set_aside_by) "
                            "VALUES (%s, %s, %s, 3, 'header', 'x', 'running_head', %s)",
                            (act_id, text_id, 900 + ordinal, rule))
        db.conn.commit()
    page = TestClient(create_app(settings)).get(f"{BASE}/pominiete").text
    assert "nagłówek bieżący strony (2)" in page and "reguła nieznana — wczytaj ponownie (1)" in page


def test_a_finding_card_says_which_other_kinds_of_finding_stand_on_the_same_provision(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db)
        unit = db.conn.execute("SELECT id FROM units WHERE text_id = %s ORDER BY seq LIMIT 1", (text_id,)).fetchone()[0]
        for ordinal, (kind, fp) in enumerate([("swallowed_marker", "a"), ("numbering_gap", "b")]):
            db.conn.execute("INSERT INTO import_diffs (act_id, text_id, ordinal, unit_id, page, kind, fingerprint) "
                            "VALUES (%s, %s, %s, %s, 1, %s, %s)", (act_id, text_id, ordinal, unit, kind, fp))
        db.conn.commit()
    page = TestClient(create_app(settings)).get(f"{BASE}/roznice").text
    assert page.count("zgłosiły też:") == 2


def test_lines_that_differ_only_in_their_digits_are_one_pattern_with_the_rarest_first(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db)
        rows = [("Dziennik Ustaw – 3 – Poz. 86", 3), ("Dziennik Ustaw – 4 – Poz. 86", 4),
                ("Dziennik Ustaw – 5 – Poz. 86", 5), ("Zwykłe zdanie, które wygląda na treść ustawy.", 6)]
        for ordinal, (text, page) in enumerate(rows):
            db.conn.execute("INSERT INTO source_lines (act_id, text_id, ordinal, page, kind, text, role) "
                            "VALUES (%s, %s, %s, %s, 'header', %s, 'running_head')", (act_id, text_id, 900 + ordinal, page, text))
        db.conn.commit()
    page = TestClient(create_app(settings)).get(f"{BASE}/pominiete").text
    assert "2 wzorce" in page
    assert page.index("Zwykłe zdanie") < page.index("Dziennik Ustaw – #")
    assert "3×" in page


def test_a_broken_citation_is_shown_from_its_first_line_with_the_headers_it_held_back(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    texts = ["Art. 8. Wstawia się „", "Rozdział 6", "Art. 8a. Cudzy przepis."]
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db)
        for ordinal, text in enumerate(texts):
            db.conn.execute("INSERT INTO source_lines (act_id, text_id, ordinal, page, kind, text, role, bbox_x0) "
                            "VALUES (%s, %s, %s, 4, 'body', %s, 'text', 72)", (act_id, text_id, 900 + ordinal, text))
        db.conn.commit()
    page = TestClient(create_app(settings)).get(f"{BASE}/cytaty").text
    assert "Urwane cytaty" in page
    assert TestClient(create_app(settings)).get(f"{BASE}/cytaty").status_code == 200


def test_neighbouring_stray_lines_are_one_run_with_a_class_and_a_size(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db)
        for ordinal, text in enumerate(["drobny druk jeden", "drobny druk dwa", "drobny druk trzy"]):
            db.conn.execute("INSERT INTO source_lines (act_id, text_id, ordinal, page, kind, text, role) "
                            "VALUES (%s, %s, %s, 3, 'footnote', %s, 'footnote')", (act_id, text_id, 900 + ordinal, text))
        db.conn.commit()
    page = TestClient(create_app(settings)).get(f"{BASE}/kontrola?kind=orphan").text
    assert "ciąg małego pisma bez numeru przypisu" in page and "3 wiersze" in page


def test_the_explained_tab_offers_a_reproducible_spot_check_of_each_explained_kind(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db)
        unit = db.conn.execute("SELECT id FROM units WHERE text_id = %s ORDER BY seq LIMIT 1", (text_id,)).fetchone()[0]
        for ordinal in range(30):
            db.conn.execute("INSERT INTO import_diffs (act_id, text_id, ordinal, unit_id, page, kind, source_text, "
                            "stored_text, fingerprint) VALUES (%s, %s, %s, %s, 1, 'in_notes', %s, '', %s)",
                            (act_id, text_id, ordinal, unit, f"fragment {ordinal}", f"fp{ordinal}"))
        db.conn.commit()
    client = TestClient(create_app(settings))
    first = client.get(f"{BASE}/kontrola?karta=wyjasnione").text
    second = client.get(f"{BASE}/kontrola?karta=wyjasnione").text
    assert "Kontrola wyrywkowa" in first and "20 z 30" in first
    # The panel says what it is for and what to do, and each row leads to its card.
    assert "O co chodzi" in first and "Co zrobić" in first and "pokaż kartę" in first
    assert "Dlaczego program to uznał" in first
    cut = lambda page: page[page.index('id="probka"'):page.index("</details>", page.index('id="probka"'))]
    assert cut(first) == cut(second)


def test_a_whole_pattern_of_set_aside_lines_is_settled_in_one_click_and_the_verdict_can_be_taken_back(tmp_path):
    from polish_law_toolkit.web.routes.review import pattern_fingerprint
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db)
        for ordinal, page in enumerate((3, 4, 5)):
            db.conn.execute("INSERT INTO source_lines (act_id, text_id, ordinal, page, kind, text, role, set_aside_by) "
                            "VALUES (%s, %s, %s, %s, 'header', %s, 'running_head', 'running_head')",
                            (act_id, text_id, 900 + ordinal, page, f"Dziennik Ustaw – {page} – Poz. 86"))
        db.conn.commit()
    client = TestClient(create_app(settings))
    fingerprint = pattern_fingerprint("running_head", "Dziennik Ustaw – # – Poz. #")
    assert "zatwierdź wzorzec" in client.get(f"{BASE}/pominiete").text
    client.post(f"{BASE}/pominiete/zatwierdz", data={"fingerprint": fingerprint}, follow_redirects=False)
    assert "uznany za meble" in client.get(f"{BASE}/pominiete").text
    client.post(f"{BASE}/pominiete/zatwierdz", data={"fingerprint": fingerprint, "cofnij": "1"}, follow_redirects=False)
    assert "uznany za meble" not in client.get(f"{BASE}/pominiete").text


def test_findings_of_several_checks_on_one_provision_can_be_read_as_one_card(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db)
        unit = db.conn.execute("SELECT id FROM units WHERE text_id = %s ORDER BY seq LIMIT 1", (text_id,)).fetchone()[0]
        for ordinal, (kind, fp) in enumerate([("swallowed_marker", "a"), ("numbering_gap", "b"), ("unit_ending", "c")]):
            db.conn.execute("INSERT INTO import_diffs (act_id, text_id, ordinal, unit_id, page, kind, stored_text, fingerprint) "
                            "VALUES (%s, %s, %s, %s, 1, %s, %s, %s)", (act_id, text_id, ordinal, unit, kind, f"zdanie {kind}", fp))
        db.conn.commit()
    page = TestClient(create_app(settings)).get(f"{BASE}/kontrola?widok=przepis").text
    assert page.count('class="panel diff-card"') == 1 and "3 znaleziska" in page
    assert "zdanie swallowed_marker" in page and "zdanie unit_ending" in page


def test_a_finding_card_says_where_each_line_around_it_went(tmp_path):
    """K20.8: the file's lines in file order, each with the provision it reached."""
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db, source_lines=True)
        unit = db.conn.execute("SELECT id FROM units WHERE text_id = %s AND citation = 'art. 1 ust. 2'",
                               (text_id,)).fetchone()[0]
        db.conn.execute("INSERT INTO import_diffs (act_id, text_id, ordinal, unit_id, page, kind, stored_text, fingerprint) "
                        "VALUES (%s, %s, 0, %s, 1, 'unit_ending', 'urwane', 'fp')", (act_id, text_id, unit))
        db.conn.commit()
    page = TestClient(create_app(settings)).get(f"{BASE}/roznice").text
    assert "zapisany w" in page and "Tak jest w PDF-ie — wiersze wokół różnicy, w kolejności pliku" in page




def test_every_kind_of_difference_has_a_plain_description_of_what_it_is_and_where_it_comes_from():
    from polish_law_toolkit.diffing import KIND_LABELS
    from polish_law_toolkit.diffing.kind_help import kind_help
    for kind in KIND_LABELS:
        text = kind_help(kind)
        assert text.startswith("Na czym polega: "), kind
        assert "Z czego wynika: " in text, kind


def test_the_explained_tab_shows_the_description_of_a_kind_when_its_label_is_hovered(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db)
        unit = db.conn.execute("SELECT id FROM units WHERE text_id = %s ORDER BY seq LIMIT 1", (text_id,)).fetchone()[0]
        db.conn.execute("INSERT INTO import_diffs (act_id, text_id, ordinal, unit_id, page, kind, source_text, "
                        "stored_text, fingerprint) VALUES (%s, %s, 0, %s, 1, 'in_notes', 'fragment', '', 'fp0')",
                        (act_id, text_id, unit))
        db.conn.commit()
    page = TestClient(create_app(settings)).get(f"{BASE}/kontrola?karta=wyjasnione").text
    assert 'title="Na czym polega: ' in page
