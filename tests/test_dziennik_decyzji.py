"""The log of decisions (`db/events.py`): every decision a person makes is also written down, with author."""

import pytest
from fastapi.testclient import TestClient

from polish_law_toolkit import actor
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.db import events
from polish_law_toolkit.web.app import create_app

META = {"publisher": "DU", "year": 1992, "pos": 86, "title": "Ustawa"}


@pytest.fixture
def db(tmp_path):
    with Database(Settings(root=tmp_path).database_url) as database:
        database.act_id = database.upsert_act(META)
        database.conn.commit()
        yield database


@pytest.fixture(autouse=True)
def nobody():
    actor.CURRENT.set(None)
    yield
    actor.CURRENT.set(None)


def kinds(db):
    return [(e["kind"], e["actor"], e["act_eli"], e["key"]) for e in reversed(db.events())]


def test_approving_a_difference_leaves_an_event_with_the_person_and_the_act(db):
    actor.CURRENT.set("ewa")
    db.approve_diffs(db.act_id, ["abc"], kind="spacja", note="ok")
    assert kinds(db) == [("diff.approve", "ewa", "DU/1992/86", "abc")]


def test_without_a_signed_in_person_the_event_is_the_programs(db):
    db.approve_check(db.act_id, "fp1", name="przypisy")
    assert db.events()[0]["actor"] == "system"


def test_taking_a_decision_back_is_another_event_and_the_first_stays(db):
    actor.CURRENT.set("ewa")
    db.approve_diffs(db.act_id, ["abc"])
    db.unapprove_diff(db.act_id, "abc")
    assert [k[0] for k in kinds(db)] == ["diff.approve", "diff.unapprove"]


def test_check_and_link_verdicts_are_logged_too(db):
    actor.CURRENT.set("ewa")
    db.approve_check(db.act_id, "c1", name="x")
    db.resolve_link(db.act_id, "l1", "confirmed")
    db.unresolve_link(db.act_id, "l1")
    db.unapprove_check(db.act_id, "c1")
    assert [k[0] for k in kinds(db)] == ["check.approve", "link.verdict", "link.unresolve",
                                         "check.unapprove"]


def test_a_correction_takes_the_signed_in_person_as_its_author_and_logs_its_withdrawal(db):
    actor.CURRENT.set("ewa")
    cid = db.save_correction(db.act_id, scope="text", scope_key="a|b", kind="line_goes_to",
                             anchor="h", value="art. 1", parser_read={"goes_to": "art. 2"})
    assert db.correction(cid)["author"] == "ewa"
    db.withdraw_correction(cid)
    assert [(k[0], k[1]) for k in kinds(db)] == [("correction.add", "ewa"),
                                                 ("correction.withdraw", "ewa")]


def test_the_clock_never_goes_backwards_even_within_one_second(db):
    for i in range(5):
        db.approve_diffs(db.act_id, [f"f{i}"])
    stamps = [e["hlc"] for e in reversed(db.events())]
    assert stamps == sorted(stamps) and len(set(stamps)) == 5


def test_every_event_has_a_global_id_and_names_this_machine(db):
    db.approve_diffs(db.act_id, ["a", "b"])
    rows = db.events()
    assert len({e["uid"] for e in rows}) == 2
    assert {e["origin"] for e in rows} == {db.instance_id()}


def test_history_from_before_the_log_enters_it_once_with_a_historic_author(db):
    db.conn.execute("INSERT INTO diff_approvals (act_id, fingerprint, kind, approved_at, note) "
                    "VALUES (%s, 'old', 'k', '2026-10-01T10:00:00+00:00', NULL)", (db.act_id,))
    db.conn.execute("INSERT INTO diff_approvals (act_id, fingerprint, kind, approved_at, note) "
                    "VALUES (%s, 'own', 'k', '2026-10-01T10:00:00+00:00', 'wyjaśnione przez program')",
                    (db.act_id,))
    db.conn.commit()
    for _ in range(2):
        for statement in events.BACKFILL_SQL:
            db.conn.execute(statement)
        db.conn.commit()
    got = {e["key"]: e["actor"] for e in db.events()}
    assert got == {"old": "import-historyczny", "own": "system:program"}
