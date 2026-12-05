"""A module that cannot be used is left out and said so; the others go on.

`moduly lista` and `migrate` are what one repairs a module with, so a typo in
one descriptor must not stop them (docs/plan-modularyzacji.md, §5.1).  The
directories here are made in a temporary place the registry is pointed at,
never in the package.
"""

from __future__ import annotations

import sys

import pytest

from polish_law_toolkit import modules

GOOD = ("from polish_law_toolkit.modules import Module\n"
        "MODULE = Module(name={name!r}, label='x', description='x'{extra})\n")


@pytest.fixture
def fake_modules(tmp_path, monkeypatch):
    """Point the registry at a directory of made-up modules, then put it back."""
    def make(**sources: str) -> None:
        for name, source in sources.items():
            (tmp_path / name).mkdir()
            (tmp_path / name / "__init__.py").write_text("")
            (tmp_path / name / "module.py").write_text(source)

    monkeypatch.setattr(modules, "_HERE", tmp_path)
    monkeypatch.setattr(modules, "__path__", [*modules.__path__, str(tmp_path)])
    monkeypatch.delenv(modules.ENV, raising=False)
    modules.reset()
    yield make
    for name in list(sys.modules):
        if name.startswith("polish_law_toolkit.modules.fk"):
            del sys.modules[name]
    monkeypatch.undo()
    modules.reset()


def test_a_descriptor_that_does_not_import_is_left_out_and_the_others_are_found(fake_modules):
    fake_modules(fkgood=GOOD.format(name="fkgood", extra=""),
                 fkbad="raise ImportError('boom')\n")

    assert modules.names() == ("fkgood",)
    assert "ImportError: boom" in modules.broken()["fkbad"]


def test_a_module_that_names_itself_otherwise_than_its_directory_is_left_out(fake_modules):
    fake_modules(fkgood=GOOD.format(name="fkgood", extra=""),
                 fkother=GOOD.format(name="somethingelse", extra=""))

    assert modules.names() == ("fkgood",)
    assert "nazwa jego katalogu" in modules.broken()["fkother"]


def test_a_module_that_requires_one_that_is_broken_is_left_out_with_it(fake_modules):
    fake_modules(fkbad="raise ImportError('boom')\n",
                 fkneeds=GOOD.format(name="fkneeds", extra=", requires=('fkbad',)"),
                 fkfine=GOOD.format(name="fkfine", extra=""))

    assert modules.names() == ("fkfine",)
    assert set(modules.broken()) == {"fkbad", "fkneeds"}


def test_a_module_that_requires_one_left_out_for_its_hooks_is_left_out_with_it(fake_modules):
    """`hooks.check` comes after the round of `requires`; what leans on its outcast goes too."""
    fake_modules(fkowner=GOOD.format(name="fkowner", extra=""),
                 fkhooks=GOOD.format(name="fkhooks", extra=(
                     ", requires=('fkowner',), contributes=(('fkowner.nothing', 'x:y'),)")),
                 fkneeds=GOOD.format(name="fkneeds", extra=", requires=('fkhooks',)"))

    assert modules.names() == ("fkowner",)
    assert "nie ogłasza" in modules.broken()["fkhooks"]
    assert "fkhooks" in modules.broken()["fkneeds"]
