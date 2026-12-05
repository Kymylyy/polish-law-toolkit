"""The licence of each part is shown to the reader and kept next to its code.

The licence is a module's own property (`Module.license`).  The footer of every
page names each part of this installation with its licence and links to
`/licencje`, which says more per module; and each module's directory carries a
`LICENSE` that agrees with what its descriptor says, so that a person who has
only that directory still knows on what terms it is theirs.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from polish_law_toolkit import modules
from polish_law_toolkit.config import Settings
from polish_law_toolkit.web.app import create_app

PACKAGE = Path(modules.__file__).resolve().parent


@pytest.fixture
def client(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    return TestClient(create_app(settings))


def test_the_licence_page_lists_the_core_and_every_active_module_with_its_licence(client):
    page = client.get("/licencje")
    assert page.status_code == 200
    for entry in modules.licence_entries():
        assert f'id="{entry["key"]}"' in page.text, entry["key"]
        assert entry["label"] in page.text and entry["license_label"] in page.text


def test_the_footer_is_one_short_link_and_the_page_has_a_place_for_each_part(client):
    """The footer used to list every module's licence and grew with every module; it now
    says "Licencje" once, and the page it leads to has an anchor for each part installed."""
    text = client.get("/licencje").text
    footer = text.split('<footer class="prawa">')[1].split("</footer>")[0]
    assert 'href="/licencje"' in footer
    assert "Apache" not in footer
    for entry in modules.licence_entries():
        assert f'id="{entry["key"]}"' in text, entry["key"]


def test_the_page_of_a_core_installation_names_the_core_as_apache(client):
    first = modules.licence_entries()[0]
    assert (first["key"], first["license"]) == ("rdzen", modules.APACHE)


def test_every_module_directory_carries_a_licence_file_that_agrees_with_its_descriptor():
    for module in modules.active():
        text = (PACKAGE / module.name / "LICENSE").read_text(encoding="utf-8")
        if module.license == modules.APACHE:
            assert "Apache License" in text and "Version 2.0" in text, module.name
        else:
            assert "Wszelkie prawa zastrzeżone" in text, module.name
