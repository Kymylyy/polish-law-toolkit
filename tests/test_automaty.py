"""The page "Automaty": the same five steps and the same answer for every module."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from polish_law_toolkit import modules, stages
from polish_law_toolkit.config import Settings, load_overrides
from polish_law_toolkit.db import Database
from polish_law_toolkit.web.app import create_app


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    return made


def _client(settings, host="127.0.0.1"):
    return TestClient(create_app(settings, host=host), follow_redirects=False)


def test_every_module_with_a_pipeline_reports_all_five_steps_in_order(settings):
    with Database(settings.database_url) as db:
        found = stages.overview(db, settings)
    assert found, "no module declares a pipeline"
    for m in found:
        assert [s["key"] for s in m["steps"]] == [k for k, _ in stages.STEPS]
        assert {s["driver"] for s in m["steps"]} <= set(stages.DRIVERS)


def test_a_pipeline_names_only_steps_and_drivers_the_core_knows():
    for module in modules.present():
        for step, driver, _plan, _what in module.pipeline:
            assert step in stages.LABELS, (module.name, step)
            assert driver in stages.DRIVERS and driver != stages.NA, (module.name, driver)


def test_the_overview_page_lists_the_modules_and_the_recommended_button(settings):
    page = _client(settings).get("/automaty")
    assert page.status_code == 200
    assert "Czy wszystko przetwarza się samo?" in page.text
    assert "Włącz wszystkie zalecane automaty" in page.text
    assert "Program sam" in page.text and "Robi:" in page.text












