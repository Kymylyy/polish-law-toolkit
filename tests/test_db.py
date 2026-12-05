"""Persistence: schema, tree round-trip, full-text search."""

import json
import threading
import time

import pytest
from conftest import build, line
from helpers.acts import META, TREE_LINES, store
from polish_law_toolkit.db import Database
from polish_law_toolkit.db.conn import UniqueViolation
from polish_law_toolkit.db.read import SNIPPET_OPEN


@pytest.fixture
def db(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as database:
        yield database


def test_the_schema_the_migrations_build_has_what_the_application_reads(db):
    tables = {r[0] for r in db.conn.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'public'")}
    assert {"acts", "act_texts", "units", "footnotes", "import_runs",
            "alembic_version_core", "app_modules"} <= tables
    functions = {r[0] for r in db.conn.execute(
        "SELECT proname FROM pg_proc WHERE proname = 'sejm_units_tsv'")}
    assert functions == {"sejm_units_tsv"}


def test_the_database_itself_refuses_a_second_running_run_for_one_act(db):
    """The claim is not merely a look-first: two connections can pass that."""
    db.claim_run("DU/1992/86", None, None, target="DU/1992/86")
    with pytest.raises(UniqueViolation):
        db.conn.execute(
            "INSERT INTO import_runs (requested, status, started_at, kind, target) "
            "VALUES ('DU/1992/86', 'running', '2026-01-01', 'full', 'DU/1992/86')")


def test_a_second_claim_waits_for_the_first_and_then_finds_it_running(db):
    """Two connections, one act: the loser is told who is already downloading.

    The first has inserted its run and not yet committed.  The second insert
    does not fail at once - PostgreSQL makes it wait for the first transaction
    - and when the first commits it fails on the unique index, rolls back,
    looks again and finds the run that won.  That is the whole race, and it
    used to be a retry loop around "database is locked".
    """
    other = Database(db.url)
    try:
        winner = db.conn.execute(
            "INSERT INTO import_runs (requested, status, started_at, kind, target) "
            "VALUES ('DU/1992/86', 'running', '2026-01-01', 'full', 'DU/1992/86') "
            "RETURNING id").fetchone()[0]

        def commit_later() -> None:
            time.sleep(0.3)
            db.conn.commit()

        threading.Thread(target=commit_later).start()
        claim = other.claim_run("DU/1992/86", None, None, target="DU/1992/86")
    finally:
        other.close()
    assert not claim.started
    assert claim.run_id == winner


def test_every_foreign_key_into_units_is_indexed(db):
    """Deleting a unit checks every table that refers to it, and an unindexed
    reference is a full scan per unit.  Three of them were unindexed, which
    made deleting one derived version of the CIT take minutes - 3 000 units,
    each scanning 279 000 source lines.
    """
    names = {r[0] for r in db.conn.execute(
        "SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")}
    for index in ("idx_units_parent", "idx_source_lines_unit", "idx_source_lines_intended",
                  "idx_diffs_unit", "idx_diffs_related", "idx_links_earlier",
                  "idx_links_later"):
        assert index in names, index


def test_act_round_trip(db):
    store(db)
    act = db.get_act("DU/1992/86")
    assert act["display_address"] == "Dz.U. 1992 nr 21 poz. 86"
    assert json.loads(act["keywords_json"]) == ["podatki"]
    assert db.get_references(act["id"])[0]["target"] == "DU/1991/216"


def test_reimport_replaces_rather_than_duplicates(db):
    store(db)
    store(db)
    assert db.stats()["acts"] == 1
    assert db.stats()["texts"] == 1
    act = db.get_act("DU/1992/86")
    text = db.primary_text(act["id"])
    rows = db.get_units(text["id"])
    assert [r["citation"] for r in rows if r["unit_type"] == "article"] == ["art. 1"]


def test_units_keep_document_order_and_hierarchy(db):
    _act_id, text_id, count = store(db)
    rows = db.get_units(text_id)
    assert count == len(rows)
    assert [r["seq"] for r in rows] == sorted(r["seq"] for r in rows)
    by_citation = {r["citation"]: r for r in rows}
    art = by_citation["art. 1"]
    ust2 = by_citation["art. 1 ust. 2"]
    assert ust2["parent_id"] == art["id"]
    assert ust2["depth"] == art["depth"] + 1
    assert by_citation["art. 1 ust. 2 pkt 2 lit. a"]["parent_id"] == \
        by_citation["art. 1 ust. 2 pkt 2"]["id"]


def test_intro_and_common_part_are_stored_separately(db):
    _act_id, text_id, _ = store(db)
    ust2 = db.get_unit_by_path(text_id, "art_1/ust_2")
    assert ust2["intro_text"] == "Zwalnia się od podatku:"
    assert ust2["outro_text"] == "– w zakresie określonym w odrębnych przepisach."
    assert ust2["text"] is None
    pkt1 = db.get_unit_by_path(text_id, "art_1/ust_2/pkt_1")
    assert pkt1["text"] == "dochody z gospodarki leśnej;"
    assert pkt1["intro_text"] is None


def test_source_lines_come_back_by_position_in_the_file(db):
    """The query the review card's evidence is built from.

    Selecting by ordinal rather than by unit is the whole point: a line filed
    under no unit at all - a heading the parser dropped - is invisible to
    `get_source_lines_for_units` and is exactly what explains the finding.
    """
    from polish_law_toolkit.diffing import SourceLine

    act_id, text_id, _ = store(db)
    other = db.replace_text(act_id, text_type="O", text_type_label="oryginał",
                            file_name="x.pdf", source_url="u", source_format="pdf",
                            sha256="b" * 64, byte_size=1, page_count=1,
                            basis_note=None, stats={}, warnings=[])
    db.replace_source_lines(act_id, text_id, [
        SourceLine(i, 1, f"wiersz {i}", "text", None) for i in range(1, 12)
    ])
    db.replace_source_lines(act_id, other, [
        SourceLine(3, 1, "z innej wersji", "text", None)])
    db.conn.commit()

    # overlapping and adjacent spans are one range, and no line comes back twice
    rows = db.get_source_lines_in_spans(text_id, [(1, 4), (3, 5), (6, 7), (10, 20)])
    assert [r["ordinal"] for r in rows] == [1, 2, 3, 4, 5, 6, 7, 10, 11]
    assert "z innej wersji" not in [r["text"] for r in rows]
    assert db.get_source_lines_in_spans(text_id, []) == []


def test_subtree_and_ancestors(db):
    _act_id, text_id, _ = store(db)
    pkt2 = db.get_unit_by_path(text_id, "art_1/ust_2/pkt_2")
    subtree = db.get_subtree(pkt2["id"])
    assert [r["citation"] for r in subtree] == [
        "art. 1 ust. 2 pkt 2",
        "art. 1 ust. 2 pkt 2 lit. a",
        "art. 1 ust. 2 pkt 2 lit. b",
    ]
    lit_a = db.get_unit_by_path(text_id, "art_1/ust_2/pkt_2/lit_a")
    assert [r["citation"] for r in db.get_ancestors(lit_a["id"])] == [
        "art. 1", "art. 1 ust. 2", "art. 1 ust. 2 pkt 2",
    ]


def test_fulltext_search_finds_provisions(db):
    store(db)
    hits = db.search("gospodarki leśnej")
    assert hits and hits[0]["citation"] == "art. 1 ust. 2 pkt 1"
    assert SNIPPET_OPEN in hits[0]["snippet"]


def test_fulltext_search_ignores_diacritics(db):
    store(db)
    assert db.search("lesnej")
    assert db.search("dochodow")


def test_fulltext_search_can_be_scoped_to_one_act(db):
    act_id, _text_id, _ = store(db)
    other = dict(META, ELI="DU/2004/535", pos=535, year=2004,
                 displayAddress="Dz.U. 2004 nr 54 poz. 535", title="Ustawa o VAT")
    store(db, meta=other, lines=[line(97, "Art. 1. Ustawa reguluje gospodarki leśnej sprawy.")])
    assert len(db.search("gospodarki")) == 2
    assert len(db.search("gospodarki", act_id=act_id)) == 1


def test_search_by_citation(db):
    store(db)
    hits = db.search('"art. 1 ust. 2 pkt 1"')
    assert hits and hits[0]["citation"] == "art. 1 ust. 2 pkt 1"


def test_import_run_is_logged(db):
    run_id = db.start_run("Dz.U. 1992 nr 21 poz. 86", None, None)
    db.finish_run(run_id, "ok", eli="DU/1992/86", text_type="U", stats={"total_units": 8})
    run = db.recent_runs(1)[0]
    assert (run["status"], run["eli"], run["text_type"]) == ("ok", "DU/1992/86", "U")
    assert json.loads(run["stats_json"])["total_units"] == 8


def test_a_background_run_reports_its_own_progress(db):
    act_id, _text_id, _n = store(db)
    run_id = db.start_run("DU/1992/86", "DU/1992/86", None, kind="history",
                          act_id=act_id)
    assert db.get_run(run_id)["status"] == "running"
    assert [r["id"] for r in db.running_runs()] == [run_id]
    assert db.running_run_for_act(act_id)["id"] == run_id

    db.update_run_progress(run_id, "wersja 1/2")
    assert db.get_run(run_id)["progress"] == "wersja 1/2"

    db.finish_run(run_id, "ok", stats={"versions_imported": 2})
    assert db.running_runs() == []
    assert db.running_run_for_act(act_id) is None
    finished = db.get_run(run_id)
    assert finished["status"] == "ok" and finished["progress"] is None
    assert finished["kind"] == "history"


def test_one_act_is_not_downloaded_twice_at_once(db):
    """A second claim on an act already being fetched is refused, not queued.

    Two runs over one act is that act downloaded twice: the second re-fetches
    and re-parses everything the first has just written, over the top of it.
    """
    act_id, _text_id, _n = store(db)
    first = db.claim_run("Dz.U. 1992 nr 21 poz. 86", "DU/1992/86", None,
                         kind="full", act_id=act_id, target="DU/1992/86")
    assert first.started

    # The same act under a different spelling, and by act id alone.
    again = db.claim_run("DU/1992/86", "DU/1992/86", None, kind="update",
                         act_id=None, target="DU/1992/86")
    assert (again.started, again.run_id) == (False, first.run_id)
    by_id = db.claim_run("co innego", None, None, kind="update",
                         act_id=act_id, target="DU/2004/535")
    assert (by_id.started, by_id.run_id) == (False, first.run_id)

    # Another act is nobody's business but its own.
    other = db.claim_run("DU/2004/535", None, None, target="DU/2004/535")
    assert other.started and other.run_id != first.run_id

    # And once the first is over, the act is free again.
    db.finish_run(first.run_id, "ok")
    third = db.claim_run("DU/1992/86", "DU/1992/86", None, act_id=act_id,
                         target="DU/1992/86")
    assert third.started and third.run_id != first.run_id


def test_a_model_reading_is_not_in_the_way_of_a_download(db):
    """A run that waits on a remote service, not on a PDF, holds no claim on the act."""
    act_id, _text_id, _n = store(db)
    db.start_run("DU/1992/86", "DU/1992/86", None, kind="propose", act_id=act_id)
    claim = db.claim_run("DU/1992/86", "DU/1992/86", None, kind="full",
                         act_id=act_id, target="DU/1992/86")
    assert claim.started






def test_stopping_a_queued_run_and_starting_it_are_one_decision(db):
    """Only one of them can win, and the loser is told rather than left guessing.

    Both write `working_since`-conditioned rows in a single statement, because
    reading first and deciding second leaves the window where the other side
    writes in between - and then a job runs to completion over a row somebody
    has already been shown as stopped.
    """
    run_id = db.claim_run("DU/1992/86", None, None, target="DU/1992/86").run_id
    assert db.stop_queued_run(run_id)
    assert not db.mark_run_working(run_id)
    assert db.get_run(run_id)["status"] == "stopped"
    # A stopped run frees its act at once - `idx_runs_one_per_target` is
    # partial on 'running' - which is the point of stopping it.
    assert db.claim_run("DU/1992/86", None, None, target="DU/1992/86").started


def test_a_run_already_working_cannot_be_stopped_as_if_it_were_queued(db):
    run_id = db.claim_run("DU/1992/86", None, None, target="DU/1992/86").run_id
    assert db.mark_run_working(run_id)
    assert not db.stop_queued_run(run_id)
    assert db.get_run(run_id)["status"] == "running"


def test_stopping_a_working_run_keeps_what_it_had_already_counted(db):
    """`finish_run` replaces `stats_json`; this must not, or a sweep killed
    halfway would lose the record of the half it did."""
    run_id = db.start_run("DU/1992/86", None, None, kind="update")
    db.merge_run_stats(run_id, {"akty": ["DU/1992/86"]})
    assert db.stop_working_run(run_id)
    run = db.get_run(run_id)
    assert run["status"] == "stopped" and run["progress"] is None
    assert json.loads(run["stats_json"])["akty"] == ["DU/1992/86"]
    # And a run already closed keeps its own verdict.
    assert not db.stop_working_run(run_id)


def test_a_stopped_run_survives_the_startup_sweep(db):
    """Like a suspended one: it is already closed and carries the account of
    what it tore.  Only 'running' is a lie the sweep has to correct."""
    run_id = db.start_run("DU/1992/86", None, None, kind="update")
    db.stop_working_run(run_id)
    assert db.interrupt_running_runs() == []
    assert db.get_run(run_id)["status"] == "stopped"


def test_a_search_for_a_percent_sign_or_underscore_matches_them_literally(db):
    store(db)
    assert db.list_acts("%") == []
    assert db.list_acts("_") == []
    assert db.list_acts("\\") == []
    assert len(db.list_acts("dochodowym")) == 1


def test_finishing_a_run_without_figures_keeps_those_collected_so_far(db):
    run_id = db.start_run("DU/1992/86", "DU/1992/86", None, kind="history")
    db.merge_run_stats(run_id, {"etapy": 2})

    db.finish_run(run_id, "error", error="boom")

    run = db.get_run(run_id)
    assert json.loads(run["stats_json"]) == {"etapy": 2}
    db.finish_run(run_id, "ok", stats={"etapy": 5})
    assert json.loads(db.get_run(run_id)["stats_json"]) == {"etapy": 5}


def test_interrupting_runs_names_exactly_the_rows_it_closed(db):
    run_id = db.start_run("DU/1992/86", "DU/1992/86", None, kind="history")
    assert db.interrupt_running_runs() == [run_id]
    assert db.interrupt_running_runs() == []


def test_list_acts_filters(db):
    store(db)
    assert len(db.list_acts()) == 1
    assert len(db.list_acts("dochodowym")) == 1
    assert len(db.list_acts("nieistniejące")) == 0
    assert db.list_acts()[0]["unit_count"] == 7


def test_source_lines_cover_every_pdf_line_with_kind_and_note_number(db):
    """Not just body/annex lines: a footnote, a margin note, a running header."""
    from polish_law_toolkit.diffing import assignments_to_lines
    from polish_law_toolkit.parsing import build_tree
    from polish_law_toolkit.pdf.model import PdfDocument, PdfLine
    from polish_law_toolkit.pdf.notes import _assemble_footnotes, _collect_margin_notes

    lines = [
        PdfLine(page=1, top=47.0, x0=71, x1=467, size=9.0, bold=False,
               text="Kancelaria Sejmu", kind="header"),
        PdfLine(page=1, top=100.0, x0=97, x1=400, size=12.0, bold=False,
               text="Art. 1. Ustawa reguluje.", kind="body"),
        PdfLine(page=1, top=700.0, x0=71, x1=400, size=10.0, bold=False,
               text="jakiś przypis", kind="footnote", lead_ref=1),
        PdfLine(page=1, top=150.0, x0=490, x1=560, size=10.0, bold=False,
               text="Opracowano na podstawie", kind="margin"),
    ]
    _footnotes, footnote_numbers, _stray = _assemble_footnotes(lines)
    _notes, margin_numbers = _collect_margin_notes(lines)
    doc = PdfDocument(
        page_count=1, body_size=12.0, lines=lines, indent_ladder=[71.0, 97.0],
        footnote_line_numbers=footnote_numbers, margin_line_numbers=margin_numbers,
    )
    parsed = build_tree(doc)
    act_id = db.upsert_act(META)
    text_id = db.replace_text(
        act_id, text_type="U", text_type_label="tekst ujednolicony",
        file_name="f.pdf", source_url="", source_format="pdf",
        sha256="x" * 64, byte_size=1, page_count=1, basis_note=None,
        stats=parsed.stats, warnings=[])
    unit_ids = db.insert_units(act_id, text_id, parsed.root)
    db.replace_source_lines(
        act_id, text_id, assignments_to_lines(doc.lines, parsed.assignments, unit_ids)
    )
    db.conn.commit()

    rows = {r["ordinal"]: r for r in db.get_source_lines(text_id)}
    assert set(rows) == {0, 1, 2, 3}
    assert rows[0]["role"] == "running_head" and rows[0]["kind"] == "header"
    assert rows[1]["role"] == "marker" and rows[1]["kind"] == "body"
    assert rows[2]["role"] == "footnote" and rows[2]["note_number"] == 1
    assert rows[3]["role"] == "margin" and rows[3]["note_number"] == 1


def test_a_remote_digest_is_recorded_whether_or_not_it_differs(db):
    """"Looked again, identical" is a finding, and has to survive as one.

    Only the file that actually differs is counted as republished; the one
    that matched still carries a stamp, so the interface can tell it from a
    file nobody has compared since the import.
    """
    act_id, text_id, _units = store(db)
    same = db.replace_text(
        act_id, text_type="O", text_type_label="tekst ogłoszony",
        file_name="o.pdf", source_url="", source_format="pdf", sha256="zgodny",
        byte_size=1, page_count=1, basis_note=None, stats={}, warnings=[],
        make_primary=False,
    )
    db.record_remote_digest(same, "zgodny")
    db.record_remote_digest(text_id, "coś zupełnie innego")
    db.conn.commit()

    rows = {r["id"]: r for r in db.conn.execute(
        "SELECT id, remote_sha256, remote_checked_at FROM act_texts")}
    assert rows[same]["remote_checked_at"] and rows[text_id]["remote_checked_at"]
    summary = db.act_summary(act_id)
    assert summary["texts_republished"] == 1
    assert summary["republished_unified"] == 1
    assert summary["remote_checked_at"]


# ------------------------------------------------------- provenance migration


def test_stage_versions_tells_unknown_apart_from_out_of_date(db):
    """The distinction the whole feature rests on, asserted at the query."""
    act_id, text_id, _n = store(db)
    by_stage = {s.stage: s for s in db.stage_versions(act_id)}

    # Nothing has checked this text yet: no stamp, and that is unknown.
    assert by_stage["kontrola"].status == "nieznana"
    assert by_stage["kontrola"].unknown == 1

    db.stamp_stage(text_id, "kontrola", "0.0.1")
    db.conn.commit()
    assert {s.stage: s.status for s in db.stage_versions(act_id)}["kontrola"] \
        == "nieaktualna"

    db.stamp_stage(text_id, "kontrola", by_stage["kontrola"].current)
    db.conn.commit()
    assert {s.stage: s.status for s in db.stage_versions(act_id)}["kontrola"] \
        == "aktualna"


def test_a_session_named_for_a_run_is_not_left_named_when_its_connection_goes_back_to_the_pool(
        tmp_path):
    path = tmp_path / "acts.sqlite3"
    name = "polish_law_toolkit-run-77"
    with Database(path) as first:
        first.name_session(name)
    # The pool keeps the server-side session after the object is closed; a name left on
    # it would make whoever borrows it next look like the run's own session.
    with Database(path) as other:
        assert other.conn.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE application_name = %s "
            "AND datname = current_database()", (name,)).fetchone()[0] == 0
