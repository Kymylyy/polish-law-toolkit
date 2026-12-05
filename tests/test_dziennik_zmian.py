"""Dziennik zmian tekstów (`db/journal.py`): co program zrobił z tekstem, do porównywania parserów."""

import pytest
from fastapi.testclient import TestClient

from conftest import build, line
from helpers.acts import META
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.web.app import create_app

pytestmark = pytest.mark.core

OLD = [line(97, "Art. 1. Ustawa reguluje opodatkowanie dochodów osób prawnych."),
       line(97, "Art. 2. Przepisy ogólne.")]
NEW = [line(97, "Art. 1. Ustawa reguluje opodatkowanie dochodów osób prawnych i fizycznych."),
       line(97, "Art. 3. Przepisy końcowe.")]


@pytest.fixture
def db(tmp_path):
    with Database(Settings(root=tmp_path).database_url) as database:
        database.act_id = database.upsert_act(META)
        database.conn.commit()
        yield database


def _read(db, lines, sha="a" * 8):
    text_id = db.replace_text(
        db.act_id, text_type="U", text_type_label="t.j.", file_name="U.pdf", source_url="",
        source_format="pdf", sha256=sha, byte_size=1, page_count=1, basis_note=None,
        stats={}, warnings=[], make_primary=False)
    db.insert_units(db.act_id, text_id, build(lines))
    db.conn.commit()
    return text_id


def test_a_journal_that_was_never_switched_on_records_nothing(db):
    _read(db, OLD)
    _read(db, NEW)

    assert not db.journal_enabled()
    assert db.journal_count() == 0


def test_the_first_reading_of_a_text_is_a_row_with_no_predecessor(db):
    db.set_journal_enabled(True)
    _read(db, OLD)

    (row,) = db.journal_rows()
    assert (row["event"], row["units_before"], row["added"], row["removed"]) == ("nowy", None, 0, 0)
    assert row["act_eli"] == "DU/1992/86" and row["units_after"] == 2


def test_reading_the_same_file_again_counts_what_the_new_reading_changed(db):
    db.set_journal_enabled(True)
    _read(db, OLD)
    _read(db, NEW)

    row = db.journal_rows()[0]
    assert row["event"] == "ten-sam-plik"
    assert (row["added"], row["removed"], row["changed"]) == (1, 1, 1)
    assert row["units_before"] == 2 and row["units_after"] == 2


def test_a_reading_identical_to_the_one_it_replaced_changes_nothing(db):
    db.set_journal_enabled(True)
    _read(db, OLD)
    _read(db, OLD)

    row = db.journal_rows()[0]
    assert (row["added"], row["removed"], row["changed"]) == (0, 0, 0)


def test_a_different_file_under_the_same_name_is_said_to_be_a_new_file(db):
    db.set_journal_enabled(True)
    _read(db, OLD, sha="a" * 8)
    _read(db, NEW, sha="b" * 8)

    assert db.journal_rows()[0]["event"] == "nowy-plik"


def test_clearing_removes_the_rows_and_leaves_the_switch(db):
    db.set_journal_enabled(True)
    _read(db, OLD)

    assert db.clear_journal() == 1
    assert db.journal_count() == 0 and db.journal_enabled()


def test_a_failure_inside_the_journal_does_not_stop_the_write(db, monkeypatch):
    db.set_journal_enabled(True)

    def broken(self, text_id, snapshot):
        raise RuntimeError("dziennik się zepsuł")

    monkeypatch.setattr(type(db), "_journal_record", broken)
    text_id = _read(db, OLD)

    assert db.conn.execute("SELECT count(*) FROM units WHERE text_id = %s", (text_id,)).fetchone()[0] == 2


@pytest.fixture
def client(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as database:
        database.upsert_act(META)
        database.conn.commit()
    return TestClient(create_app(settings), follow_redirects=False)


def test_the_page_switches_the_journal_on_and_off_and_clears_it(client, tmp_path):
    settings = Settings(root=tmp_path)
    assert "wyłączony" in client.get("/ustawienia/dziennik-zmian").text

    assert client.post("/ustawienia/dziennik-zmian/wlacz").status_code == 303
    with Database(settings.database_url) as db:
        assert db.journal_enabled()
        act_id = db.upsert_act(META)
        db.act_id = act_id
        _read(db, OLD)
        _read(db, NEW)
    page = client.get("/ustawienia/dziennik-zmian").text
    assert "włączony" in page and "ten sam plik przeczytany ponownie" in page
    assert client.get("/ustawienia/dziennik-zmian.csv").text.count("DU/1992/86") == 2

    client.post("/ustawienia/dziennik-zmian/wyczysc", data={"potwierdz": "tak"})
    assert "Wpisów: 0" in client.get("/ustawienia/dziennik-zmian").text
    client.post("/ustawienia/dziennik-zmian/wylacz")
    with Database(settings.database_url) as db:
        assert not db.journal_enabled()


def test_clearing_needs_the_confirmation_box(client, tmp_path):
    with Database(Settings(root=tmp_path).database_url) as db:
        db.set_journal_enabled(True)
        db.act_id = db.upsert_act(META)
        _read(db, OLD)

    client.post("/ustawienia/dziennik-zmian/wyczysc")

    with Database(Settings(root=tmp_path).database_url) as db:
        assert db.journal_count() == 1


def test_the_journal_cannot_be_changed_from_a_server_open_to_the_network(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    remote = TestClient(create_app(settings, host="0.0.0.0"), follow_redirects=False)

    assert remote.post("/ustawienia/dziennik-zmian/wlacz").status_code == 403
    assert remote.post("/ustawienia/dziennik-zmian/wyczysc", data={"potwierdz": "tak"}).status_code == 403
