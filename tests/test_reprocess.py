"""Doing the work again: what runs, in what order, and what it costs.

Three questions, and only the first is about the happy path.

The second is order.  Every stage consumes what the one before it produced, so
a caller who hands over `{"kontrola", "tekst"}` - a set, because that is what a
form post and a repeated flag both come back as - must not get its checks run
against provisions that are about to be replaced.

The third is the price.  Re-reading an amending act replaces every instruction
it yielded, and the verdicts a person recorded are carried across on the
instruction's literal wording; a reader that now cuts the sentence differently
produces a row nothing matches, and the verdict is gone.  `--dry-run` has to be
able to say that before it happens, and the run has to say it afterwards.
"""

from __future__ import annotations

import pytest

from helpers.acts import store
from polish_law_toolkit.db import Database
from polish_law_toolkit.provenance import (DEFAULT_STAGES, DESTRUCTIVE, STAGES, current,
                                 stage_order)
from polish_law_toolkit.reprocess import reprocess_act, stale_stages


@pytest.fixture
def db(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as database:
        yield database


@pytest.fixture
def act(db):
    act_id, text_id, _n = store(db)
    db.conn.commit()
    return act_id, text_id


class _NoClient:
    """A client that fails loudly if a dry run reaches the network."""

    def act_metadata(self, *a, **k):            # noqa: ARG002
        raise AssertionError("a dry run must not fetch anything")

    def download(self, *a, **k):                # noqa: ARG002
        raise AssertionError("a dry run must not fetch anything")


def test_only_stale_skips_what_already_carries_todays_version(db, act):
    act_id, text_id = act
    db.stamp_stage(text_id, "kontrola", current("kontrola"))
    db.conn.commit()

    assert "kontrola" not in stale_stages(db, act_id)

    result = reprocess_act(db, _NoClient(), act_id, dry_run=True,
                           only_stale=True, stages=("kontrola",))
    # Skipped, and *said* to be skipped: "I looked and there was nothing to
    # do" is a different answer from "I never looked at this stage".
    assert [s.status for s in result.stages] == ["pominięty"]
    assert "aktualne (wersja programu" in result.stages[0].note


def test_only_stale_treats_an_unstamped_artefact_as_needing_a_re_run(db, act):
    """Unknown provenance is not something to leave alone because it is quiet."""
    act_id, _text_id = act
    assert "kontrola" in stale_stages(db, act_id)


def test_the_destructive_stage_is_not_in_the_default_set():
    assert set(DEFAULT_STAGES).isdisjoint(DESTRUCTIVE)
    assert stage_order(DEFAULT_STAGES) == DEFAULT_STAGES
    assert len(DEFAULT_STAGES) == len(STAGES) - len(DESTRUCTIVE)


def test_an_unknown_act_is_reported_rather_than_raised(db):
    result = reprocess_act(db, _NoClient(), 9999, dry_run=True)
    assert result.error
    assert not result.stages


# ------------------------------------------------------------ doing it for real
#
# Everything above is a dry run.  What follows re-reads real fixture PDFs
# through the whole import graph, served by `test_pipeline.StubClient`,
# because what `tekst` has to preserve - where each stored edition stands and
# which one the act opens at - is decided in `graph.persist`, and a stand-in
# for the graph would only be testing itself.


@pytest.fixture
def served(tmp_path):
    """Settings, a database and a client serving the CIT excerpt."""
    from polish_law_toolkit.config import Settings
    from test_pipeline import StubClient

    settings = Settings(root=tmp_path / "served")
    settings.ensure_dirs()
    with Database(settings.database_url) as database:
        yield settings, database, StubClient(settings)


def _import_with_a_parked_original(db, client):
    """`U`, then an `O` placed as the tekst pierwotny and parked again - what
    `import_original` does to a candidate it passes over."""
    from polish_law_toolkit.graph import import_act
    from test_pipeline import CIT_META

    import_act("DU/1992/86", client, db, text_type="U")
    state = import_act("DU/1992/86", client, db, text_type="O", attach_to=CIT_META,
                       version={"kind": "original", "valid_from": "1992-03-10"})
    db.unplace_version(state["text_db_id"])
    db.conn.commit()
    return db.get_act("DU/1992/86")["id"]


def test_the_checks_are_asked_again_from_the_cache_without_downloading(served):
    _settings, db, client = served
    act_id = _import_with_a_parked_original(db, client)
    client.calls.clear()

    result = reprocess_act(db, client, act_id, stages=("kontrola",))

    assert result.stages[0].status == "ok", result.stages[0].note
    assert result.stages[0].figures["wersji sprawdzonych"] == 2
    assert client.calls == []


def test_the_checks_name_a_file_gone_from_the_cache_rather_than_fetch_it(served):
    """"Nothing is downloaded", the docstring said, while `download(refresh=
    False)` fetched whatever the cache no longer held - two PDFs, here."""
    import shutil

    settings, db, client = served
    act_id = _import_with_a_parked_original(db, client)
    shutil.rmtree(settings.cache_dir)
    settings.ensure_dirs()
    client.calls.clear()

    result = reprocess_act(db, client, act_id, stages=("kontrola",))

    assert client.calls == [], "nothing may be fetched"
    stage = result.stages[0]
    assert stage.status == "uwagi"
    assert stage.figures["wersji bez pliku w cache"] == 2
    assert "D19920086Lj.pdf" in stage.note and "D19920086.pdf" in stage.note


def test_the_visual_check_of_a_reprocess_starts_with_no_transaction_open(
        db, act, monkeypatch):
    """`record` commits as it reads, which would end the stage's own writes
    half done - so the stage commits first and `record` must find none open."""
    from pathlib import Path

    act_id, _text_id = act
    pdf = (Path(__file__).parent / "fixtures" / "vat_excerpt.pdf").read_bytes()

    class Held:
        def cached(self, act, rendition):
            return pdf, Path("x.pdf")

    seen = []
    monkeypatch.setattr(
        "polish_law_toolkit.visual.run.record",
        lambda db, *a, **kw: seen.append(db.conn.in_transaction))
    reprocess_act(db, Held(), act_id, stages=("kontrola",))
    assert seen == [False]
