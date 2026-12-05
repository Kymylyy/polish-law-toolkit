"""Settling an import check that failed, and what the verdict is keyed to.

Every import check could, until now, only be red or green.  One that fails and
has been looked into - a footnote the Kancelaria
genuinely misnumbered, a page range its typesetting genuinely breaks - stayed
red for good, so a version somebody had worked through looked exactly like one
nobody had opened.  A permanently red line is a line a reader learns to skip,
and the twenty that matter get skipped with it.

The verdict is keyed to the finding rather than to the row, exactly as an
approval of a difference is: it survives a re-import that finds the same thing,
and it comes back unreviewed the moment the finding changes.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.verify import Check, Report
from polish_law_toolkit.web.app import create_app
from helpers.acts import META, store


def failing(value: float = 3.0, items=("art. 1", "art. 2", "art. 3")) -> Report:
    """A report with one check that did not pass, and one that did."""
    report = Report()
    report.checks.append(Check(
        name="unit_text", label="Jednostki bez treści", passed=False,
        detail=f"{int(value)}, np. {', '.join(items)}", value=value,
        items=list(items),
    ))
    report.checks.append(Check(
        name="unique_paths", label="Unikalne ścieżki", passed=True,
        detail="7 z 7", value=7.0,
    ))
    return report


@pytest.fixture
def client(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db, META)
        db.replace_checks(act_id, text_id, failing())
        db.conn.commit()
    app = TestClient(create_app(settings))
    app.settings = settings
    return app


def checks_of(settings, name: str):
    with Database(settings.database_url) as db:
        act = db.get_act("DU/1992/86")
        row = next(c for c in db.get_checks(db.primary_text(act["id"])["id"])
                   if c["name"] == name)
        return act["id"], row


# ------------------------------------------------------------- fingerprints


def test_the_same_finding_keeps_its_fingerprint_when_the_wording_changes():
    """`detail` is prose and gets reworded; a caption edit must settle nothing.

    It embeds a sample of `items`, so including it would make every verdict in
    the database depend on how a sentence happens to be phrased today.
    """
    one = failing().checks[0]
    two = failing().checks[0]
    two.detail = "trzy jednostki bez treści, m.in. art. 1"
    assert one.fingerprint == two.fingerprint


def test_a_changed_finding_gets_a_different_fingerprint():
    """Three empty units is not the same finding as four."""
    three = failing(3.0, ("art. 1", "art. 2", "art. 3")).checks[0]
    four = failing(4.0, ("art. 1", "art. 2", "art. 3", "art. 4")).checks[0]
    assert three.fingerprint != four.fingerprint


def test_the_order_items_arrive_in_does_not_matter():
    a = failing(2.0, ("art. 2", "art. 1")).checks[0]
    b = failing(2.0, ("art. 1", "art. 2")).checks[0]
    assert a.fingerprint == b.fingerprint


def test_a_check_that_passed_is_a_finding_of_its_own():
    """Otherwise a verdict recorded while it failed would follow it into a pass."""
    bad = failing().checks[0]
    good = failing().checks[0]
    good.passed = True
    assert bad.fingerprint != good.fingerprint


# ------------------------------------------------------------------ the page


def test_a_failing_check_offers_to_be_settled(client):
    html = client.get("/act/DU/1992/86/kontrola").text
    assert "kontrola-zbadana" in html
    assert "Jednostki bez treści" in html


def test_a_passing_check_is_not_offered_a_verdict(client):
    """There is nothing to look into: it passed."""
    html = client.get("/act/DU/1992/86/kontrola").text
    _act_id, row = checks_of(client.settings, "unique_paths")
    assert row["fingerprint"] not in html


def test_settling_a_check_marks_it_examined_without_making_it_pass(client):
    act_id, row = checks_of(client.settings, "unit_text")
    posted = client.post(
        "/act/DU/1992/86/kontrola/kontrola-zbadana",
        data={"fingerprint": row["fingerprint"], "name": "unit_text",
              "note": "Kancelaria tak wydrukowała"},
        follow_redirects=False,
    )
    assert posted.status_code == 303

    html = client.get("/act/DU/1992/86/kontrola").text
    assert "Kancelaria tak wydrukowała" in html
    assert "check seen" in html
    # Still a failure - settling records that somebody looked, not that the
    # act is now correct.
    _act_id, after = checks_of(client.settings, "unit_text")
    assert after["passed"] == 0


def test_the_verdict_survives_a_re_verification_finding_the_same_thing(client):
    act_id, row = checks_of(client.settings, "unit_text")
    client.post("/act/DU/1992/86/kontrola/kontrola-zbadana",
                data={"fingerprint": row["fingerprint"], "name": "unit_text"},
                follow_redirects=False)

    with Database(client.settings.database_url) as db:
        text_id = db.primary_text(act_id)["id"]
        db.replace_checks(act_id, text_id, failing())    # same finding again
        db.conn.commit()

    assert "check seen" in client.get("/act/DU/1992/86/kontrola").text


def test_the_verdict_lapses_when_the_finding_changes(client):
    """A fourth empty unit is news, and has to be looked at again."""
    act_id, row = checks_of(client.settings, "unit_text")
    client.post("/act/DU/1992/86/kontrola/kontrola-zbadana",
                data={"fingerprint": row["fingerprint"], "name": "unit_text"},
                follow_redirects=False)

    with Database(client.settings.database_url) as db:
        text_id = db.primary_text(act_id)["id"]
        db.replace_checks(act_id, text_id,
                          failing(4.0, ("art. 1", "art. 2", "art. 3", "art. 4")))
        db.conn.commit()

    html = client.get("/act/DU/1992/86/kontrola").text
    assert "check seen" not in html
    assert "kontrola-zbadana" in html


def test_a_verdict_can_be_taken_back(client):
    act_id, row = checks_of(client.settings, "unit_text")
    data = {"fingerprint": row["fingerprint"], "name": "unit_text"}
    client.post("/act/DU/1992/86/kontrola/kontrola-zbadana", data=data,
                follow_redirects=False)
    client.post("/act/DU/1992/86/kontrola/kontrola-cofnij", data=data,
                follow_redirects=False)
    assert "check seen" not in client.get("/act/DU/1992/86/kontrola").text


def test_the_act_page_renders_the_same_checks(client):
    """One partial, so the two pages cannot disagree about a check again."""
    html = client.get("/act/DU/1992/86/akt").text
    assert "Jednostki bez treści" in html
    assert "kontrola-zbadana" in html


def test_every_check_is_explained_somewhere(client):
    """A verdict a reader cannot look up is a verdict asking to be trusted."""
    html = client.get("/objasnienia").text
    assert 'id="kontrola-unit_text"' in html
    assert 'id="kontrola-line_accounting"' in html
