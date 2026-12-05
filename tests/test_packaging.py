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
