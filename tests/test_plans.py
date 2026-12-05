"""The schedule: cron rhythms, the repetitions a person asked for, and the page that lists the plans.

A plan the tests repeat is a made-up one, put in place of the declared ones, so
that the suite of the core needs no module besides the core.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.plans import cron, scheduler, spec
from polish_law_toolkit.web.app import create_app

pytestmark = pytest.mark.core


# --- rhythms --------------------------------------------------------------

def test_a_daily_entry_fires_at_the_next_matching_minute():
    rhythm = cron.parse("30 2 * * *")
    assert rhythm.next_after(datetime(2026, 10, 21, 1, 0)) == datetime(2026, 10, 21, 2, 30)
    assert rhythm.next_after(datetime(2026, 10, 21, 2, 30)) == datetime(2026, 10, 22, 2, 30)


def test_working_days_skip_the_weekend():
    rhythm = cron.parse("0 6 * * 1-5")
    friday_evening = datetime(2026, 10, 23, 20, 0)          # a Friday
    assert rhythm.next_after(friday_evening) == datetime(2026, 10, 26, 6, 0)


def test_sunday_may_be_written_as_zero_or_seven():
    sunday = datetime(2026, 10, 25, 3, 0)
    after = datetime(2026, 10, 21, 0, 0)
    assert cron.parse("0 3 * * 0").next_after(after) == sunday
    assert cron.parse("0 3 * * 7").next_after(after) == sunday


def test_a_step_and_a_list_are_read():
    rhythm = cron.parse("*/20 8,9 * * *")
    assert rhythm.next_after(datetime(2026, 10, 21, 8, 21)) == datetime(2026, 10, 21, 8, 40)
    assert rhythm.next_after(datetime(2026, 10, 21, 9, 41)) == datetime(2026, 10, 22, 8, 0)


def test_day_of_month_and_weekday_together_fire_on_either():
    rhythm = cron.parse("0 12 13 * 5")                         # the 13th, or any Friday
    assert rhythm.next_after(datetime(2026, 10, 21, 0, 0)) == datetime(2026, 10, 23, 12, 0)


def test_a_step_in_the_day_of_the_month_fires_every_other_day_and_not_every_day():
    rhythm = cron.parse("0 0 */2 * *")                         # the 1st, 3rd, 5th...
    assert rhythm.next_after(datetime(2026, 10, 23, 12, 0)) == datetime(2026, 10, 25, 0, 0)
    assert rhythm.next_after(datetime(2026, 10, 25, 0, 0)) == datetime(2026, 10, 27, 0, 0)


def test_a_step_in_the_weekday_keeps_to_the_weekdays_it_names():
    rhythm = cron.parse("0 0 * * */2")                         # Sunday, Tuesday, Thursday, Saturday
    assert rhythm.next_after(datetime(2026, 10, 24, 12, 0)) == datetime(2026, 10, 25, 0, 0)
    assert rhythm.next_after(datetime(2026, 10, 25, 0, 0)) == datetime(2026, 10, 27, 0, 0)


def test_an_entry_that_never_fires_gives_none():
    assert cron.parse("0 0 31 2 *").next_after(datetime(2026, 1, 1)) is None


@pytest.mark.parametrize("text", ["", "* * * *", "61 * * * *", "* 24 * * *", "a b c d e",
                                  "*/0 * * * *", "5-2 * * * *"])
def test_a_wrong_entry_is_refused_in_words(text):
    with pytest.raises(cron.RhythmError):
        cron.parse(text)


def test_every_n_hours_counts_from_the_last_start_and_has_a_floor():
    rhythm = cron.parse("co 12h")
    assert rhythm.next_after(datetime(2026, 10, 21, 8, 0)) == datetime(2026, 10, 21, 20, 0)
    with pytest.raises(cron.RhythmError):
        cron.parse("co 2m")


def test_a_plan_that_missed_three_days_is_due_once():
    rhythm = cron.parse("0 2 * * *")
    last = datetime(2026, 10, 18, 2, 0)
    now = datetime(2026, 10, 21, 9, 0)
    assert cron.is_due(rhythm, last, now)
    # Starting it moves the base to now: nothing is owed for the days that passed.
    assert not cron.is_due(rhythm, now, now + timedelta(hours=1))


def test_the_window_of_hours_can_cross_midnight():
    night = cron.window_open
    assert night("22-6", datetime(2026, 1, 1, 23, 0)) and night("22-6", datetime(2026, 1, 1, 5, 59))
    assert not night("22-6", datetime(2026, 1, 1, 6, 0))
    assert night("", datetime(2026, 1, 1, 12, 0))
    assert not night("1-6", datetime(2026, 1, 1, 12, 0))
    assert cron.window_ok("abc") and cron.window_ok("1-6") is None


def test_the_presets_are_all_readable_and_described():
    for label, entry in cron.PRESETS:
        cron.parse(entry)
        assert cron.describe(entry) == label
    assert cron.describe("0 5 * * *") == "codziennie o 05:00"


def test_the_rhythm_every_fifteen_minutes_is_offered_in_the_form():
    """Ready-made for the slow queues, which do a short batch per run."""
    assert ("co 15 minut", "co 15m") in cron.PRESETS


# --- repetitions ----------------------------------------------------------

@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    return made


@pytest.fixture
def repeatable(monkeypatch):
    """One made-up manual plan that may be repeated; the list of its starts."""
    starts: list[bool] = []
    answers = [(41, None)]

    def start(settings, manual):
        starts.append(manual)
        return answers[0]

    plan = spec.Plan(key="proba.praca", title="Praca na próbę", detail="Sprawdzian.",
                     mode=spec.MANUAL, start=start, cyclable=True, module="proba",
                     module_label="Próba")
    monkeypatch.setattr(spec, "declared", lambda: [plan])
    plan.extra.update(answers=answers, starts=starts)
    return plan


def _age(settings, key, hours):
    """Make the repetition `hours` old, as if it had been set up earlier."""
    old = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="seconds")
    with Database(settings.database_url) as db, db.conn:
        db.conn.execute("UPDATE schedule_plans SET created_at = %s, last_started_at = NULL "
                        "WHERE plan_key = %s", (old, key))


def test_a_repetition_that_is_due_starts_one_run_and_not_another_until_its_time(settings, repeatable):
    with Database(settings.database_url) as db:
        db.save_repeat("proba.praca", "co 6h", "")
    _age(settings, "proba.praca", 30)
    assert scheduler.tick_repeats(settings) == [41]
    assert scheduler.tick_repeats(settings) == []
    assert repeatable.extra['starts'] == [False]
    with Database(settings.database_url) as db:
        row = db.repeat_of("proba.praca")
    assert row["last_run_id"] == 41 and row["last_started_at"]


def test_a_repetition_not_yet_due_does_not_start(settings, repeatable):
    with Database(settings.database_url) as db:
        db.save_repeat("proba.praca", "co 6h", "")
    assert scheduler.tick_repeats(settings) == []
    assert repeatable.extra['starts'] == []


def test_a_run_that_could_not_start_is_asked_again_and_the_reason_is_kept(settings, repeatable):
    repeatable.extra['answers'][0] = (None, "wstrzymane")
    with Database(settings.database_url) as db:
        db.save_repeat("proba.praca", "co 1h", "")
    _age(settings, "proba.praca", 5)
    assert scheduler.tick_repeats(settings) == []
    with Database(settings.database_url) as db:
        assert db.repeat_of("proba.praca")["last_note"] == "wstrzymane"
    repeatable.extra['answers'][0] = (42, None)
    assert scheduler.tick_repeats(settings) == [42]
    assert len(repeatable.extra['starts']) == 2


def test_a_switched_off_repetition_and_an_unknown_plan_are_left_alone(settings, repeatable):
    with Database(settings.database_url) as db:
        db.save_repeat("proba.praca", "co 1h", "")
        db.save_repeat("nie.ma", "co 1h", "")
        db.set_repeat_enabled("proba.praca", False)
    _age(settings, "proba.praca", 9)
    _age(settings, "nie.ma", 9)
    assert scheduler.tick_repeats(settings) == []
    assert repeatable.extra['starts'] == []


def test_a_repetition_waits_for_its_window_of_hours(settings, repeatable):
    with Database(settings.database_url) as db:
        db.save_repeat("proba.praca", "co 1h", "1-6")
    _age(settings, "proba.praca", 9)
    noon = datetime.now(timezone.utc)
    # The repetition was set up 9 hours ago by the real clock, so the local moments asked about
    # must lie after that: tomorrow, whenever the suite is run (a fixed date goes stale).
    tomorrow = noon.astimezone().replace(tzinfo=None, minute=0, second=0, microsecond=0) + timedelta(days=1)
    assert scheduler.tick_repeats(settings, noon, tomorrow.replace(hour=12)) == []
    assert scheduler.tick_repeats(settings, noon, tomorrow.replace(hour=3)) == [41]


def test_saving_the_same_rhythm_again_keeps_the_last_start_and_its_term(settings, repeatable):
    with Database(settings.database_url) as db:
        db.save_repeat("proba.praca", "co 6h", "")
    _age(settings, "proba.praca", 30)
    assert scheduler.tick_repeats(settings) == [41]
    with Database(settings.database_url) as db:
        started = db.repeat_of("proba.praca")["last_started_at"]
        db.save_repeat("proba.praca", "co 6h", "1-6")      # only the window changes
        assert db.repeat_of("proba.praca")["last_started_at"] == started
        db.save_repeat("proba.praca", "co 12h", "1-6")     # a new rhythm counts from now
        assert db.repeat_of("proba.praca")["last_started_at"] is None


def test_a_refusal_from_a_server_that_lost_the_claim_does_not_cover_the_start(settings):
    with Database(settings.database_url) as db:
        db.save_repeat("proba.praca", "co 1h", "")
        seen = db.repeat_of("proba.praca")["last_started_at"]
        db.repeat_started("proba.praca", 7)                 # another server got there first
        db.repeat_not_started("proba.praca", "poprzedni przebieg jeszcze trwa", seen=seen)
        assert db.repeat_of("proba.praca")["last_note"] == ""


def test_a_repetition_of_a_plan_that_is_switched_off_waits_without_asking_it_to_start(
        settings, repeatable):
    repeatable.state = lambda db, s: spec.PlanState(spec.OFF, why="pobieranie jest wyłączone")
    with Database(settings.database_url) as db:
        db.save_repeat("proba.praca", "co 1h", "")
    _age(settings, "proba.praca", 5)
    assert scheduler.tick_repeats(settings) == []
    assert repeatable.extra['starts'] == []
    with Database(settings.database_url) as db:
        assert "pobieranie jest wyłączone" in db.repeat_of("proba.praca")["last_note"]
    page = _client(settings).get("/harmonogram").text
    assert "z ręcznego" not in page and "czeka na włączenie" in page


def test_a_plan_without_a_start_is_never_repeated_even_if_a_row_asks(settings, monkeypatch):
    plan = spec.Plan(key="proba.reczna", title="Ręczna", detail=".", cyclable=True, module="proba")
    monkeypatch.setattr(spec, "declared", lambda: [plan])
    with Database(settings.database_url) as db:
        db.save_repeat("proba.reczna", "co 1h", "")
    _age(settings, "proba.reczna", 9)
    assert scheduler.tick_repeats(settings) == []


def test_a_plan_the_module_drives_itself_is_asked_no_oftener_than_it_says(settings, monkeypatch):
    asked: list[int] = []
    plan = spec.Plan(key="proba.sama", title="Sama", detail=".", mode=spec.AUTO,
                     tick=lambda s: asked.append(1) or 5, every_s=3600.0, module="proba")
    monkeypatch.setattr(spec, "declared", lambda: [plan])
    scheduler._last_tick.pop("proba.sama", None)
    assert scheduler.tick(settings) == [5]
    assert scheduler.tick(settings) == []
    assert asked == [1]


# --- the page -------------------------------------------------------------

def _client(settings, host="127.0.0.1"):
    return TestClient(create_app(settings, host=host), follow_redirects=False)


def test_the_page_lists_every_plan_with_how_it_starts(settings, repeatable):
    page = _client(settings).get("/harmonogram")
    assert page.status_code == 200
    assert "Praca na próbę" in page.text and "gdy klikniesz" in page.text
    assert "Uruchamiaj cyklicznie" in page.text


def test_the_core_lists_its_own_manual_work_too(settings):
    page = _client(settings).get("/harmonogram").text
    assert "Import i aktualizacja aktu" in page and "gdy klikniesz" in page


def test_a_repetition_set_on_the_page_turns_a_manual_plan_into_an_auto_one(settings, repeatable):
    client = _client(settings)
    answer = client.post("/harmonogram/proba.praca/powtarzaj",
                         data={"rytm": "0 2 * * *", "wlasny": "", "okno": "1-6"})
    assert answer.status_code == 303 and "zapisano" in answer.headers["location"]
    page = client.get("/harmonogram").text
    assert "ustawiony przez Ciebie" in page and "codziennie o 02:00" in page
    client.post("/harmonogram/proba.praca/powtarzanie/usun")
    with Database(settings.database_url) as db:
        assert db.repeat_of("proba.praca") is None
    assert "ustawiony przez Ciebie" not in client.get("/harmonogram").text


def test_a_wrong_entry_is_answered_with_the_reason_and_nothing_is_saved(settings, repeatable):
    client = _client(settings)
    answer = client.post("/harmonogram/proba.praca/powtarzaj",
                         data={"rytm": "0 2 * * *", "wlasny": "kiedyś tam", "okno": ""})
    assert answer.status_code == 303 and "blad" in answer.headers["location"]
    with Database(settings.database_url) as db:
        assert db.repeat_of("proba.praca") is None


def test_a_plan_the_module_does_not_allow_to_repeat_is_refused(settings, monkeypatch):
    plan = spec.Plan(key="proba.tylko", title="Tylko ręcznie", detail=".", start=lambda s, m: (1, None),
                     module="proba", module_label="Próba")
    monkeypatch.setattr(spec, "declared", lambda: [plan])
    answer = _client(settings).post("/harmonogram/proba.tylko/powtarzaj",
                                    data={"rytm": "0 2 * * *"})
    assert answer.status_code == 400


def test_a_server_open_to_the_network_only_shows_the_plans(settings, repeatable):
    client = _client(settings, host="0.0.0.0")
    assert client.get("/harmonogram").status_code == 200
    assert client.post("/harmonogram/proba.praca/uruchom").status_code == 403
    assert client.post("/harmonogram/proba.praca/powtarzaj", data={"rytm": "0 2 * * *"}).status_code == 403


def test_run_now_goes_to_the_run_and_a_refusal_says_why(settings, repeatable):
    client = _client(settings)
    answer = client.post("/harmonogram/proba.praca/uruchom")
    assert answer.headers["location"] == "/importy/41" and repeatable.extra['starts'] == [True]
    repeatable.extra['answers'][0] = (None, "wstrzymane")
    refused = client.post("/harmonogram/proba.praca/uruchom")
    assert refused.headers["location"].startswith("/harmonogram?blad=")


def test_the_limit_page_sits_in_the_tasks_tabs_and_leads_to_the_rhythm(settings):
    """The limit on parallel jobs is a tab of the tasks area ("Rytm i limity"), not of the settings."""
    page = _client(settings).get("/ustawienia/kolejka").text
    assert 'href="/harmonogram"' in page and "Rytm i limity</strong>" in page
    # The header's "Ustawienia" may itself lead to the module panel (a copy with few
    # modules has no other settings page); the tab of the tasks area must not add a second.
    assert page.count('href="/ustawienia/moduly"') <= 1


# --- the verdict: does it run by itself, and if not, what to do --------------

@pytest.fixture
def needing(monkeypatch):
    """An automatic plan that needs a switch; `flag` is the switch, `enable` flips it."""
    flag = {"on": False}
    plan = spec.Plan(
        key="proba.auto", title="Praca samoczynna", detail="Sprawdzian.", mode=spec.AUTO,
        state=lambda db, s: spec.PlanState(spec.READY if flag["on"] else spec.OFF, spec.AUTO,
                                           why="" if flag["on"] else "wyłączone"),
        needs=lambda db, s: [spec.Need("Pobieranie włączone", flag["on"],
                                       how="Włącz pobieranie.", link="/ustawienia")],
        enable=lambda db, s: flag.update(on=True), module="proba", module_label="Próba")
    monkeypatch.setattr(spec, "declared", lambda: [plan])
    return flag


def test_an_automatic_plan_missing_a_condition_says_what_to_do_and_offers_one_button(settings, needing):
    page = _client(settings).get("/harmonogram").text
    assert "Nie działa samo. Brakuje: pobieranie włączone." in page
    assert "Włącz pobieranie." in page and "Włącz automat" in page
    assert "rzecz nie działa sama" in page


def test_the_one_button_switches_on_what_is_missing_and_the_page_then_says_it_runs(settings, needing):
    client = _client(settings)
    answer = client.post("/harmonogram/proba.auto/automat", data={"wroc": "/harmonogram"})
    assert answer.status_code == 303 and "zapisano" in answer.headers["location"]
    assert needing["on"]
    page = client.get("/harmonogram").text
    assert "Działa samo." in page and "Włącz automat" not in page
    assert "Wszystko, co ma działać samo, działa." in page


def test_the_button_returns_only_to_a_path_of_this_server(settings, needing):
    answer = _client(settings).post("/harmonogram/proba.auto/automat", data={"wroc": "//zlosliwy.example/x"})
    assert answer.headers["location"].startswith("/harmonogram?")


def test_the_button_is_refused_on_a_server_open_to_the_network(settings, needing):
    answer = _client(settings, host="0.0.0.0").post("/harmonogram/proba.auto/automat")
    assert answer.status_code == 403 and not needing["on"]


def test_a_plan_a_person_held_says_so_and_how_to_resume():
    plan = spec.Plan(key="proba.x", title="X", detail=".", mode=spec.AUTO)
    held = spec.PlanState(spec.PAUSED, spec.AUTO)
    from polish_law_toolkit.plans import view
    said = view.verdict(plan, held, spec.AUTO, [])
    assert said["level"] == "paused" and said["fix"] == "resume" and "Wstrzymane przez Ciebie" in said["text"]


def test_work_that_is_manual_by_design_says_nothing_needs_switching_on(settings, repeatable):
    page = _client(settings).get("/harmonogram").text
    assert "Rusza po kliknięciu. Możesz ustawić cykl" in page
    assert "Włącz automat" not in page
