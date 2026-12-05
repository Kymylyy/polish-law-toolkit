"""Switching modules on and off, installing them and taking their data away.

`/ustawienia/moduly` (docs/plan-modularyzacji.md, §6) changes a module's
state in the database, and every server on that database follows within
seconds - no restart.  What these tests hold it to, one promise each:

* switching a module off closes its pages and switching it on opens them
  again, and a module behind its head does not keep the server from starting;
* nothing is changed for a request that did not come over loopback.

The file is the core's: the panel is.  What installing, switching off and
removing do to the pages and tables of a module that is not in every copy
is tested in that module's own directory (`test_modules_panel_*.py`).
"""

from __future__ import annotations

import threading

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, pool, text
from polish_law_toolkit import modules
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database, schema
from polish_law_toolkit.db.engine import check_database_ready
from polish_law_toolkit.modules import actions, state
from polish_law_toolkit.web.app import create_app

pytestmark = pytest.mark.core


@pytest.fixture(autouse=True)
def no_copy(monkeypatch):
    """`kopia` is `pg_dump` of the database; here the database is thrown away."""
    monkeypatch.setattr(actions, "_backup", lambda settings: (lambda: None))


def _execute(url: str, sql: str, params: dict | None = None) -> None:
    engine = create_engine(url, poolclass=pool.NullPool)
    try:
        with engine.begin() as conn:
            conn.execute(text(sql), params or {})
    finally:
        engine.dispose()


def _client(url, tmp_path, host="127.0.0.1"):
    settings = Settings(root=tmp_path, database_url=url)
    return TestClient(create_app(settings, host=host))


def test_a_module_behind_its_head_does_not_keep_the_server_from_starting(
        blank_database, tmp_path):
    url = blank_database()
    schema.migrate(url)
    _execute(url, "UPDATE alembic_version_unified SET version_num = 'u0000'")

    check_database_ready(url)                                   # does not raise
    with Database(url) as db:
        assert state.read(db)["unified"].state == state.OUTDATED
    client = _client(url, tmp_path)
    assert client.get("/ujednolicone").status_code == 404
    assert client.get("/").status_code == 200
    assert "Aktualizuj schemat" in client.get("/ustawienia/moduly").text


def test_the_core_still_stops_the_server_when_it_is_behind(blank_database):
    url = blank_database()
    schema.migrate(url)
    _execute(url, "UPDATE alembic_version_core SET version_num = 'c0002'")
    with pytest.raises(Exception, match="Rdzeń"):
        check_database_ready(url)


def test_a_change_asked_for_over_the_network_is_refused(blank_database, tmp_path):
    url = blank_database()
    schema.migrate(url)
    client = _client(url, tmp_path, host="0.0.0.0")
    answer = client.post("/ustawienia/moduly/unified/wylacz")
    assert answer.status_code == 403
    assert "python -m polish_law_toolkit moduly wylacz unified" in answer.text
    with Database(url) as db:
        assert state.read(db)["unified"].state == state.ACTIVE
    assert "moduly wylacz unified" in client.get("/ustawienia/moduly").text


def test_a_switched_off_module_takes_its_contributions_with_it(blank_database, tmp_path):
    """The registry asks the database: an inactive module adds no stage, no
    card, no column - the same as one whose directory is absent."""
    url = blank_database()
    schema.migrate(url)
    state.install_source(url)
    from polish_law_toolkit.full_import import stage_names

    assert "ujednolicony" in stage_names()
    actions.perform(url, "unified", actions.DISABLE)
    assert "ujednolicony" not in stage_names()
    assert not modules.is_active("unified")
    actions.perform(url, "unified", actions.ENABLE)
    assert modules.is_active("unified")


def test_only_removing_a_modules_data_is_drawn_red_switching_it_off_is_not(blank_database, tmp_path):
    """Switching off keeps the data and is undone by a click; a column of red
    buttons made the one that deletes look like all the others."""
    url = blank_database()
    schema.migrate(url)
    state.install_source(url)
    page = _client(url, tmp_path).get("/ustawienia/moduly").text
    off = page.split('/unified/wylacz"', 1)[1].split("</form>", 1)[0]

    assert 'class="ghost"' in off and 'class="warn"' not in off


def test_every_module_card_says_what_licence_the_module_is_under(blank_database, tmp_path):
    url = blank_database()
    schema.migrate(url)
    state.install_source(url)
    page = _client(url, tmp_path).get("/ustawienia/moduly").text
    assert "Licencja: Apache 2.0" in page and 'href="/licencje"' in page
