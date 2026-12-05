"""The panel at /pobieranie and the `pobieranie` commands."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from polish_law_toolkit import cli as cli_package  # noqa: F401  (the CLI module must import)
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.modules.harvest import catalog, control, jobs
from polish_law_toolkit.modules.harvest.web.pobieranie import parse_settings
from polish_law_toolkit.web.app import create_app
from harvest_fakes import Shelf, provider


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    return made


@pytest.fixture
def shelf(monkeypatch):
    held = Shelf(held={"DU/2025/1"})
    monkeypatch.setattr(catalog, "providers", lambda: {"fake-text": provider(held)})
    return held


@pytest.fixture
def client(settings, shelf):
    return TestClient(create_app(settings), follow_redirects=False)


def test_the_panel_opens_and_asks_about_the_favorites_before_anything_else(client):
    page = client.get("/pobieranie")
    assert page.status_code == 200
    assert "Oznaczyć dotychczasowe akty jako ulubione" in page.text
    assert "żądań do źródła" in page.text


def test_answering_yes_marks_the_held_acts_and_the_question_goes_away(client, shelf):
    assert client.post("/pobieranie/ulubione", data={"decyzja": "tak"}).status_code == 303
    assert shelf.marked == "seed"
    assert "Oznaczyć dotychczasowe" not in client.get("/pobieranie").text


def test_the_open_question_is_said_on_the_strip_of_every_page_until_answered(client, settings):
    """Asked only on `/pobieranie`, and the queue fetches nothing until it is
    answered; whoever did not open that page did not know.  Not before a pass
    has stopped on it, though: until then nobody has been asked anything."""
    assert "Pobieranie masowe ma pytanie" not in client.get("/stan").text
    with Database(settings.database_url) as db:
        db.harvest_set(control.LAST_BATCH, control.iso(control.utcnow()))
        db.conn.commit()
    assert "Pobieranie masowe ma pytanie" in client.get("/stan").text
    client.post("/pobieranie/ulubione", data={"decyzja": "nie"})
    assert "Pobieranie masowe ma pytanie" not in client.get("/stan").text


def test_pausing_and_resuming_from_the_panel_changes_the_state_every_server_reads(client, settings):
    client.post("/pobieranie/pauza")
    with Database(settings.database_url) as db:
        assert control.is_paused(db)
    assert "Wstrzymane przez Ciebie" in client.get("/pobieranie").text
    client.post("/pobieranie/wznow")
    with Database(settings.database_url) as db:
        assert not control.is_paused(db)


def test_the_settings_posted_are_stored_and_applied(client, settings):
    form = {name: str(low) for name, (low, _high) in __import__(
        "polish_law_toolkit.modules.harvest.web.pobieranie", fromlist=["LIMITS"]).LIMITS.items()}
    form.update(harvest_budget_hour="300", harvest_window="1-6")
    answer = client.post("/pobieranie/zapisz", data=form)
    assert answer.status_code == 303 and "zapisano" in answer.headers["location"]
    assert settings.harvest_budget_hour == 300 and settings.harvest_window == "1-6"


@pytest.mark.parametrize("name, value", [
    ("harvest_budget_hour", "0"), ("harvest_budget_hour", "abc"), ("harvest_batch", "100000"),
    ("harvest_window", "9-9")])
def test_a_value_out_of_bounds_is_refused_whole_and_nothing_is_stored(name, value, settings):
    from polish_law_toolkit.modules.harvest.web.pobieranie import LIMITS
    form = {n: str(low) for n, (low, _h) in LIMITS.items()}
    form["harvest_window"] = ""
    form[name] = value
    values, problem = parse_settings(form)
    assert problem and values == {}


def test_a_batch_started_by_hand_is_refused_while_one_is_running(client, settings, monkeypatch):
    started = []
    monkeypatch.setattr(jobs, "start_batch_job", lambda s, run_id, **k: started.append(k))
    first = client.post("/pobieranie/uruchom")
    second = client.post("/pobieranie/uruchom")
    assert first.headers["location"].startswith("/importy/")
    assert "blad" in second.headers["location"]
    assert started == [{"force_window": True}]


def test_reading_the_lists_by_hand_forgets_the_last_full_pass_and_starts_a_batch(client, settings, monkeypatch):
    from polish_law_toolkit.modules.harvest import catalog
    with Database(settings.database_url) as db:
        db.harvest_set(catalog.KEY_FULL, control.iso(control.utcnow()))
        db.conn.commit()
    started = []
    monkeypatch.setattr(jobs, "start_batch_job", lambda s, run_id, **k: started.append(k))
    answer = client.post("/pobieranie/wykaz")
    assert answer.headers["location"].startswith("/importy/") and started == [{"force_window": True}]
    with Database(settings.database_url) as db:
        assert catalog.discovery_due(db, control.utcnow()) == "pelny"


def test_the_widest_wave_is_chosen_from_a_list_not_typed_as_a_number(client):
    page = client.get("/pobieranie").text
    assert '<select id="harvest_max_wave"' in page and "także akty bez tekstu ujednoliconego" in page


def test_the_commands_pause_resume_and_report(settings, shelf, capsys):
    from polish_law_toolkit.cli import main
    assert main(["--data-dir", str(settings.root), "pobieranie", "pauza"]) in (0, None)
    with Database(settings.database_url) as db:
        assert control.is_paused(db)
    assert main(["--data-dir", str(settings.root), "pobieranie", "wznow"]) in (0, None)
    assert main(["--data-dir", str(settings.root), "pobieranie", "status"]) in (0, None)
    assert "budżet" in capsys.readouterr().out


def test_the_job_is_named_in_the_queue_in_words():
    from polish_law_toolkit.jobs import labels
    assert labels.JOBS["kolejka_pobierania"].title == "Pobieranie masowe"


def test_the_tabs_of_every_page_of_the_tasks_area_link_to_the_panel(client):
    """Mass download is a tab of "Zadania", beside the queue and the automats, and not a second
    entry of the menu: the module brings its tab (`task_tabs`) and the area draws it."""
    for path in ("/zadania", "/automaty", "/harmonogram", "/pobieranie"):
        assert 'href="/pobieranie"' in client.get(path).text or path == "/pobieranie", path
    menu = client.get("/ujednolicone").text.split('<nav aria-label="Menu główne">')[1].split("</nav>")[0]
    assert 'href="/pobieranie"' not in menu


def test_a_panel_with_nothing_wrong_says_there_are_no_errors(client):
    page = client.get("/pobieranie").text
    assert "brak błędów" in page and "Log pobierania" in page and "Statystyki" in page


def test_the_panel_lists_the_last_errors_and_the_acts_worked_on_recently(client, settings):
    from polish_law_toolkit.modules.harvest import control

    with Database(settings.database_url) as db:
        db.enqueue("DU/2025/1", "fake-text", "pobierz", 3)
        db.enqueue("DU/2025/2", "fake-text", "sprawdz", 3)
        db.fail_queue_row("DU/2025/1", "HTTP 500", control.iso(control.utcnow()), 5)
        db.finish_queue_row("DU/2025/2", outcome="bez zmian", kind="sprawdz", priority=3,
                            next_try_at=control.iso(control.utcnow()))
        db.conn.commit()
    page = client.get("/pobieranie").text
    assert "brak błędów" not in page
    assert "HTTP 500" in page
    assert "DU/2025/2" in page and "bez zmian" in page


def test_the_bulk_fetching_is_a_tool_in_the_menu_not_an_area_of_its_own(client):
    page = client.get("/pobieranie").text

    assert '<body class="">' in page            # no area's tint: nothing here is read
    assert "<strong>Pobieranie masowe</strong>" in page   # the tab knows where the reader is
    # The pills of the places to read are still there, so the bar reads as one set.
    assert 'class="area-u ' in page


def test_the_panel_speaks_of_scope_in_plain_words_not_of_waves(client):
    page = client.get("/pobieranie").text

    assert "Zakres pobierania" in page
    assert "fala" not in page.lower()


def test_an_hour_stored_in_utc_is_shown_in_the_machines_local_time(monkeypatch):
    import time
    from polish_law_toolkit.modules.harvest.web.pobieranie import local_hour, local_stamp

    monkeypatch.setenv("TZ", "Europe/Warsaw")
    time.tzset()
    try:
        assert local_hour("2026-10-14T04") == "2026-10-14 06:00"
        assert local_stamp("2026-10-14T04:51:03+00:00") == "2026-10-14 06:51:03"
    finally:
        monkeypatch.undo()
        time.tzset()


def test_the_panel_names_local_time_and_counts_the_acts_done_per_hour(client, settings):
    from polish_law_toolkit.modules.harvest import budget, control

    with Database(settings.database_url) as db:
        db.add_usage(budget.hour_key(control.utcnow()), 5, 5, 1024, 0)
        db.conn.commit()

    page = client.get("/pobieranie").text

    assert "czas lokalny" in page
    assert "(UTC)" not in page
    assert "Aktów obsłużonych" in page


def test_the_panel_tells_when_the_next_batch_is_due_and_the_gap_between_batches_can_be_set(client, settings):
    page = client.get("/pobieranie").text
    assert "Następna porcja:" in page
    assert "Odstęp między przebiegami" in page

    posted = client.post("/pobieranie/zapisz", data={
        **{name: str(getattr(settings, name)) for name in (
            "harvest_budget_hour", "harvest_budget_day", "harvest_interval_favorite_h",
            "harvest_interval_other_h", "harvest_batch", "harvest_batch_seconds",
            "harvest_pause_s", "harvest_max_wave")},
        "harvest_gap_min": "45", "harvest_window": ""})
    assert posted.status_code == 303
    assert 'value="45"' in client.get("/pobieranie").text


def test_the_full_log_lists_every_failed_act_not_just_the_first_twenty(client, settings):
    with Database(settings.database_url) as db:
        for n in range(30):
            eli = f"DU/2006/{n + 1}"
            db.enqueue(eli, "fake-text", "pobranie", 5)
            db.fail_queue_row(eli, "validate: Only 2 editorial unit(s) recognised",
                              "2030-01-01T00:00:00", 3)
        db.conn.commit()

    panel = client.get("/pobieranie").text
    assert "/pobieranie/log" in panel
    page = client.get("/pobieranie/log").text
    assert all(f"DU/2006/{n + 1}<" in page for n in range(30))
    plain = client.get("/pobieranie/log?format=txt")
    assert plain.headers["content-type"].startswith("text/plain")
    assert plain.text.count("Only 2 editorial") == 30


def test_a_server_open_to_the_network_refuses_the_controls_of_the_bulk_download(settings, shelf):
    """Pause, a batch now and the settings spend the source's budget; like the
    queue's and the modules' settings, they are for the machine itself."""
    open_server = TestClient(create_app(settings, host="0.0.0.0"), follow_redirects=False)
    for path, data in (("/pobieranie/pauza", {}), ("/pobieranie/wznow", {}),
                       ("/pobieranie/uruchom", {}), ("/pobieranie/wykaz", {}), ("/pobieranie/zapisz", {"x": "1"}),
                       ("/pobieranie/ulubione", {"decyzja": "tak"})):
        assert open_server.post(path, data=data).status_code == 403, path
    with Database(settings.database_url) as db:
        assert not control.is_paused(db)


def test_the_settings_of_the_panel_are_grouped_by_the_question_they_answer(settings):
    """Nine fields in one column read as a form for the programmer; grouped as what to fetch, how
    often, when and how fast, a person finds the one they came to change."""
    page = TestClient(create_app(settings)).get("/pobieranie").text
    for title in ("Co pobierać", "Jak często sprawdzać", "Kiedy", "Tempo"):
        assert f"<legend>{title}" in page, title
    assert '<p class="lead">' in page
    assert "teksty wszystkich aktów w tle" in page          # the tab's few words, from the module



def test_the_state_of_the_download_is_one_card_with_its_numbers_and_buttons(settings):
    """A green verdict box, a "Stan: AUTO GOTOWY" panel and six tiles said the same in three
    registers; one card now says what it is doing, how much is left and when it goes next."""
    from polish_law_toolkit.modules.harvest import seed
    with Database(settings.database_url) as db:
        seed.skip(db)
        db.conn.commit()
    page = TestClient(create_app(settings)).get("/pobieranie").text
    assert "Czeka na następną porcję" in page and "Do pobrania teraz: 0 aktów" in page
    assert "Pobierz teraz" in page and "Wstrzymaj" in page
    assert 'class="panel automat' not in page and "Stan:</strong>" not in page
