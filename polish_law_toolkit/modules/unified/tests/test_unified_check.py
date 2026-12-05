"""Looking at the source for one act, and for the library, and reading what is new.

Offline: a stub transport serves the fixture PDFs, and which one it serves is
what a test changes to play the Kancelaria republishing.  Three different
fixtures stand for three different publications of one act.
"""

import json

import pytest

from conftest import FIXTURES
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.eli_client import EliClient, EliError, sha256
from polish_law_toolkit.graph import import_act
from polish_law_toolkit.memwatch import Brake, Memory
from polish_law_toolkit.modules.unified import check, jobs, read, registry
from test_pipeline import CIT_META

PDFS = {name: (FIXTURES / f"{name}_excerpt.pdf").read_bytes()
        for name in ("cit", "vat", "kpc")}
OTHER_META = dict(CIT_META, ELI="DU/2004/535", year=2004, pos=535,
                  displayAddress="Dz.U. 2004 nr 54 poz. 535")


class Source(EliClient):
    """The source: serves `serving` under every act's `U`, and can fail an act."""

    def __init__(self, settings, serving="cit"):
        super().__init__(settings)
        self.serving = serving
        self.failing: set[str] = set()
        self.without_u: set[str] = set()
        self.pdf_requests = 0

    def _request(self, url: str, accept: str) -> bytes:
        for eli, meta in (("DU/1992/86", CIT_META), ("DU/2004/535", OTHER_META)):
            if url.endswith(f"/{meta['pos']}"):
                if eli in self.failing:
                    raise EliError(f"HTTP 503 for {url}")
                if eli in self.without_u:
                    return json.dumps(dict(meta, texts=[
                        t for t in meta["texts"] if t["type"] != "U"]),).encode()
                return json.dumps(dict(meta, changeDate="2026-09-30")).encode()
        if url.endswith(".pdf"):
            self.pdf_requests += 1
            return PDFS[self.serving]
        raise EliError(f"unexpected url {url}")


@pytest.fixture
def env(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    client = Source(settings)
    with Database(settings.database_url) as db:
        import_act("DU/1992/86", client, db, text_type="U")
        db.conn.commit()
        yield settings, db, client, db.get_act("DU/1992/86")


def _unified_rows(db, act):
    return db.conn.execute(
        "SELECT id, kind, sha256 FROM act_texts WHERE act_id = %s AND text_type = 'U' "
        "ORDER BY id", (act["id"],)).fetchall()


def test_an_unchanged_pdf_is_recorded_as_bez_zmian_and_nothing_is_read(env):
    settings, db, client, act = env

    outcome = check.check_act(db, client, act, settings)

    assert outcome.outcome == registry.UNCHANGED
    assert [p["ordinal"] for p in db.unified_publications(act["id"])] == [1]
    assert db.pending_unified_reads() == []
    assert len(_unified_rows(db, act)) == 1
    assert db.last_unified_check(act["id"])["outcome"] == "bez-zmian"
    assert db.get_act("DU/1992/86")["change_date"] == "2026-09-30"
    current = db.unified_text(act["id"])
    assert current["remote_sha256"] == current["sha256"]


def test_a_changed_pdf_is_archived_read_and_the_previous_text_kept_as_archive(env):
    settings, db, client, act = env
    client.serving = "vat"

    outcome = check.check_act(db, client, act, settings)
    assert outcome.outcome == registry.NEW and outcome.ordinal == 2
    assert [p["ordinal"] for p in db.pending_unified_reads()] == [2]

    report = jobs.sweep(db, client, settings, ["DU/1992/86"], pause=0)

    assert report.read == 1 and report.failed == []
    rows = _unified_rows(db, act)
    assert [(r["kind"], r["sha256"]) for r in rows] == [
        ("unified_archive", sha256(PDFS["cit"])), (None, sha256(PDFS["vat"]))]
    assert db.unified_text(act["id"])["sha256"] == sha256(PDFS["vat"])
    assert db.unified_publication(act["id"], 2)["text_id"] == rows[1]["id"]
    assert db.unified_publication(act["id"], 1)["text_id"] == rows[0]["id"]
    assert db.pending_unified_reads() == []


def test_the_reading_parses_the_archived_file_not_a_fresh_download(env):
    settings, db, client, act = env
    client.serving = "vat"
    check.check_act(db, client, act, settings)
    # The source moves on between the look and the reading.
    client.serving = "kpc"
    requests_before = client.pdf_requests

    [waiting] = db.pending_unified_reads()
    text_id = read.read_publication(db, client, settings, waiting)

    assert text_id is not None
    assert db.get_text(text_id)["sha256"] == sha256(PDFS["vat"])
    assert client.pdf_requests == requests_before, "nothing was downloaded to read it"


def test_an_api_failure_on_one_act_is_logged_and_the_rest_are_checked(env):
    settings, db, client, act = env
    import_act("DU/2004/535", client, db, text_type="U")
    db.conn.commit()
    client.failing = {"DU/1992/86"}

    report = jobs.sweep(db, client, settings, pause=0)

    assert report.checked == 2 and not report.ok
    assert report.unchanged == 1
    assert "DU/1992/86" in report.failed[0]
    logged = db.last_unified_check(act["id"])
    assert logged["outcome"] == "blad" and "503" in logged["error"]
    other = db.get_act("DU/2004/535")
    assert db.last_unified_check(other["id"])["outcome"] == "bez-zmian"


def test_an_act_without_u_at_the_source_is_recorded_as_brak_u(env):
    settings, db, client, act = env
    client.without_u = {"DU/1992/86"}
    before = client.pdf_requests

    outcome = check.check_act(db, client, act, settings)

    assert outcome.outcome == "brak-u"
    assert client.pdf_requests == before, "no PDF is asked for when there is no U"
    assert db.last_unified_check(act["id"])["outcome"] == "brak-u"


def test_low_memory_leaves_the_publication_waiting_for_the_next_run(env):
    settings, db, client, act = env
    client.serving = "vat"
    clock = iter(range(0, 10_000, 100))
    starved = Brake(
        read=lambda: Memory(commit_limit=8 << 30, commit_free=0,
                            physical_total=8 << 30, physical_free=0),
        sleep=lambda _s: None, clock=lambda: next(clock), say=lambda _m: None)

    report = jobs.sweep(db, client, settings, ["DU/1992/86"], pause=0, brake=starved)

    assert report.new == 1 and report.read == 0 and report.deferred == 1
    assert [p["ordinal"] for p in db.pending_unified_reads()] == [2]
    assert db.unified_text(act["id"])["sha256"] == sha256(PDFS["cit"])

    again = jobs.sweep(db, client, settings, ["DU/1992/86"], pause=0)
    assert again.read == 1 and db.pending_unified_reads() == []


def test_the_source_going_back_to_the_older_pdf_swaps_the_texts_without_parsing(env):
    settings, db, client, act = env
    client.serving = "vat"
    jobs.sweep(db, client, settings, ["DU/1992/86"], pause=0)
    client.serving = "cit"

    outcome = check.check_act(db, client, act, settings)

    assert outcome.outcome == registry.RETURNED
    assert db.unified_text(act["id"])["sha256"] == sha256(PDFS["cit"])
    assert db.pending_unified_reads() == []
    kinds = {r["sha256"]: r["kind"] for r in _unified_rows(db, act)}
    assert kinds == {sha256(PDFS["cit"]): None, sha256(PDFS["vat"]): "unified_archive"}


def test_the_digest_seen_on_a_return_is_recorded_on_the_restored_text(env):
    settings, db, client, act = env
    client.serving = "vat"
    jobs.sweep(db, client, settings, ["DU/1992/86"], pause=0)
    client.serving = "cit"

    check.check_act(db, client, act, settings)

    current = db.unified_text(act["id"])
    assert current["remote_sha256"] == sha256(PDFS["cit"])
