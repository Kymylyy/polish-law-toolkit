"""The inventory of current texts: `/ujednolicone`.

One row per act, about one text - the tekst ujednolicony fetched from the
act's own address - and the three verdicts the checks on *that row* carry.

Most of what is pinned here is about not repeating mistakes the rest of the
application has already made once.  The counters must be per `text_id` and not
per act, because `act_summary.sql`'s are per act and reading them here would
report an act's whole history as if it were its current text.  The three must
partition `applicable = 1` exactly, because a check that could not be asked
must read as neither a pass nor a failure.  And no checks at all must read as
"nie sprawdzano" rather than as a clean bill, which is the oldest rule in this
codebase and the easiest one to lose in a template.
"""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from polish_law_toolkit import PARSER_VERSION
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.verify import Check, Report
from polish_law_toolkit.web.app import create_app
from helpers.acts import META, store


OTHER = dict(META, ELI="DU/2000/1", year=2000, pos=1,
             displayAddress="Dz.U. 2000 nr 1 poz. 1",
             title="Ustawa o czymś innym", references={})


def report(*checks: Check) -> Report:
    made = Report()
    made.checks.extend(checks)
    return made


def passing(name: str = "unique_paths") -> Check:
    return Check(name=name, label="Unikalne ścieżki", passed=True,
                 detail="7 z 7", value=7.0)


def failing(name: str = "unit_text", items=("art. 1",)) -> Check:
    return Check(name=name, label="Jednostki bez treści", passed=False,
                 detail=f"{len(items)}", value=float(len(items)),
                 items=list(items))


def inapplicable(name: str = "coverage") -> Check:
    return Check(name=name, label="Pokrycie tekstu", passed=False,
                 detail="wersja pochodna nie ma pliku PDF", applicable=False)


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    return made


@pytest.fixture
def client(settings):
    return TestClient(create_app(settings))


def rows(settings, q=None):
    with Database(settings.database_url) as db:
        return {r["eli"]: r for r in db.list_unified_texts(q)}


def test_every_act_gets_a_row_even_without_a_unified_text(settings, client):
    """An act we hold no current text for is part of the answer, not absent."""
    with Database(settings.database_url) as db:
        db.upsert_act(OTHER)
        db.conn.commit()
        store(db, META)
    row = rows(settings)["DU/2000/1"]
    assert row["text_id"] is None
    body = client.get("/ujednolicone").text
    assert "Ustawa o czymś innym" in body
    assert "nie pobrano tekstu ujednoliconego" in body


def test_row_without_a_unified_text_offers_no_export_link(settings, client):
    with Database(settings.database_url) as db:
        db.upsert_act(OTHER)
        db.conn.commit()
    body = client.get("/ujednolicone").text
    assert "export.zip" not in body


def test_the_list_of_acts_comes_first_and_the_library_tools_are_a_page_of_their_own(settings, client):
    """Tool panels above the list, open or closed, pushed it off the first screen."""
    with Database(settings.database_url) as db:
        store(db, META)
    body = client.get("/ujednolicone").text
    assert '<details class="panel narzedzia"' not in body
    assert '<details class="dodaj-akt">' in body          # closed when the library holds acts
    assert body.index("+ Dodaj akt") < body.index("<table")
    assert 'href="/ujednolicone/zarzadzanie"' in body
    tools = client.get("/ujednolicone/zarzadzanie")
    assert tools.status_code == 200
    assert "<h1>Zarządzanie biblioteką</h1>" in tools.text
    assert tools.text.count('<details class="panel narzedzia" open>') == 4
    assert 'action="/ujednolicone/sprawdz"' in tools.text
    assert 'action="/ujednolicone/odczytaj-ponownie"' in tools.text


def test_a_filter_in_the_fold_opens_the_fold_so_it_is_never_hidden(settings, client):
    with Database(settings.database_url) as db:
        store(db, META)
    assert '<details class="rzadkie">' in client.get("/ujednolicone").text
    assert '<details class="rzadkie" open>' in client.get("/ujednolicone?wydawca=DU").text


def test_export_link_points_at_the_unified_area(settings, client):
    """The archive link is the unified area's own - `/ujednolicone/...` - because
    that text is read there, and the area has no date or edition to ask for."""
    with Database(settings.database_url) as db:
        store(db, META)
    body = client.get("/ujednolicone").text
    assert 'href="/ujednolicone/DU/1992/86/export.zip"' in body
    assert "wydanie=ujednolicony" not in body


def test_three_counters_partition_the_applicable_checks(settings):
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db, META)
        db.replace_checks(act_id, text_id,
                          report(passing(), passing("page_ranges"), failing()))
        db.conn.commit()
    row = rows(settings)["DU/1992/86"]
    assert (row["checks_passed"], row["checks_seen"], row["checks_open"]) == (2, 0, 1)
    assert row["checks_skipped"] == 0


def test_inapplicable_checks_are_reported_apart(settings, client):
    """"Nie dało się zapytać" is neither a pass nor a failure, here too."""
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db, META)
        db.replace_checks(act_id, text_id, report(passing(), inapplicable()))
        db.conn.commit()
    row = rows(settings)["DU/1992/86"]
    assert (row["checks_passed"], row["checks_seen"], row["checks_open"]) == (1, 0, 0)
    assert row["checks_skipped"] == 1
    assert "nie dało się zadać" in client.get("/ujednolicone").text


def test_approved_failure_moves_from_open_to_seen(settings):
    """A verdict moves a finding between two of the three; it never leaves."""
    check = failing()
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db, META)
        db.replace_checks(act_id, text_id, report(passing(), check))
        db.conn.commit()
        before = rows(settings)["DU/1992/86"]
        db.approve_check(act_id, check.fingerprint, check.name, "sprawdzone")
    after = rows(settings)["DU/1992/86"]
    assert (before["checks_seen"], before["checks_open"]) == (0, 1)
    assert (after["checks_seen"], after["checks_open"]) == (1, 0)
    assert _subject_to(after) == _subject_to(before)


def test_open_counter_matches_outstanding_checks(settings):
    """The contract with the badge every other page shows.

    `checks_open` is `Database.outstanding_checks` split out of a trio; if the
    two ever disagree, one of the two pages is lying about the same version.
    """
    check = failing()
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db, META)
        db.replace_checks(act_id, text_id,
                          report(passing(), check, inapplicable()))
        db.conn.commit()
        assert rows(settings)["DU/1992/86"]["checks_open"] == db.outstanding_checks(text_id)
        db.approve_check(act_id, check.fingerprint, check.name)
        assert rows(settings)["DU/1992/86"]["checks_open"] == db.outstanding_checks(text_id)


def test_no_checks_reads_as_nie_sprawdzano(settings, client):
    """No rows in `import_checks` is not a clean bill of health."""
    with Database(settings.database_url) as db:
        store(db, META)
    row = rows(settings)["DU/1992/86"]
    assert _subject_to(row) == 0
    body = client.get("/ujednolicone").text
    assert "nie sprawdzano" in body


def test_republished_file_is_flagged(settings, client):
    with Database(settings.database_url) as db:
        _act_id, text_id, _ = store(db, META)
        db.conn.execute(
            "UPDATE act_texts SET remote_sha256 = 'zzz', remote_checked_at = %s "
            "WHERE id = %s", ("2026-01-01T10:00:00", text_id))
        db.conn.commit()
    assert rows(settings)["DU/1992/86"]["republished"] == 1
    assert "plik inny niż u źródła" in client.get("/ujednolicone").text


def test_a_checked_identical_file_is_called_zgodny(settings, client):
    with Database(settings.database_url) as db:
        _act_id, text_id, _ = store(db, META)
        db.conn.execute(
            "UPDATE act_texts SET remote_sha256 = sha256, remote_checked_at = %s "
            "WHERE id = %s", ("2026-01-01T10:00:00", text_id))
        db.conn.commit()
    assert "zgodny z plikiem u źródła" in client.get("/ujednolicone").text


def test_unchecked_source_is_not_called_zgodny(settings, client):
    """Nobody having looked is not the same answer as having looked and agreed."""
    with Database(settings.database_url) as db:
        store(db, META)
    body = client.get("/ujednolicone").text
    assert "nie sprawdzano u źródła" in body
    assert "zgodny z plikiem u źródła" not in body


def test_running_job_stands_beside_what_is_known(settings, client):
    """A job in flight does not unmake the text already on disk.

    The rule `_interval_state` follows: an old reading is still a reading.
    """
    with Database(settings.database_url) as db:
        act_id, _text_id, _ = store(db, META)
        run_id = db.start_run("DU/1992/86", "DU/1992/86", None, kind="update",
                              act_id=act_id, job="ujednolicony")
        db.conn.commit()
    row = rows(settings)["DU/1992/86"]
    assert row["running_run_id"] == run_id
    body = client.get("/ujednolicone").text
    assert f"/importy/{run_id}" in body
    assert "pobrany, nie sprawdzano u źródła" in body


def test_running_job_replaces_a_state_about_nothing(settings, client):
    """With no text held, the job is the whole honest answer."""
    with Database(settings.database_url) as db:
        act_id = db.upsert_act(OTHER)
        db.start_run("DU/1992/86", "DU/1992/86", None, kind="update",
                              act_id=act_id, job="ujednolicony")
        db.conn.commit()
    body = client.get("/ujednolicone").text
    assert "trwa zadanie" in body


def test_filter_narrows_to_the_same_acts_as_the_front_page(settings, client):
    with Database(settings.database_url) as db:
        db.upsert_act(OTHER)
        db.conn.commit()
        store(db, META)
    assert set(rows(settings, "czymś")) == {"DU/2000/1"}
    body = client.get("/ujednolicone?q=czymś").text
    assert "Ustawa o czymś innym" in body
    assert "podatku dochodowym" not in body


def test_current_parser_version_shows_plain_with_no_reprocess_link(settings, client):
    """A text read by today's parser needs no warning and no action."""
    with Database(settings.database_url) as db:
        store(db, META)
    body = client.get("/ujednolicone").text
    assert "wersja programu" not in body
    assert "odczytaj ponownie →" not in body


def test_stale_parser_version_is_flagged_with_a_reprocess_link(settings, client):
    """The page must say plainly that a newer parser exists and offer the fix."""
    with Database(settings.database_url) as db:
        _act_id, text_id, _ = store(db, META)
        db.conn.execute(
            "UPDATE act_texts SET parser_version = 'stara' WHERE id = %s",
            (text_id,))
        db.conn.commit()
    body = client.get("/ujednolicone").text
    assert f"(bieżąca {PARSER_VERSION})" in body
    assert f'name="przetworz_tekst" value="{text_id}"' in body


def test_navigation_links_to_the_page(client):
    assert 'href="/ujednolicone"' in client.get("/").text


def _subject_to(row) -> int:
    """How many checks this version answers to: the three, and only the three."""
    return row["checks_passed"] + row["checks_seen"] + row["checks_open"]


def test_the_checks_column_links_to_the_kontrola_of_that_text(settings, client):
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db, META)
        db.replace_checks(act_id, text_id, report(passing()))
        db.conn.commit()

    body = client.get("/ujednolicone").text

    assert 'href="/ujednolicone/DU/1992/86/kontrola" class="badge ok"' in body
    assert "✓</a>" in body


def test_the_list_says_the_number_the_kontrola_tab_of_each_text_says(settings, client):
    """One number per text, and the same one its own "Kontrola" tab shows.

    The list once printed failed checks, open differences and explained ones
    side by side, and the act's pages three other counts of the same pile.
    """
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db, META)
        db.replace_checks(act_id, text_id, report(passing(), failing()))
        for ordinal, (kind, fp) in enumerate([("in_notes", "a"), ("parser_decision", "b"),
                                              ("missing_in_stored", "c")]):
            db.conn.execute("INSERT INTO import_diffs (act_id, text_id, ordinal, kind, fingerprint) "
                            "VALUES (%s, %s, %s, %s, %s)", (act_id, text_id, ordinal, kind, fp))
        db.conn.commit()

    body = client.get("/ujednolicone").text
    tab = client.get("/ujednolicone/DU/1992/86/kontrola").text

    assert "⚠ 2</a>" in body
    assert "<strong>2</strong> do przejrzenia" in body
    assert re.search(r'>Kontrola<span class="badge warn">2</span>', tab)
    text = client.get("/ujednolicone/DU/1992/86").text
    assert "⚠ 2 do przejrzenia</a>" in text
    assert "przepisy do przeglądu" not in text and "przepis do przeglądu" not in text
    assert "Kontrola tej wersji: 2 do przejrzenia (1 różnica z PDF, 1 sprawdzenie)." in text


def test_the_source_column_links_to_the_original_file_the_text_was_read_from(settings, client):
    """The list's «Źródło» cell carries the address the PDF was fetched from."""
    with Database(settings.database_url) as db:
        store(db, META)
        db.upsert_act(OTHER)
        db.conn.commit()
    body = client.get("/ujednolicone").text
    assert body.count("plik oryginalny") == 1          # only the act that holds a text
    assert 'href="https://example/x.pdf"' in body


def test_the_link_to_the_registry_of_versions_is_named_for_the_text_it_lists(settings, client):
    """"Wersje u źródła" read as versions of the act; they are versions of the tekst ujednolicony."""
    with Database(settings.database_url) as db:
        store(db, META)
    body = client.get("/ujednolicone").text
    assert "wersje tekstu ujednoliconego (" in body
    assert "wersje u źródła" not in body
