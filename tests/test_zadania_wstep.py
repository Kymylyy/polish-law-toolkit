"""The pages of the "Zadania" area tell a newcomer what each one is for, in plain sentences.

Mikołaj found the area hard to read for somebody who does not know the program.  A first answer,
labels "Tu ustawisz / Tu zobaczysz" before two fragments, read to him as a form; each page now
opens with one sentence of what the program does by itself and what the person may do, and each
tab says in a few words what it answers.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from polish_law_toolkit.config import Settings, save_overrides
from polish_law_toolkit.web.app import create_app


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    return made


def _client(settings):
    return TestClient(create_app(settings), follow_redirects=False)


@pytest.mark.parametrize("path", ["/zadania", "/automaty", "/harmonogram", "/ustawienia/kolejka"])
def test_every_page_of_the_area_opens_with_a_plain_sentence_and_no_form_labels(settings, path):
    page = _client(settings).get(path).text
    assert '<p class="lead">' in page
    assert "Tu ustawisz" not in page and "Tu zobaczysz" not in page


def test_each_tab_of_the_area_says_in_a_few_words_what_it_answers(settings):
    page = _client(settings).get("/zadania").text
    bar = page[page.index('class="zadania-tabs"'):page.index("</nav>", page.index('class="zadania-tabs"'))]
    assert "co program robi teraz" in bar and "czy wszystko dzieje się samo" in bar
    assert "kiedy program pracuje sam" in bar
    assert 'aria-current="page"' in bar


def test_the_rhythm_page_shows_the_limits_and_whether_the_program_is_offline(settings):
    client = _client(settings)
    page = client.get("/harmonogram").text
    assert "Zadania naraz" in page and 'href="/ustawienia/kolejka"' in page
    assert "Tryb offline" in page and "nic nie pobiera z internetu" not in page
    save_overrides(settings, {"offline": 1})
    assert "nic nie pobiera z internetu" in client.get("/harmonogram").text


def test_the_overview_of_automats_says_in_words_who_does_each_step_without_a_legend(settings):
    page = _client(settings).get("/automaty").text
    assert 'class="sciezka"' in page
    assert "Robi:" in page and "Program sam" in page
    assert 'class="legenda-kto"' not in page and "PO POPRZEDNIM" not in page



def test_many_finished_runs_of_the_same_work_are_one_line_and_a_failure_keeps_its_own():
    from polish_law_toolkit.web.status import fold_series
    def item(n, status="ok", title="Pobieranie jednego pliku PDF"):
        return {"run": {"id": n, "title": title, "status": status, "origin": "manual",
                        "subject": f"DU/2000/{n}"}, "count": 1, "all": []}
    folded = fold_series([item(1), item(2), item(3), item(4, "error"), item(5), item(6)])
    assert len(folded) == 4
    assert [len(f["series"]) for f in folded] == [3, 0, 0, 0]
    assert folded[1]["run"]["status"] == "error"


def test_a_stored_utc_moment_is_said_in_local_time_as_today_or_yesterday(monkeypatch):
    from datetime import datetime, timezone
    from polish_law_toolkit.web.estimate import left_text, when_text
    monkeypatch.setenv("TZ", "Europe/Warsaw")
    import time
    time.tzset()
    now = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
    assert when_text("2026-12-05T09:44:00", now) == "dziś o 10:44"
    assert when_text("2026-12-04T22:30:00", now) == "wczoraj o 23:30"
    assert when_text("2026-12-01T08:05:00", now) == "1.12 o 9:05"
    assert when_text(None, now) == ""
    assert left_text({"left": "poniżej minuty"}) == "zaraz koniec"
    assert left_text({"left": "1 h 20 min"}) == "zostało ok. 1 h 20 min"
