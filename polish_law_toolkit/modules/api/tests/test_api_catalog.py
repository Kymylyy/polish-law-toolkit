"""The API module: it mounts what the modules offer and lists every route under /api."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from helpers.acts import store
from polish_law_toolkit import modules
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.web.app import create_app


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    return made


@pytest.fixture
def client(settings):
    return TestClient(create_app(settings))


def test_the_catalog_groups_every_route_by_the_service_that_offers_it(client):
    catalog = client.get("/api").json()
    by_name = {s["nazwa"]: s for s in catalog["uslugi"]}
    assert {"rdzen", "unified", "eksport"} <= set(by_name)
    assert by_name["rdzen"]["modul"] is None and by_name["unified"]["modul"] == "unified"
    paths = {r["sciezka"] for r in by_name["eksport"]["trasy"]}
    assert "/api/eksport/{publisher}/{year}/{position}/jednostki" in paths
    assert "/api/acts" in {r["sciezka"] for r in by_name["rdzen"]["trasy"]}
    assert catalog["openapi"] == "/api/openapi.json"


def test_no_route_under_api_is_left_out_of_the_catalog_or_without_a_description(client):
    catalog = client.get("/api").json()
    listed = {r["sciezka"] for s in catalog["uslugi"] for r in s["trasy"]}
    served = {path for path in client.app.openapi()["paths"] if path.startswith("/api") and path != "/api"}
    assert served == listed
    missing = [r["sciezka"] for s in catalog["uslugi"] for r in s["trasy"] if not r["opis"]]
    assert not missing, f"trasy bez opisu (pierwszy wiersz docstringu): {missing}"


def test_a_service_of_a_module_switched_off_answers_404_and_leaves_the_catalog(client, settings, monkeypatch):
    with Database(settings.database_url) as db:
        store(db)
    assert client.get("/api/eksport/DU/1992/86").status_code == 200
    real = modules.active
    monkeypatch.setattr(modules, "active", lambda: tuple(m for m in real() if m.name != "eksport"))
    assert client.get("/api/eksport/DU/1992/86").status_code == 404
    names = [s["nazwa"] for s in client.get("/api").json()["uslugi"]]
    assert "eksport" not in names and "unified" in names


def test_a_service_with_a_taken_name_is_refused_and_said(monkeypatch):
    from polish_law_toolkit.modules.api import hooks
    from polish_law_toolkit.modules.api.web import api as mount

    clash = modules.Module(name="clash", label="x", description="x",
                           contributes=(("api.services", "clash:services"),))
    monkeypatch.setattr(modules, "present", lambda: (clash,))
    monkeypatch.setattr(modules, "load", lambda spec: lambda: [
        hooks.Service("acts", "Zajęta", "x", "polish_law_toolkit.modules.unified.web.api")])
    services, refused = mount.collect(deps=None)
    assert not services and any("acts" in line for line in refused)


def test_a_service_that_fails_to_load_is_left_out_and_said_and_the_others_stay(monkeypatch):
    from polish_law_toolkit.modules.api import hooks
    from polish_law_toolkit.modules.api.web import api as mount

    broken = modules.Module(name="broken", label="x", description="x",
                            contributes=(("api.services", "broken:services"),))
    good = modules.Module(name="good", label="x", description="x",
                          contributes=(("api.services", "good:services"),))
    answers = {"broken:services": lambda: 1 / 0,
               "good:services": lambda: [hooks.Service("dobra", "Dobra", "x", "polish_law_toolkit.modules.unified.web.api")]}
    monkeypatch.setattr(modules, "present", lambda: (broken, good))
    monkeypatch.setattr(modules, "load", lambda spec: answers[spec])
    monkeypatch.setattr("polish_law_toolkit.modules.unified.web.api.router", lambda deps: "router")

    services, refused = mount.collect(deps=None)

    assert [service.name for _module, service, _router in services] == ["dobra"]
    assert any("broken" in line and "ZeroDivisionError" in line for line in refused)


def test_the_api_link_is_in_the_tools_menu_while_the_module_is_active():
    from polish_law_toolkit.web.routes.home import tools

    assert "/api" in [link["href"] for link in tools()]


def test_the_api_link_is_not_in_the_tools_menu_when_the_module_is_not_installed(monkeypatch):
    from polish_law_toolkit.web.routes.home import tools

    monkeypatch.setattr(modules, "active", lambda: tuple(m for m in modules.present() if m.name != "api"))
    assert "/api" not in [link["href"] for link in tools()]


def test_a_browser_asking_for_the_api_gets_a_page_of_the_interface_and_a_program_still_gets_json(client):
    page = client.get("/api", headers={"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"})
    assert page.headers["content-type"].startswith("text/html")
    assert "<h1>API dla programistów</h1>" in page.text
    assert "/api/acts" in page.text and "/api/openapi.json" in page.text
    assert 'href="/"' in page.text                      # the program's own header, a way back
    assert client.get("/api").json()["openapi"] == "/api/openapi.json"
