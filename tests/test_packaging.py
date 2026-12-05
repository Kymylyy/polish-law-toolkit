"""The package metadata (`pyproject.toml`) and the licence at the root of the copy.

The metadata repeats the dependencies of `requirements.txt` because the file
a person installs from and the file the package declares must not drift: a
copy installed from a tag would otherwise run with other libraries than the
ones the suite was run with.
"""

from __future__ import annotations

import re
import shutil
import tomllib
from pathlib import Path

import pytest

from polish_law_toolkit import __version__, publication

pytestmark = pytest.mark.core

ROOT = Path(__file__).resolve().parents[1]


def _normal(requirement: str) -> str:
    return re.sub(r"\s+", "", requirement.replace('"', "'")).lower()


def _requirements() -> set[str]:
    runtime = (ROOT / "requirements.txt").read_text(encoding="utf-8").split("# Development")[0]
    lines = (line.split("  #")[0].split(" #")[0].strip() for line in runtime.splitlines())
    return {_normal(line) for line in lines if line and not line.startswith("#")}


def test_the_package_declares_the_dependencies_requirements_txt_lists():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert {_normal(dep) for dep in project["dependencies"]} == _requirements()


def test_the_package_takes_its_version_from_the_code():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "version" in config["project"]["dynamic"]
    assert config["tool"]["setuptools"]["dynamic"]["version"] == {"attr": "polish_law_toolkit.__version__"}
    assert __version__


def test_the_licence_the_package_names_exists_and_is_the_apache_text():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    text = (ROOT / config["project"]["license"]["file"]).read_text(encoding="utf-8")
    assert "Apache License" in text and "Version 2.0" in text


@pytest.mark.skipif(shutil.which("git") is None or not (ROOT / ".git").exists(),
                    reason="the tree is read from git, and this copy is not a checkout")
def test_the_copy_carries_the_licence_at_its_root_where_the_notice_points(tmp_path):
    publication.build(tmp_path / "copy", [], revision=None)
    assert "Apache License" in (tmp_path / "copy" / "LICENSE").read_text(encoding="utf-8")


def test_a_fresh_database_gets_the_public_modules_without_anybody_installing_them(blank_database):
    """A copy installed from a tag has `api`, `eksport` and `harvest` and starts on an empty
    database: they must be there and on, not waiting for `moduly zainstaluj`."""
    from polish_law_toolkit import modules
    from polish_law_toolkit.db import schema

    url = blank_database()
    schema.migrate(url)
    installed = set(schema.read_state(url)) - {"core"}
    for name in ("unified", "eksport", "api", "harvest"):
        assert modules.has(name) and name in installed


@pytest.mark.skipif(shutil.which("git") is None or not (ROOT / ".git").exists(),
                    reason="the tree is read from git, and this copy is not a checkout")
def test_the_interface_is_polish_in_the_source_and_english_in_the_copy(tmp_path, monkeypatch):
    from polish_law_toolkit import i18n

    monkeypatch.delenv("POLISH_LAW_TOOLKIT_LANGUAGE", raising=False)
    assert i18n.SHIPPED_LANGUAGE == "pl"
    publication.build(tmp_path / "copy", [], revision=None)
    copied = (tmp_path / "copy" / publication.LANGUAGE_FILE).read_text(encoding="utf-8")
    assert publication.PUBLIC_LANGUAGE_LINE in copied
    assert publication.SOURCE_LANGUAGE_LINE not in copied


def test_the_environment_chooses_the_language_a_newcomer_gets(monkeypatch):
    from polish_law_toolkit import i18n

    monkeypatch.setenv("POLISH_LAW_TOOLKIT_LANGUAGE", "en")
    assert i18n.choose(None) == "en" and i18n.choose("xx") == "en"
    assert i18n.choose("pl") == "pl"
    monkeypatch.setenv("POLISH_LAW_TOOLKIT_LANGUAGE", "klingon")
    assert i18n.choose(None) == i18n.SHIPPED_LANGUAGE


def test_the_english_command_words_reach_the_polish_commands():
    from polish_law_toolkit.cli.english import translate

    assert translate(["backup"]) == ["kopia"]
    assert translate(["modules", "install", "api"]) == ["moduly", "zainstaluj", "api"]
    assert translate(["consolidated", "favorites", "add", "DU/1992/86"]) == [
        "ujednolicone", "ulubione", "dodaj", "DU/1992/86"]
    assert translate(["download", "pause"]) == ["pobieranie", "pauza"]
    # The Polish words keep working, and what is not a command word is left alone.
    assert translate(["ujednolicone", "sprawdz", "status"]) == ["ujednolicone", "sprawdz", "status"]
    assert translate(["ai-export", "write", "--format", "jsonl"]) == [
        "eksport", "ai", "--format", "jsonl"]
    assert translate(["import", "Dz.U. 1992 nr 21 poz. 86"]) == ["import", "Dz.U. 1992 nr 21 poz. 86"]


def test_every_english_command_word_names_a_command_the_parser_knows():
    import argparse

    from polish_law_toolkit.cli.english import TREE
    from polish_law_toolkit.cli.parser import build_parser

    def commands(parser):
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                return action.choices
        return {}

    top = commands(build_parser())
    for polish, (_english, below) in TREE.items():
        if polish not in top:
            continue            # a module this installation does not have
        known = commands(top[polish])
        for sub in below:
            assert not known or sub in known, f"{polish} {sub}"
