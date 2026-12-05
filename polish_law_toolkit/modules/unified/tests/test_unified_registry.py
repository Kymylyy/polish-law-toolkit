"""The register of what the source served as an act's tekst ujednolicony.

Decisions only - new, unchanged, returned - with the fetching and the reading
left to `test_unified_check.py`.  Digests and payloads are made up: the register
never looks inside a PDF.
"""

import pytest

from helpers.acts import store
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.modules.unified import registry


class NothingCached:
    """A client whose download cache is empty, which is all `backfill` asks of it."""

    def cached(self, *_args):
        return None


@pytest.fixture
def env(tmp_path):
    settings = Settings(root=tmp_path)
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db)
        yield settings, db, db.get_act_by_id(act_id), text_id


def _see(env, digest, at, *, text_id=None):
    settings, db, act, _ = env
    return registry.register_sighting(
        db, settings, act, digest=digest, payload=b"%PDF-" + digest.encode(),
        file_name="D19920086Lj.pdf", source_url="https://example/U/D19920086Lj.pdf",
        text_id=text_id, seen_at=at)


def test_a_second_sighting_of_the_same_pdf_extends_its_period(env):
    first = _see(env, "aaa", "2026-10-01T06:00:00")
    second = _see(env, "aaa", "2026-10-01T18:00:00")

    assert (first.outcome, second.outcome) == (registry.NEW, registry.UNCHANGED)
    assert second.publication_id == first.publication_id
    [period] = env[1].unified_sightings(env[2]["id"])
    assert (period["from_at"], period["to_at"], period["checks"]) == (
        "2026-10-01T06:00:00", "2026-10-01T18:00:00", 2)


def test_a_new_digest_opens_a_new_numbered_publication(env):
    first = _see(env, "aaa", "2026-10-01T06:00:00")
    second = _see(env, "bbb", "2026-10-02T06:00:00")

    assert (first.ordinal, second.ordinal) == (1, 2)
    assert second.outcome == registry.NEW
    publication = env[1].unified_publication(env[2]["id"], 2)
    assert publication["sha256"] == "bbb"
    assert publication["text_id"] is None, "downloaded, not yet read"
    assert open(publication["archive_path"], "rb").read() == b"%PDF-bbb"


def test_the_source_returning_to_an_older_pdf_opens_a_second_period_for_it(env):
    _see(env, "aaa", "2026-10-01T06:00:00")
    _see(env, "bbb", "2026-10-02T06:00:00")
    back = _see(env, "aaa", "2026-10-03T06:00:00")

    assert (back.outcome, back.ordinal) == (registry.RETURNED, 1)
    periods = [(p["ordinal"], p["from_at"], p["to_at"])
               for p in env[1].unified_sightings(env[2]["id"])]
    assert periods == [(1, "2026-10-01T06:00:00", "2026-10-01T06:00:00"),
                       (2, "2026-10-02T06:00:00", "2026-10-02T06:00:00"),
                       (1, "2026-10-03T06:00:00", "2026-10-03T06:00:00")]


def test_backfill_turns_the_current_unified_row_into_publication_one_marked_estimated(env):
    settings, db, act, text_id = env

    assert registry.backfill(db, NothingCached(), settings, act) == 1
    assert registry.backfill(db, NothingCached(), settings, act) == 0, "only once"

    [publication] = db.unified_publications(act["id"])
    assert (publication["ordinal"], publication["sha256"]) == (1, "abc123")
    assert publication["seen_estimated"] == 1
    assert publication["text_id"] == text_id
    assert publication["first_seen_at"] == db.get_text(text_id)["parsed_at"]


def test_a_publication_read_once_and_put_aside_is_restored_when_the_source_returns(env):
    settings, db, act, first_text = env
    registry.backfill(db, NothingCached(), settings, act)
    _see(env, "bbb", "2026-10-02T06:00:00")
    # What `replace_text` does when the new PDF is read.
    db.archive_unified_row(first_text)
    second_text = db.conn.execute(
        "INSERT INTO act_texts (act_id, text_type, file_name, sha256, is_primary) "
        "VALUES (%s, 'U', 'D19920086Lj.pdf', 'bbb', 1) RETURNING id",
        (act["id"],)).fetchone()[0]
    db.link_unified_publication(int(db.unified_publication(act["id"], 2)["id"]), second_text)
    _see(env, "abc123", "2026-10-03T06:00:00")

    assert registry.settle_current(db, act["id"]) is True
    assert db.unified_text(act["id"])["id"] == first_text
    assert db.get_text(second_text)["kind"] == "unified_archive"


def test_a_text_fetched_and_read_just_now_is_a_sighting_and_a_check_not_an_estimate(env):
    """A first import used to leave the act "nie sprawdzano u źródła", its one
    version marked as held "before the source was checked", and two checks in
    a log that said it was empty."""
    settings, db, act, text_id = env
    read_at = db.get_text(text_id)["parsed_at"]
    db.conn.execute("UPDATE acts SET change_date = NULL WHERE id = %s", (act["id"],))
    act = db.get_act_by_id(act["id"])

    sighted = registry.register_current(db, NothingCached(), settings, act["id"],
                                        seen_at=read_at)

    assert sighted.outcome == registry.NEW
    [publication] = db.unified_publications(act["id"])
    assert publication["seen_estimated"] == 0
    [check] = db.unified_checks(act["id"])
    assert (check["outcome"], check["publication_id"]) == (registry.NEW, publication["id"])
    text = db.get_text(text_id)
    assert (text["remote_sha256"], text["remote_checked_at"]) == ("abc123", read_at)


def test_a_text_read_long_before_the_fetch_keeps_its_reading_date_as_an_estimate(env):
    settings, db, act, text_id = env

    registry.register_current(db, NothingCached(), settings, act["id"],
                              seen_at="2999-01-01T00:00:00+00:00")

    [publication] = db.unified_publications(act["id"])
    assert publication["seen_estimated"] == 1
    assert publication["first_seen_at"] == db.get_text(text_id)["parsed_at"]
