"""The button that refetches the whole library from scratch.

What is worth pinning here is the same as for its neighbour on the front
page, "Przetwórz od nowa" (`test_web_przetworz.py`): the sweep must be
claimable once, and it must not be reported as - or block - the other two
library-wide questions this application already asks (a metadata sweep, a
reprocess).  The warning text is the feature, not decoration around it: this
button is the one that actually re-downloads everything.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from helpers.acts import store
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.jobs.acts.reprocess import WHOLE_LIBRARY
from polish_law_toolkit.jobs.acts.whole import RELOAD_LIBRARY
from polish_law_toolkit.web.app import create_app


@pytest.fixture
def make(tmp_path):
    def build(prepare=None):
        settings = Settings(root=tmp_path)
        settings.ensure_dirs()
        with Database(settings.database_url) as db:
            act_id, text_id, _units = store(db)
            if prepare:
                prepare(db, act_id, text_id)
            db.conn.commit()
        client = TestClient(create_app(settings))
        client.settings = settings
        return client
    return build


def test_the_reload_sweep_can_only_be_claimed_once(make):
    """It holds the import lock for hours; a second is the same work twice."""
    client = make()
    with Database(client.settings.database_url) as db:
        claim = db.claim_run("wszystkie akty", None, None, kind="update",
                             job="wczytaj_wszystko", target=RELOAD_LIBRARY)
        db.conn.commit()
        assert claim.started

    second = client.post("/wczytaj-wszystko", follow_redirects=False)
    assert second.status_code == 303
    assert second.headers["location"] == f"/importy/{claim.run_id}?juz_trwa=1"


def test_the_reload_sweep_does_not_block_or_get_blocked_by_the_others(make):
    """Three different questions about the collection, three different
    targets: none of them should be reported as, or wait behind, another."""
    client = make()
    with Database(client.settings.database_url) as db:
        db.claim_run("wszystkie akty", None, None, kind="update",
                     job="przetworz_wszystko", target=WHOLE_LIBRARY)
        db.claim_run("wszystkie akty", None, None, kind="eli", job="sprawdz",
                     target="wszystkie akty")
        db.conn.commit()
        blocked = db.running_run_for_target(RELOAD_LIBRARY, None)
    assert blocked is None


# ------------------------------------------- one text, fetched in the request
#
# `zakres=tylko-tekst` is the one import that does not become a job: it runs
# `import_act` inside the request.  It still claims the act, so what matters
# is that the claim is always let go of, and with the right verdict.


def _one_text(monkeypatch, outcome):
    """Stand `import_act` in for the network; record what it was asked."""
    from polish_law_toolkit.web.routes import imports as routes

    asked: list[dict] = []

    def import_act(reference, client, db, **kw):
        asked.append({"reference": reference, **kw})
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(routes, "import_act", import_act)
    return asked


def test_starting_over_on_one_text_fetches_it_again(make, monkeypatch):
    """`od_nowa` promises every file again, and for a single text passed
    nothing on at all - so it re-read the copy on disk, the very `U` the
    Kancelaria had republished since under the same name."""
    asked = _one_text(monkeypatch, {"error": "stop", "failed_stage": "download"})
    client = make()
    client.post("/import", data={"reference": "DU/1992/86", "zakres": "tylko-tekst",
                                 "od_nowa": "1"}, follow_redirects=False)
    assert asked and asked[0]["refresh"] is True


def test_one_text_without_starting_over_trusts_the_cache(make, monkeypatch):
    asked = _one_text(monkeypatch, {"error": "stop", "failed_stage": "download"})
    client = make()
    client.post("/import", data={"reference": "DU/1992/86", "zakres": "tylko-tekst"},
                follow_redirects=False)
    assert asked and asked[0]["refresh"] is False
