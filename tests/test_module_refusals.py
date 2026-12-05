"""A command or a job of a module that is not active is refused in words.

The pages of a module stand behind a gate (`web/gate.py`); a command or a job
of the same module went straight to its tables and ended in a traceback about a
relation that is not there.  The module is picked from what is present and not
part of the basic installation, so that the tests hold wherever some are absent.
"""

from __future__ import annotations

import pytest

from polish_law_toolkit import cli, modules
from polish_law_toolkit.cli.parser import COMMAND_OWNER, build_parser
from polish_law_toolkit.db import schema
from polish_law_toolkit.jobs import worker


def _optional():
    """A module present that a fresh database does not install, with a command and a job."""
    build_parser()
    for module in modules.present():
        commands = [name for name, owner in COMMAND_OWNER.items() if owner == module.name]
        jobs = [name for name, owner in worker._job_owners().items() if owner == module.name]
        if not module.base and commands and jobs:
            return module, commands[0], jobs[0]
    pytest.skip("no module that is both optional and has a command and a job here")


@pytest.fixture
def fresh(blank_database, monkeypatch):
    url = blank_database()
    schema.migrate(url)
    monkeypatch.setenv("POLISH_LAW_TOOLKIT_DATABASE_URL", url)
    yield url
    modules.use_state(None)


def test_a_command_of_a_module_that_is_not_installed_is_refused_in_words(fresh, capsys):
    module, command, _job = _optional()

    code = cli.main([command, *_arguments_of(command)])

    said = capsys.readouterr().out
    assert code == 1
    assert module.label in said and "moduly zainstaluj" in said


def test_a_command_of_the_core_is_not_asked_about_modules(fresh, capsys):
    assert cli.main(["moduly", "lista"]) == 0
    assert "nie jest teraz czynny" not in capsys.readouterr().out


def test_a_job_of_a_module_that_is_not_installed_is_refused_by_the_worker(fresh):
    from polish_law_toolkit.config import Settings
    from polish_law_toolkit.modules.state import install_source

    _module, _command, job = _optional()
    install_source(fresh)

    with pytest.raises(RuntimeError, match="nie jest teraz czynny"):
        worker.build_body(Settings(database_url=fresh), {"job": job, "run_id": 1})


def _arguments_of(command: str) -> list[str]:
    """The shortest arguments the parser accepts for a command: its first subcommand, if it has any."""
    sub = build_parser()._subparsers._group_actions[0].choices[command]
    for action in sub._actions:
        if getattr(action, "choices", None) and not isinstance(action.choices, range):
            return [next(iter(action.choices))]
    return []
