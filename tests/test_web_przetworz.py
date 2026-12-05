"""The two buttons that redo work an older script produced.

One on the act, one on the front page.  What is worth pinning about them is
not that they start something - every button here does - but the three things
that would be quietly wrong if nobody asserted them:

* the act page has to **say** when it does not know what produced an artefact,
  in words, rather than leaving the cell blank or drawing a dash;
* the library-wide sweep has to be claimable once.  It holds `import_lock` for
  hours; two of them would be the same work done twice over the top of itself;
* the form must not offer the one stage that can destroy a person's verdicts
  without saying so.  The warning is the feature, not decoration around it.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from helpers.acts import store
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.jobs.acts.reprocess import WHOLE_LIBRARY
from polish_law_toolkit.provenance import UNKNOWN_VERSION, current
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










def test_the_library_sweep_can_only_be_claimed_once(make):
    """It holds the import lock for hours; a second is the same work twice."""
    client = make()
    with Database(client.settings.database_url) as db:
        claim = db.claim_run("wszystkie akty", None, None, kind="update",
                             job="przetworz_wszystko", target=WHOLE_LIBRARY)
        db.conn.commit()
        assert claim.started

    second = client.post("/przetworz-wszystko", follow_redirects=False)
    assert second.status_code == 303
    # Sent to the run already under way - and told it is that, which is what
    # `juz_trwa` renders as "to zadanie już trwa" rather than as a fresh start.
    assert second.headers["location"] == f"/importy/{claim.run_id}?juz_trwa=1"


def test_the_sweep_does_not_block_a_metadata_sweep(make):
    """Two different questions about the collection, two different targets."""
    client = make()
    with Database(client.settings.database_url) as db:
        db.claim_run("wszystkie akty", None, None, kind="eli", job="sprawdz",
                     target="wszystkie akty")
        db.conn.commit()
        blocked = db.running_run_for_target(WHOLE_LIBRARY, None)
    assert blocked is None
