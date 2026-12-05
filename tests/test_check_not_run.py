"""A check the text was never asked is shown as "not run", not left out (Z6).

83 of the 106 consolidated texts were checked by a version of the checks that
had no `blank_page`, and the page listed nothing for it - which reads exactly
like a check that passed.
"""

from __future__ import annotations

import pytest

from polish_law_toolkit.db import Database
from polish_law_toolkit.evidence import checks_with_items
from polish_law_toolkit.provenance import CHECKS_VERSION
from polish_law_toolkit.verify import CHECK_LABELS, Report
from polish_law_toolkit.verify.model import Check
from helpers.acts import store


@pytest.fixture
def db(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as database:
        yield database


def rows_of(db, act_id, text_id):
    return {r["name"]: r for r in checks_with_items(db, act_id, text_id)}


def test_a_check_the_text_was_never_asked_is_listed_as_not_run(db):
    act_id, text_id, _ = store(db)
    db.replace_checks(act_id, text_id,
                      Report([Check("coverage", CHECK_LABELS["coverage"], True, "100%")]))
    db.conn.execute("UPDATE act_texts SET checks_version = '1.4.0' WHERE id = %s", (text_id,))
    db.conn.commit()

    row = rows_of(db, act_id, text_id)["blank_page"]
    assert row["not_run"] and not row["applicable"]
    assert "nie uruchomiono" in row["detail"]
    assert "1.4.0" in row["detail"] and CHECKS_VERSION in row["detail"]


def test_a_check_that_ran_is_not_marked_as_not_run(db):
    act_id, text_id, _ = store(db)
    db.replace_checks(act_id, text_id,
                      Report([Check("coverage", CHECK_LABELS["coverage"], True, "100%")]))
    db.conn.commit()
    assert not rows_of(db, act_id, text_id)["coverage"].get("not_run")


def test_the_two_checks_assembled_on_read_are_never_called_not_run(db):
    """A check that lives in a table of its own (`visual`, or one a module adds)
    is not a check a version 'failed to run' just because nobody asked for it."""
    act_id, text_id, _ = store(db)
    names = set(rows_of(db, act_id, text_id))
    assert "visual" not in names


def test_a_check_not_run_does_not_change_the_versions_outstanding_count(db):
    act_id, text_id, _ = store(db)
    db.replace_checks(act_id, text_id,
                      Report([Check("coverage", CHECK_LABELS["coverage"], True, "100%")]))
    db.conn.commit()
    assert db.outstanding_checks(text_id) == 0


# --------------------------------------------- the guardians of the program are folded (Z5)


def test_the_guardians_of_the_program_stand_in_one_folded_line_not_among_the_findings(tmp_path):
    from fastapi.testclient import TestClient

    from polish_law_toolkit.config import Settings
    from polish_law_toolkit.web.app import create_app

    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as database:
        act_id, text_id, _ = store(database, source_lines=True)
        database.replace_checks(act_id, text_id, Report([
            Check("coverage", CHECK_LABELS["coverage"], True, "100%"),
            Check("line_order", CHECK_LABELS["line_order"], True, "8 z 8"),
            Check("line_accounting", CHECK_LABELS["line_accounting"], True, "8 z 8"),
        ]))
        database.conn.commit()
    page = TestClient(create_app(settings)).get("/act/DU/1992/86/kontrola").text
    import re
    assert re.search(r"Spójność programu: [0-9]+ z [0-9]+", page)
    assert page.index("Kompletność tekstu") < page.index("Spójność programu")
    assert "zgłoś błąd programu" in page


def test_a_guardian_that_fails_opens_the_fold(tmp_path):
    from fastapi.testclient import TestClient

    from polish_law_toolkit.config import Settings
    from polish_law_toolkit.web.app import create_app

    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as database:
        act_id, text_id, _ = store(database, source_lines=True)
        database.replace_checks(act_id, text_id, Report([
            Check("line_order", CHECK_LABELS["line_order"], False, "1 wiersz powtórzony")]))
        database.conn.commit()
    page = TestClient(create_app(settings)).get("/act/DU/1992/86/kontrola").text
    assert '<details class="guardians" open>' in page
