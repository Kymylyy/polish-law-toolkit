"""The queue's size, set from the settings page instead of the environment.

The variable stays the starting value; what the page stores wins, and a new
size reaches the queue at once.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from polish_law_toolkit.config import Settings, read_overrides, settings_from_args
from polish_law_toolkit.jobs import import_lock
from polish_law_toolkit.web.app import create_app

pytestmark = pytest.mark.core


@pytest.fixture(autouse=True)
def restore_the_queue():
    before = import_lock.slots
    yield
    import_lock.configure(before)


def _client(tmp_path, host="127.0.0.1"):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    return settings, TestClient(create_app(settings, host=host), follow_redirects=False)


def test_the_page_shows_the_current_size_of_the_queue(tmp_path):
    settings, client = _client(tmp_path)
    page = client.get("/ustawienia/kolejka")
    assert page.status_code == 200
    assert 'name="parallel_jobs"' in page.text
    assert f'value="{settings.parallel_jobs}"' in page.text


def test_a_size_saved_on_the_page_applies_to_the_queue_without_a_restart(tmp_path):
    settings, client = _client(tmp_path)
    answer = client.post("/ustawienia/kolejka", data={"parallel_jobs": "5", "api_slots": "2"})
    assert answer.status_code == 303 and "zapisano=Zapisano." in answer.headers["location"]
    assert (settings.parallel_jobs, settings.api_slots) == (5, 2)
    assert import_lock.slots == 5
    assert read_overrides(settings) == {"parallel_jobs": 5, "api_slots": 2}


def test_what_the_page_stored_wins_over_the_environment_after_a_restart(tmp_path, monkeypatch):
    _, client = _client(tmp_path)
    client.post("/ustawienia/kolejka", data={"parallel_jobs": "3", "api_slots": "1"})
    monkeypatch.setenv("POLISH_LAW_TOOLKIT_ROWNOLEGLE_ZADANIA", "8")
    monkeypatch.setenv("POLISH_LAW_TOOLKIT_API_ROWNOLEGLE", "6")
    restarted = settings_from_args(tmp_path)
    assert (restarted.parallel_jobs, restarted.api_slots) == (3, 1)


def test_the_environment_is_the_starting_value_until_something_is_stored(tmp_path, monkeypatch):
    monkeypatch.setenv("POLISH_LAW_TOOLKIT_ROWNOLEGLE_ZADANIA", "8")
    assert settings_from_args(tmp_path).parallel_jobs == 8


@pytest.mark.parametrize("jobs, api", [("0", "4"), ("abc", "4"), ("99", "4"), ("2", "-1"), ("2", "x")])
def test_a_size_that_is_not_sensible_is_refused_and_nothing_is_stored(tmp_path, jobs, api):
    settings, client = _client(tmp_path)
    answer = client.post("/ustawienia/kolejka", data={"parallel_jobs": jobs, "api_slots": api})
    assert answer.status_code == 303 and "blad=" in answer.headers["location"]
    assert read_overrides(settings) == {}


def test_a_server_open_to_the_network_does_not_change_the_queue(tmp_path):
    settings, client = _client(tmp_path, host="0.0.0.0")
    answer = client.post("/ustawienia/kolejka", data={"parallel_jobs": "5", "api_slots": "2"})
    assert answer.status_code == 403
    assert read_overrides(settings) == {}
