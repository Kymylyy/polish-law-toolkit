"""The steps a act passes through, reported the way every module reports them."""

from __future__ import annotations

import pytest

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.modules.unified import stages


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    return made


def test_a_text_listed_but_not_yet_fetched_is_known_and_waits_for_the_download(settings):
    with Database(settings.database_url) as db:
        flows = stages.flows(db, [1, 2])
    assert set(flows) == set([1, 2])
    for flow in flows.values():
        assert [(s.key, s.state) for s in flow] == [("znany", "done"), ("pobrany", "todo")]
        assert flow[1].todo
