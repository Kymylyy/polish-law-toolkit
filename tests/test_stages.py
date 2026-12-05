"""The path of a text through the application: five steps, the same for every module."""

from __future__ import annotations

import pytest

from polish_law_toolkit import stages
from polish_law_toolkit.stages import DONE, ERROR, HUMAN, NA, PARTIAL, TODO, Stage

pytestmark = pytest.mark.core


def test_a_step_a_module_does_not_report_is_not_applicable_and_the_order_is_fixed():
    full = stages.complete([Stage("pobrany", DONE), Stage("znany", DONE)])
    assert [s.key for s in full] == ["znany", "pobrany", "odczytany", "sprawdzony", "przejrzany"]
    assert [s.state for s in full] == [DONE, DONE, NA, NA, NA]


def test_the_summary_names_the_first_step_that_is_not_done_and_skips_the_ones_that_do_not_apply():
    said = stages.summary([Stage("znany", DONE), Stage("pobrany", DONE),
                           Stage("odczytany", TODO, todo="Pobrany PDF czeka na odczyt.")])
    assert said["current"] == "odczytany" and said["level"] == TODO
    assert said["text"] == "następny etap: odczytany" and said["next"] == "Pobrany PDF czeka na odczyt."


def test_a_text_with_nothing_left_is_ready_and_a_step_for_a_person_is_said_so():
    assert stages.summary([Stage("znany", DONE), Stage("pobrany", DONE)])["text"] == "Gotowy"
    waiting = stages.summary([Stage("znany", DONE), Stage("przejrzany", HUMAN, todo="Potwierdź.")])
    assert waiting["level"] == HUMAN and waiting["text"].startswith("czeka na Ciebie:")


def test_a_failed_step_is_named_as_an_error_before_later_steps():
    said = stages.summary([Stage("znany", DONE), Stage("pobrany", ERROR), Stage("odczytany", PARTIAL)])
    assert said["level"] == ERROR and "pobrany" in said["text"]
