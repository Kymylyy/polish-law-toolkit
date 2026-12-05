"""The LangGraph import pipeline, driven entirely offline.

A stub transport serves the fixture PDFs, so the graph, the client's rendition
logic, the parser and the database are all exercised without touching the network.
"""

import json

import pytest

from conftest import FIXTURES
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.eli_client import ActNotFound, EliClient, EliError
from polish_law_toolkit.graph import build_import_graph, import_act
from polish_law_toolkit.ids import parse_act_id

CIT_META = {
    "ELI": "DU/1992/86", "publisher": "DU", "year": 1992, "pos": 86, "volume": 21,
    "address": "WDU19920210086", "displayAddress": "Dz.U. 1992 nr 21 poz. 86",
    "title": "Ustawa z dnia 15 lutego 1992 r. o podatku dochodowym od osób prawnych",
    "type": "Ustawa", "status": "akt posiada tekst jednolity", "inForce": "IN_FORCE",
    "promulgation": "1992-03-10", "entryIntoForce": "1992-03-10",
    "keywords": ["podatki"],
    "references": {"Akty uchylone": [{"id": "DU/1991/216", "date": "1992-01-01"}]},
    "texts": [
        {"fileName": "text.html", "type": "H"},
        {"fileName": "D19920086.pdf", "type": "O"},
        {"fileName": "D19920086Lj.pdf", "type": "U"},
    ],
}


class StubClient(EliClient):
    """An :class:`EliClient` whose transport answers from local fixtures."""

    def __init__(self, settings, metadata=CIT_META, pdf="cit_excerpt.pdf"):
        super().__init__(settings)
        self.metadata = metadata
        self.pdf_bytes = (FIXTURES / pdf).read_bytes() if pdf else b""
        self.calls: list[str] = []

    def _request(self, url: str, accept: str) -> bytes:
        self.calls.append(url)
        if url.endswith(("/86", "/535", "/296")):
            return json.dumps(self.metadata).encode()
        if url.endswith(".pdf"):
            if not self.pdf_bytes:
                raise ActNotFound(f"404 Not Found: {url}")
            return self.pdf_bytes
        if url.endswith("text.html"):
            return b"<html><body>nope</body></html>"
        raise EliError(f"unexpected url {url}")


@pytest.fixture
def env(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    db = Database(settings.database_url)
    yield settings, db
    db.close()


def run(env, reference="Dz.U. 1992 nr 21 poz. 86", **kwargs):
    settings, db = env
    client = kwargs.pop("client", None) or StubClient(settings)
    return import_act(reference, client, db, **kwargs), db, client


# ---------------------------------------------------------------- happy path


def test_import_stores_act_text_and_units(env):
    result, db, _client = run(env)
    assert result.get("error") is None
    assert result["unit_count"] > 50

    act = db.get_act("DU/1992/86")
    assert act["display_address"] == "Dz.U. 1992 nr 21 poz. 86"
    assert act["status"] == "akt posiada tekst jednolity"

    text = db.primary_text(act["id"])
    assert text["text_type"] == "U"                    # consolidated text preferred
    assert text["text_type_label"] == "tekst ujednolicony"
    assert text["source_format"] == "pdf"
    assert len(text["sha256"]) == 64
    assert text["basis_note"].startswith("Opracowano na podstawie:")


def test_import_picks_the_consolidated_text_over_the_promulgated_one(env):
    _result, db, client = run(env)
    assert any("/text/U/D19920086Lj.pdf" in url for url in client.calls)
    assert not any("/text/O/" in url for url in client.calls)


def test_known_provisions_land_in_the_database(env):
    _result, db, _client = run(env)
    act = db.get_act("DU/1992/86")
    text = db.primary_text(act["id"])

    unit = db.get_unit_by_path(text["id"], "art_19/ust_1/pkt_1")
    assert unit["text"] == "19 % podstawy opodatkowania;"
    assert unit["citation"] == "art. 19 ust. 1 pkt 1"

    pkt = db.get_unit_by_path(text["id"], "art_1/ust_3/pkt_1a")
    assert pkt["intro_text"].startswith("spółek jawnych")
    assert pkt["outro_text"].startswith("– do naczelnika")
    assert json.loads(pkt["footnote_refs"] or "[]") == []


def test_footnotes_and_references_are_stored(env):
    _result, db, _client = run(env)
    act = db.get_act("DU/1992/86")
    text = db.primary_text(act["id"])
    notes = db.get_footnotes(text["id"])
    assert notes and notes[0]["number"] == 1
    assert "dyrektyw" in notes[0]["text"]
    assert db.get_references(act["id"])[0]["target"] == "DU/1991/216"


def test_run_is_recorded_as_ok(env):
    _result, db, _client = run(env)
    entry = db.recent_runs(1)[0]
    assert entry["status"] == "ok"
    assert entry["eli"] == "DU/1992/86"
    assert entry["text_type"] == "U"
    assert json.loads(entry["stats_json"])["unit_counts"]["article"] > 0


def test_downloads_are_cached_on_disk(env):
    settings, _db = env
    _result, _db2, client = run(env)
    cached = list((settings.cache_dir / "DU" / "1992" / "86").glob("*.pdf"))
    assert len(cached) == 1
    before = len(client.calls)
    # A second import of the same act must not re-download it.
    import_act("DU/1992/86", client, _db2)
    assert sum(1 for u in client.calls[before:] if u.endswith(".pdf")) == 0


def test_reimport_is_idempotent(env):
    settings, db = env
    client = StubClient(settings)
    first = import_act("DU/1992/86", client, db)
    second = import_act("DU/1992/86", client, db)
    assert first["unit_count"] == second["unit_count"]
    assert db.stats()["acts"] == 1
    assert db.stats()["texts"] == 1
    assert db.stats()["units"] == second["unit_count"]


def test_explicit_text_type_is_honoured(env):
    settings, db = env
    client = StubClient(settings)
    result = import_act("DU/1992/86", client, db, text_type="O")
    assert result.get("error") is None
    assert result["rendition"].text_type == "O"
    warnings = " ".join(result["warnings"])
    assert "does not include later changes" in warnings


def test_a_client_whose_transport_is_not_stubbed_cannot_reach_the_network(env):
    """`conftest.no_network`, proved on the client every stub here is built
    from: a double that forgot to override `_request` fails loudly instead of
    passing, slowly, on a retried `EliError`."""
    from conftest import NetworkInTest

    settings, _db = env
    with pytest.raises(NetworkInTest):
        EliClient(settings).act_metadata(parse_act_id("DU/1992/86"))


# --------------------------------------------------------------- error paths


def test_unparseable_reference_fails_at_resolve(env):
    result, db, _client = run(env, reference="zupełnie nie adres")
    assert result["failed_stage"] == "resolve"
    assert "Cannot parse act identifier" in result["error"]
    assert db.recent_runs(1)[0]["status"] == "error"


def test_missing_pdf_fails_at_download(env):
    settings, db = env
    client = StubClient(settings, pdf=None)
    result = import_act("DU/1992/86", client, db)
    assert result["failed_stage"] == "download"
    assert db.stats()["units"] == 0


def test_html_only_act_is_refused_with_an_explanation(env):
    settings, db = env
    meta = dict(CIT_META, texts=[{"fileName": "text.html", "type": "H"}])
    client = StubClient(settings, metadata=meta)
    result = import_act("DU/1992/86", client, db)
    assert result["failed_stage"] == "select_rendition"
    assert "not a PDF" in result["error"]


def test_corrupt_pdf_fails_at_extract_without_writing_anything(env):
    settings, db = env
    client = StubClient(settings)
    client.pdf_bytes = b"%PDF-1.4\nrubbish"
    result = import_act("DU/1992/86", client, db)
    assert result["failed_stage"] == "extract"
    assert db.stats()["acts"] == 0


def test_a_failing_stage_stops_the_graph(env):
    settings, db = env
    client = StubClient(settings)
    app = build_import_graph(client, db)
    seen = [s for s in app.stream({"requested": "!!!", "warnings": []}, stream_mode="values")]
    assert seen[-1]["failed_stage"] == "resolve"
    assert "metadata" not in seen[-1]


def test_a_stage_can_be_run_on_its_own(env):
    """The stages are methods of `ImportNodes`, so one can be asked directly -
    which is what makes a single stage testable without the graph around it."""
    from polish_law_toolkit.graph import STAGE_ORDER, ImportNodes

    settings, db = env
    nodes = ImportNodes(StubClient(settings), db)
    assert nodes.resolve({"requested": "!!!"})["failed_stage"] == "resolve"
    assert nodes.resolve({"requested": "DU/1992/86"})["act"].eli == "DU/1992/86"
    assert all(callable(getattr(nodes, name)) for name in STAGE_ORDER)


def test_stage_callback_reports_progress(env):
    settings, db = env
    stages = []
    import_act("DU/1992/86", StubClient(settings), db, on_stage=lambda s: stages.append(set(s)))
    assert any("metadata" in s for s in stages)
    assert any("parsed" in s for s in stages)
    assert "text_db_id" in stages[-1]


def test_import_verifies_what_it_stored(env):
    """The pipeline checks the database against the PDF and records the result."""
    result, db, _client = run(env)
    report = result["report"]
    # The fixture is a page excerpt of the act, so its enumerations really do
    # skip numbers - art. 19 ust. 1 runs pkt 1 straight into pkt 6, and art. 1a
    # opens at ust. 11 because the ten before it are on a page the excerpt does
    # not carry.  Since K11.1 the file is asked whether it prints the missing
    # numbers; it does not, so both gaps are explained ("gap_in_print") and no
    # longer fail the numbering checks.
    # What fails is `independent_reading`: the excerpt's annex is a table of
    # depreciation rates, whose rows PDFium reads in another order than the
    # importer keeps them.  Since the annex tables are read as tables, the same
    # annex also leaves one line the parser takes back into the table
    # (`reattached`) for a person to look at.  Both are facts about this fixture.
    assert {c.name for c in report.failures} == {"independent_reading", "reattached", "unit_match"}, \
        [c.detail for c in report.failures]

    act = db.get_act("DU/1992/86")
    text = db.primary_text(act["id"])
    checks = db.get_checks(text["id"])
    assert [c["name"] for c in checks] == [c.name for c in report.checks]
    # `identity` is recorded inapplicable here: a single `import` has no
    # predecessor to reconcile against, so "could not be asked" must not read
    # as a failure any more than it reads as a pass.  `chain` is applicable
    # and passes - there being no predecessor either expected or recorded is
    # a chain that agrees with itself.
    assert {c["name"] for c in checks if not c["passed"] and c["applicable"]} == {
        "independent_reading", "reattached", "unit_match"}
    # `articles_lost` is inapplicable for the same reason as `identity`, and
    # `basis_note` for a different one: that question is only asked of a tekst
    # pierwotny.
    assert {c["name"] for c in checks if not c["applicable"]} == {
        "identity", "articles_lost", "basis_note"}

    coverage = next(c for c in checks if c["name"] == "coverage")
    assert coverage["value"] > 0.97, coverage["detail"]


def test_verification_summary_reaches_the_acts_list(env):
    _result, db, _client = run(env)
    summary = db.list_acts()[0]
    assert summary["checks_total"] > 0
    # `independent_reading`, `reattached` and `unit_match`, all from the annex table of the
    # fixture, which is a page excerpt.
    assert summary["checks_failed"] == 3
    # Differences are recorded even when every one of them is explained.
    assert summary["diffs_pending"] is not None


def test_reimport_replaces_the_previous_report(env):
    settings, db = env
    client = StubClient(settings)
    import_act("DU/1992/86", client, db)
    first = len(db.get_checks(db.primary_text(db.get_act("DU/1992/86")["id"])["id"]))
    import_act("DU/1992/86", client, db)
    text = db.primary_text(db.get_act("DU/1992/86")["id"])
    assert len(db.get_checks(text["id"])) == first


# ------------------------------------------------- an announcement's address

#: An obwieszczenie as the API describes one: no text of an act it could stand
#: for on its own, only the statute whose consolidated text it publishes.
ANNOUNCEMENT_META = {
    "ELI": "DU/2020/2", "publisher": "DU", "year": 2020, "pos": 2,
    "displayAddress": "Dz.U. 2020 poz. 2", "type": "Obwieszczenie",
    "title": "Obwieszczenie Marszałka Sejmu w sprawie ogłoszenia jednolitego tekstu",
    "references": {"Tekst jednolity dla aktu": [{"id": "DU/1992/86"}]},
    "texts": [{"fileName": "D20200002.pdf", "type": "O"}],
}


class AnnouncingClient(StubClient):
    """Answers for the announcement at `/2` and for the act it publishes at `/86`."""

    def _request(self, url: str, accept: str) -> bytes:
        if url.rstrip("/").endswith("/2"):
            self.calls.append(url)
            return json.dumps(ANNOUNCEMENT_META).encode()
        return super()._request(url, accept)


def test_a_statutes_own_address_is_imported_without_a_redirect(env):
    settings, db = env
    result = import_act("Dz.U. 1992 nr 21 poz. 86", AnnouncingClient(settings), db)

    assert result["act"].eli == "DU/1992/86"
    assert not any("obwieszczenie" in w for w in result["warnings"])


# ------------------------------------------------- choosing the rendition

#: Every rendition code, so a test can ask for any of them.
ALL_RENDITIONS = dict(CIT_META, texts=[
    {"fileName": "D19920086Lj.pdf", "type": "U"},
    {"fileName": "D19920086L.pdf", "type": "T"},
    {"fileName": "D19920086.pdf", "type": "O"},
    {"fileName": "D19920086I.pdf", "type": "I"},
])

#: An act - or an announcement - publishing its journal printing alone.
ONLY_O = dict(CIT_META, texts=[{"fileName": "D19920086.pdf", "type": "O"}])


def test_a_demanded_rendition_the_act_does_not_publish_is_refused_by_name(env):
    """One code is a demand: `--text-type T` on an act with no `T` is an
    answer, not a cue to read whatever else is there."""
    result, db, client = run(env, text_type="T")
    assert result["failed_stage"] == "select_rendition"
    assert "'T' not available" in result["error"]
    assert "have: H, O, U" in result["error"]
    assert db.recent_runs(1)[0]["status"] == "error"
    assert not any(url.endswith(".pdf") for url in client.calls)


def test_a_ladder_that_had_to_descend_says_which_rung_it_took(env):
    """Reading an announcement from its journal printing is a weaker result
    than reading its `U`, and must not look the same afterwards."""
    settings, db = env
    result = import_act("DU/1992/86", StubClient(settings, metadata=ONLY_O), db,
                        text_type=("U", "T", "O", "I"))
    assert result.get("error") is None
    assert result["rendition"].text_type == "O"
    assert any("nie publikuje wydania 'U'" in w and "(O)" in w
               for w in result["warnings"]), result["warnings"]


def test_a_ladder_that_took_its_first_rung_says_nothing_about_descending(env):
    result, _db, _client = run(env, text_type=("U", "O"))
    assert result["rendition"].text_type == "U"
    assert not any("nie publikuje wydania" in w for w in result["warnings"])


def test_the_tekst_pierwotny_is_not_faulted_for_lacking_later_amendments(env):
    """Lacking them is the point of it.  Without this the warning fired on
    every act and said the opposite of what happened."""
    settings, db = env
    result = import_act("DU/1992/86", StubClient(settings), db, text_type="O",
                        attach_to=CIT_META,
                        version={"kind": "original", "valid_from": "1992-03-10"})
    assert result.get("error") is None
    assert not any("does not include later changes" in w for w in result["warnings"])


@pytest.mark.parametrize("text_type,position", [
    ("O", 86), ("I", 86), ("U", None), ("T", None)])
def test_only_a_journal_printing_is_narrowed_to_the_acts_own_pages(
        env, monkeypatch, text_type, position):
    """`O`/`I` are the Dziennik Ustaw itself - for an old act, the whole issue,
    several acts long.  `U`/`T` are set for the one act and carry no running
    header to narrow by."""
    from polish_law_toolkit import graph

    settings, db = env
    seen: list = []
    real = graph.extract_document

    def recording(payload, **kw):
        seen.append(kw.get("position"))
        return real(payload, **kw)

    monkeypatch.setattr(graph, "extract_document", recording)
    import_act("DU/1992/86", StubClient(settings, metadata=ALL_RENDITIONS), db,
               text_type=text_type)
    assert seen == [position]


def test_a_structure_thinner_than_min_units_is_refused_before_anything_is_stored(
        env, monkeypatch, cit):
    from polish_law_toolkit import graph

    total = cit[1].stats["total_units"]
    monkeypatch.setattr(graph, "MIN_UNITS", total + 1)
    result, db, _client = run(env)

    assert result["failed_stage"] == "validate"
    assert f"Only {total} editorial unit" in result["error"]
    assert db.stats()["acts"] == 0 and db.stats()["units"] == 0
    assert db.recent_runs(1)[0]["status"] == "error"


def test_a_structure_exactly_min_units_thick_is_stored(env, monkeypatch, cit):
    from polish_law_toolkit import graph

    monkeypatch.setattr(graph, "MIN_UNITS", cit[1].stats["total_units"])
    result, db, _client = run(env)
    assert result.get("error") is None
    assert db.stats()["units"] == result["unit_count"]
