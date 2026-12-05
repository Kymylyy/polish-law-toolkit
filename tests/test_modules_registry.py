"""The registry finds the modules by their directories, and nothing else.

`polish_law_toolkit.modules` is how the core learns which modules exist
(docs/plan-modularyzacji.md, §5.1).  These pin the three promises it makes:
a module is a directory with a descriptor and needs no entry anywhere else,
`POLISH_LAW_TOOLKIT_MODULY` narrows what is found as though the other directories were
absent, and what a module offers - here, its `Database` mixins - goes away
with it.
"""

from __future__ import annotations
from pathlib import Path

import pytest

from polish_law_toolkit import modules

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def narrowed(monkeypatch):
    """Narrow discovery for one test, and leave the registry as it found it."""
    def narrow(value: str | None) -> tuple[str, ...]:
        if value is None:
            monkeypatch.delenv(modules.ENV, raising=False)
        else:
            monkeypatch.setenv(modules.ENV, value)
        modules.reset()
        return modules.names()

    yield narrow
    # The run's own value back first, then the cache forgotten - the other
    # way round, a run narrowed from outside (`POLISH_LAW_TOOLKIT_MODULY=unified`)
    # would go on with every module present.
    monkeypatch.undo()
    modules.reset()


def test_every_directory_with_a_descriptor_is_a_module(narrowed):
    on_disk = {p.name for p in (ROOT / "polish_law_toolkit" / "modules").iterdir()
               if (p / "module.py").is_file()}
    assert set(narrowed(None)) == on_disk


def test_an_event_reaches_only_the_modules_listening_for_it(narrowed, monkeypatch):
    heard = []
    narrowed(None)
    monkeypatch.setattr(modules, "contributions", lambda point: iter(
        [(None, ("zapisano", "builtins:print")), (None, ("inne", "builtins:print"))]))
    monkeypatch.setattr(modules, "load", lambda spec: lambda **kw: heard.append(kw))
    modules.emit("zapisano", act_id=7)
    assert heard == [{"act_id": 7}]


def test_without_a_state_source_every_module_present_is_active(narrowed):
    narrowed(None)
    modules.use_state(None)
    assert modules.active() == modules.present()
