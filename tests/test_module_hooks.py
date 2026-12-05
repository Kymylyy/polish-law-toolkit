"""What a module offers to other modules, and what happens when nobody takes it up.

The registry is `modules/hooks.py`.  The modules here are made up in a temporary
directory the registry is pointed at (as in `test_modules_broken`), so the tests
hold in a copy of the package that has only some of the real ones.
"""

from __future__ import annotations

import pytest
from jinja2 import DictLoader, Environment

from polish_law_toolkit import modules
from polish_law_toolkit.modules import hooks
from polish_law_toolkit.web.hook_slot import hook_slot
from test_modules_broken import fake_modules   # noqa: F401 - the fixture

OWNER = '''
from polish_law_toolkit.modules import Module
MODULE = Module(name="fkowner", label="Właściciel", description="x",
                hook_points=(("rows", "data", None), ("shown", "slot", None),
                             ("done", "event", None)))
'''

LEANING = '''
from polish_law_toolkit.modules import Module
def rows(subjects):
    return {s: [f"{s}!"] for s in subjects}
def broken(subjects):
    raise RuntimeError("boom")
told = []
def listen(**payload):
    told.append(payload)
def listen_badly(**payload):
    raise RuntimeError("deaf")
MODULE = Module(name=NAME, label=LABEL, description="x", enhances=("fkowner",),
                contributes=CONTRIBUTES)
'''


def leaning(name: str, contributes: tuple, label: str | None = None) -> str:
    return (LEANING.replace("NAME", repr(name)).replace("LABEL", repr(label or name))
            .replace("CONTRIBUTES", repr(contributes)))


def test_a_contribution_to_a_data_point_is_asked_with_the_subjects_and_answers_for_all(fake_modules):
    fake_modules(fkowner=OWNER, fkone=leaning(
        "fkone", (("fkowner.rows", "polish_law_toolkit.modules.fkone.module:rows"),)))

    got = hooks.gather("fkowner.rows", ["a", "b"])

    assert [(m.name, v) for m, v in got] == [("fkone", {"a": ["a!"], "b": ["b!"]})]
    assert not got.problems


def test_a_contribution_that_raises_is_said_and_the_others_still_answer(fake_modules):
    fake_modules(
        fkowner=OWNER,
        fkbad=leaning("fkbad", (("fkowner.rows", "polish_law_toolkit.modules.fkbad.module:broken"),)),
        fkgood=leaning("fkgood", (("fkowner.rows", "polish_law_toolkit.modules.fkgood.module:rows"),)))

    got = hooks.gather("fkowner.rows", ["a"])

    assert [m.name for m, _ in got] == ["fkgood"]
    assert [(m.name, why) for m, why in got.problems] == [("fkbad", "RuntimeError: boom")]


def test_a_contribution_to_a_module_that_is_not_here_is_never_loaded_and_is_no_error(fake_modules):
    fake_modules(fkone=leaning("fkone", (("fkowner.rows", "polish_law_toolkit.modules.fkone.module:rows"),)))

    assert modules.names() == ("fkone",)
    assert not modules.broken()
    assert hooks.gather("fkowner.rows", ["a"]).results == []


def test_a_contribution_to_a_point_the_owner_does_not_offer_leaves_the_contributor_out(fake_modules):
    fake_modules(fkowner=OWNER, fkone=leaning(
        "fkone", (("fkowner.nothing", "polish_law_toolkit.modules.fkone.module:rows"),)))

    assert modules.names() == ("fkowner",)
    assert "nie ogłasza" in modules.broken()["fkone"]


def test_a_contribution_to_a_module_not_named_in_enhances_or_requires_leaves_the_contributor_out(fake_modules):
    stranger = leaning("fkstranger", (("fkowner.rows", "polish_law_toolkit.modules.fkstranger.module:rows"),))
    fake_modules(fkowner=OWNER, fkstranger=stranger.replace('enhances=("fkowner",),', ""))

    assert modules.names() == ("fkowner",)
    assert "requires ani w enhances" in modules.broken()["fkstranger"]


def test_nothing_counts_while_the_owner_or_the_contributor_is_switched_off(fake_modules):
    fake_modules(fkowner=OWNER, fkone=leaning(
        "fkone", (("fkowner.rows", "polish_law_toolkit.modules.fkone.module:rows"),)))
    try:
        modules.use_state(lambda: {"fkowner", "fkone"})
        assert hooks.gather("fkowner.rows", ["a"]).results
        modules.use_state(lambda: {"fkone"})
        assert hooks.gather("fkowner.rows", ["a"]).results == []
        modules.use_state(lambda: {"fkowner"})
        assert hooks.gather("fkowner.rows", ["a"]).results == []
    finally:
        modules.use_state(None)


def test_an_event_reaches_every_listener_and_one_that_fails_does_not_stop_the_rest(fake_modules):
    fake_modules(
        fkowner=OWNER,
        fkdeaf=leaning("fkdeaf", (("fkowner.done", "polish_law_toolkit.modules.fkdeaf.module:listen_badly"),)),
        fkhears=leaning("fkhears", (("fkowner.done", "polish_law_toolkit.modules.fkhears.module:listen"),)))

    failed = hooks.notify("fkowner.done", act="DU/1/1")

    from polish_law_toolkit.modules.fkhears import module as heard
    assert heard.told == [{"act": "DU/1/1"}]
    assert [(m.name, why) for m, why in failed] == [("fkdeaf", "RuntimeError: deaf")]


def test_a_slot_renders_each_contribution_and_replaces_one_that_fails_with_a_line(fake_modules):
    fake_modules(
        fkowner=OWNER,
        fkbad=leaning("fkbad", (("fkowner.shown", "bad.html"),), label="Zły"),
        fkgood=leaning("fkgood", (("fkowner.shown", "good.html"),)))
    env = Environment(loader=DictLoader({
        "page.html": "[{{ slot('fkowner.shown') }}]",
        "good.html": "<b>{{ who }}</b>",
        "bad.html": "{{ nothing.at.all.x() }}"}))
    env.globals["slot"] = hook_slot

    page = env.get_template("page.html").render(who="ok")

    assert "<b>ok</b>" in page
    assert "Nie udało się wczytać: Zły." in page
    assert page.startswith("[") and page.endswith("]")


def test_favorites_come_from_the_modules_active_and_are_empty_while_none_is(tmp_path):
    from polish_law_toolkit.config import Settings
    from polish_law_toolkit.db import Database

    with Database(Settings(root=tmp_path).database_url) as db:
        db.add_unified_favorite("DU/1992/86")
        db.conn.commit()
        assert modules.favorites(db) == {"DU/1992/86"}
        try:
            modules.use_state(lambda: set())
            assert modules.favorites(db) == set()
        finally:
            modules.use_state(None)
