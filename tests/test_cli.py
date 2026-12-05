"""The command line interface, over a database built in memory."""

from pathlib import Path

import pytest

from polish_law_toolkit.cli import main
# `cmd_verify` lives here, so this is where the names it looks up are.
from polish_law_toolkit.cli.commands import maintenance as cli_verify
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from helpers.acts import META, store


@pytest.fixture
def data_dir(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        store(db)
    return str(tmp_path)


def run(data_dir, *args, capsys):
    code = main(["--data-dir", data_dir, *args])
    return code, capsys.readouterr().out


def test_show_prints_the_whole_act(data_dir, capsys):
    code, out = run(data_dir, "show", "DU/1992/86", capsys=capsys)
    assert code == 0
    assert "Ustawa o podatku dochodowym od osób prawnych" in out
    assert "Ustawa reguluje opodatkowanie dochodów osób prawnych." in out
    assert "dochody z gospodarki leśnej;" in out


def test_show_does_not_annotate_the_common_part(data_dir, capsys):
    _code, out = run(data_dir, "show", "DU/1992/86", capsys=capsys)
    assert "część wspólna" not in out
    assert "– w zakresie określonym w odrębnych przepisach." in out


def test_common_part_prints_after_the_enumeration_it_closes(data_dir, capsys):
    """It applies to every item, so printing it first would misread the law."""
    _code, out = run(data_dir, "show", "DU/1992/86", capsys=capsys)
    intro = out.index("Zwalnia się od podatku:")
    last_item = out.index("z hodowli;")
    common = out.index("w zakresie określonym w odrębnych przepisach.")
    assert intro < last_item < common


def test_show_one_branch_by_path(data_dir, capsys):
    _code, out = run(data_dir, "show", "DU/1992/86", "--unit", "art_1/ust_2/pkt_2", capsys=capsys)
    assert "z uprawy zbóż," in out
    assert "dochody z gospodarki leśnej;" not in out   # a sibling punkt


def test_show_respects_max_depth(data_dir, capsys):
    _code, out = run(data_dir, "show", "DU/1992/86", "--max-depth", "1", capsys=capsys)
    assert "Ustawa reguluje opodatkowanie" in out       # art. 1 ust. 1
    assert "dochody z gospodarki leśnej;" not in out    # a punkt, one level deeper


def test_unknown_act_reports_and_exits_nonzero(data_dir, capsys):
    code, out = run(data_dir, "show", "DU/1999/1", capsys=capsys)
    assert code == 1
    assert "not in the database" in out


def test_show_an_act_with_no_stored_text_reports_and_exits_nonzero(data_dir, capsys):
    settings = Settings(root=Path(data_dir))
    with Database(settings.database_url) as db:
        db.upsert_act({**META, "ELI": "DU/2004/535", "year": 2004, "pos": 535,
                       "address": "WDU20040540535",
                       "displayAddress": "Dz.U. 2004 nr 54 poz. 535"})
        db.conn.commit()
    code, out = run(data_dir, "show", "DU/2004/535", capsys=capsys)
    assert code == 1
    assert "no stored text" in out


def test_search_within_an_act_given_an_invalid_address_exits_nonzero(data_dir, capsys):
    code, out = run(data_dir, "search", "podatek", "--act", "to nie jest adres",
                    capsys=capsys)
    assert code == 1
    assert out.strip()


def test_list_and_search(data_dir, capsys):
    _code, out = run(data_dir, "list", capsys=capsys)
    assert "DU/1992/86" in out

    _code, out = run(data_dir, "search", "gospodarki leśnej", capsys=capsys)
    assert "art. 1 ust. 2 pkt 1" in out
    assert "«gospodarki»" in out    # the FTS snippet marks the hit


def test_verify_reports_every_check_including_the_passing_ones(data_dir, capsys, monkeypatch):
    """A report that only appears on failure cannot tell you an act was checked."""
    from polish_law_toolkit.verify import Check, Report

    monkeypatch.setattr(cli_verify, "extract_document", lambda payload, **_: object())
    monkeypatch.setattr(cli_verify.EliClient, "download", lambda self, act, rend, **_kw: (b"%PDF", None))
    monkeypatch.setattr(cli_verify, "verify_text", lambda *a, **k: Report(checks=[
        Check("coverage", "Pokrycie tekstu", True, "99,98% znaków PDF", 0.9998),
        Check("unit_text", "Jednostki bez treści", True, "brak", 0.0),
    ]))

    code, out = run(data_dir, "verify", "DU/1992/86", capsys=capsys)
    assert code == 0
    assert "kontrola   : zaliczona" in out
    assert "Pokrycie tekstu" in out and "99,98%" in out
    assert "Jednostki bez treści" in out


def test_verify_exits_nonzero_when_a_check_fails(data_dir, capsys, monkeypatch):
    from polish_law_toolkit.verify import Check, Report

    monkeypatch.setattr(cli_verify, "extract_document", lambda payload, **_: object())
    monkeypatch.setattr(cli_verify.EliClient, "download", lambda self, act, rend, **_kw: (b"%PDF", None))
    monkeypatch.setattr(cli_verify, "verify_text", lambda *a, **k: Report(checks=[
        Check("coverage", "Pokrycie tekstu", False, "81,00% znaków PDF", 0.81),
    ]))

    code, out = run(data_dir, "verify", "DU/1992/86", capsys=capsys)
    assert code == 1
    assert "UWAGI" in out and "81,00%" in out


def test_verify_refresh_stores_what_the_source_is_serving(data_dir, capsys, monkeypatch):
    """The comparison used to live as long as the terminal window.

    Both halves are asserted on purpose: the printed sentence is a contract
    with whoever runs the command, and the stored digest is what lets the
    pages say the same thing without anybody running it again.
    """
    from polish_law_toolkit.verify import Check, Report

    monkeypatch.setattr(cli_verify, "extract_document", lambda payload, **_: object())
    monkeypatch.setattr(cli_verify.EliClient, "download",
                        lambda self, act, rend, **_kw: (b"%PDF-inny", None))
    monkeypatch.setattr(cli_verify, "verify_text", lambda *a, **k: Report(checks=[
        Check("coverage", "Pokrycie tekstu", True, "99,98% znaków PDF", 0.9998),
    ]))

    _code, out = run(data_dir, "verify", "DU/1992/86", "--refresh", capsys=capsys)
    assert "opublikowała ten tekst ponownie" in out
    with Database(Path(data_dir) / "acts.sqlite3") as db:
        act_id = db.get_act("DU/1992/86")["id"]
        summary = db.act_summary(act_id)
        assert summary["texts_republished"] == 1
        assert summary["remote_checked_at"]


def test_verify_refresh_records_a_file_that_still_matches(data_dir, capsys, monkeypatch):
    """"Nobody compared" and "compared, identical" must not be one state."""
    from polish_law_toolkit.verify import Check, Report

    with Database(Path(data_dir) / "acts.sqlite3") as db:
        held = db.conn.execute("SELECT sha256 FROM act_texts").fetchone()["sha256"]

    monkeypatch.setattr(cli_verify, "extract_document", lambda payload, **_: object())
    monkeypatch.setattr(cli_verify, "sha256", lambda payload: held)
    monkeypatch.setattr(cli_verify.EliClient, "download",
                        lambda self, act, rend, **_kw: (b"%PDF", None))
    monkeypatch.setattr(cli_verify, "verify_text", lambda *a, **k: Report(checks=[
        Check("coverage", "Pokrycie tekstu", True, "99,98% znaków PDF", 0.9998),
    ]))

    _code, out = run(data_dir, "verify", "DU/1992/86", "--refresh", capsys=capsys)
    assert "opublikowała ten tekst ponownie" not in out
    with Database(Path(data_dir) / "acts.sqlite3") as db:
        summary = db.act_summary(db.get_act("DU/1992/86")["id"])
        assert summary["texts_republished"] == 0
        assert summary["remote_checked_at"]


def test_verify_reports_an_act_it_does_not_have(data_dir, capsys):
    code, out = run(data_dir, "verify", "DU/1999/1", capsys=capsys)
    assert code == 1
    assert "not in the database" in out


# ------------------------------------------------------------ importing an act

def _full_import(monkeypatch, *stages):
    """Stand `import_everything` in for the network, handing back `stages`;
    returns what each call was asked."""
    from polish_law_toolkit import full_import as full

    asked: list[dict] = []

    def import_everything(reference, client, db, *, on_stage=None, on_result=None,
                          refresh=False, **kw):
        asked.append({"reference": reference, "refresh": refresh})
        for stage in stages:
            on_result(stage)
        return full.FullResult(requested=reference, eli="DU/1992/86",
                               stages=list(stages))

    monkeypatch.setattr(full, "import_everything", import_everything)
    return asked


def _one_rendition(monkeypatch):
    """Stand `import_act` in, and make the whole import a failure to reach."""
    from polish_law_toolkit.cli.commands import imports
    from polish_law_toolkit import full_import as full

    asked: list[dict] = []

    def import_act(reference, client, db, **kw):
        asked.append({"reference": reference, **kw})
        return {"error": "nie tym razem", "failed_stage": "download"}

    def import_everything(*a, **kw):
        raise AssertionError("one rendition was asked for, not the whole act")

    monkeypatch.setattr(imports, "import_act", import_act)
    monkeypatch.setattr(full, "import_everything", import_everything)
    return asked


@pytest.mark.parametrize("flags,refresh", [(["--refresh"], True), ([], False)])
def test_import_refresh_reaches_the_whole_import(data_dir, capsys, monkeypatch,
                                                 flags, refresh):
    from polish_law_toolkit.full_import import StageResult

    asked = _full_import(monkeypatch, StageResult("ujednolicony", "ok"))
    run(data_dir, "import", "DU/1992/86", *flags, capsys=capsys)
    assert asked == [{"reference": "DU/1992/86", "refresh": refresh}]


@pytest.mark.parametrize("flags", [["--text-type", "O"], ["--max-pages", "3"],
                                   ["--tylko-tekst"]])
def test_asking_about_one_rendition_imports_that_rendition_alone(
        data_dir, capsys, monkeypatch, flags):
    """`--text-type` and `--max-pages` are both about reading one particular
    rendition, so either implies `--tylko-tekst` rather than being quietly
    ignored by a whole import that has no use for them."""
    asked = _one_rendition(monkeypatch)
    code, out = run(data_dir, "import", "DU/1992/86", *flags, capsys=capsys)
    assert len(asked) == 1
    assert asked[0]["text_type"] == ("O" if "--text-type" in flags else None)
    assert asked[0]["max_pages"] == (3 if "--max-pages" in flags else None)
    assert asked[0]["refresh"] is False
    assert code == 1 and "FAILED at stage 'download'" in out


def test_one_rendition_with_refresh_is_fetched_again(data_dir, capsys, monkeypatch):
    asked = _one_rendition(monkeypatch)
    run(data_dir, "import", "DU/1992/86", "--tylko-tekst", "--refresh", capsys=capsys)
    assert asked[0]["refresh"] is True


def test_an_import_that_stored_no_text_exits_nonzero(data_dir, capsys, monkeypatch):
    """No stage failed outright, and none stored a text either - an exit code
    of 0 would tell a script driving this that the act is now readable."""
    from polish_law_toolkit.full_import import StageResult

    _full_import(monkeypatch, StageResult("eli", "ok"),
                 StageResult("teksty-jednolite", "pominięty"))
    code, out = run(data_dir, "import", "DU/1992/86", capsys=capsys)
    assert code == 1
    assert "Nie zapisano żadnego tekstu" in out


@pytest.mark.unified
def test_an_import_whose_every_stage_did_its_work_exits_zero(
        data_dir, capsys, monkeypatch):
    from polish_law_toolkit.full_import import StageResult

    _full_import(monkeypatch, StageResult("ujednolicony", "ok"),
                 StageResult("pierwotny", "uwagi", "kontrola nie przeszła"),
                 StageResult("instrukcje", "pominięty"))
    code, _out = run(data_dir, "import", "DU/1992/86", capsys=capsys)
    assert code == 0


# ------------------------------------------- the pages an import leaves to OCR

def _waiting_pages(data_dir):
    with Database(Settings(root=Path(data_dir)).database_url) as db:
        [text_id] = [t["id"] for t in db.get_texts(1)]
        db.replace_page_visual(text_id, "r1", "0.2.0", [
            {"page": n, "ink_ratio": 0.0, "blobs": [], "ocr_status": "w_kolejce"}
            for n in (1, 2)])
        db.conn.commit()


def test_an_import_reads_the_pages_it_left_waiting_before_it_ends(
        data_dir, capsys, monkeypatch):
    from polish_law_toolkit.full_import import StageResult
    from polish_law_toolkit.visual import act as visual_act

    _full_import(monkeypatch, StageResult("ujednolicony", "ok"))
    _waiting_pages(data_dir)
    read = []
    monkeypatch.setattr(visual_act, "generate_for_act",
                        lambda *a, **kw: read.append(kw) or [])
    run(data_dir, "import", "DU/1992/86", capsys=capsys)
    assert read and read[0]["pending_only"] is True


def test_an_import_told_not_to_ocr_leaves_the_pages_and_says_how_to_read_them(
        data_dir, capsys, monkeypatch):
    from polish_law_toolkit.full_import import StageResult
    from polish_law_toolkit.visual import act as visual_act

    _full_import(monkeypatch, StageResult("ujednolicony", "ok"))
    _waiting_pages(data_dir)
    monkeypatch.setattr(visual_act, "generate_for_act",
                        lambda *a, **kw: pytest.fail("OCR ran"))
    _code, out = run(data_dir, "import", "DU/1992/86", "--bez-ocr", capsys=capsys)
    assert "2 stron czeka" in out and "--zalegle" in out


def test_the_backlog_option_with_nothing_waiting_has_nothing_to_do(
        data_dir, capsys, monkeypatch):
    monkeypatch.setattr(cli_verify, "generate_for_act",
                        lambda *a, **kw: pytest.fail("read something"))
    code, out = run(data_dir, "wizualna", "DU/1992/86", "--zalegle", capsys=capsys)
    assert code == 0 and "Nic do dokończenia" in out


def test_the_backlog_option_reads_only_the_pages_that_wait(
        data_dir, capsys, monkeypatch):
    _waiting_pages(data_dir)
    asked = []
    monkeypatch.setattr(cli_verify, "generate_for_act",
                        lambda *a, **kw: asked.append(kw) or [])
    run(data_dir, "wizualna", "DU/1992/86", "--zalegle", capsys=capsys)
    assert asked[0]["pending_only"] is True and asked[0]["ocr"] is True


# ------------------------------------------------------------- ujednolicone


def _sweeping(monkeypatch, report):
    """The sweep replaced by one that returns `report` - the CLI's job is the
    claim, the exit code and the printing, not the fetching."""
    from polish_law_toolkit.modules.unified import cli as cli_unified
    from polish_law_toolkit.modules.unified import jobs as unified_jobs

    monkeypatch.setattr(cli_unified, "EliClient", lambda settings: object())
    monkeypatch.setattr(unified_jobs, "sweep", lambda *a, **k: report)


def test_ujednolicone_sprawdz_reports_the_sweep_and_exits_zero(data_dir, capsys, monkeypatch):
    from polish_law_toolkit.modules.unified.jobs import SweepReport

    _sweeping(monkeypatch, SweepReport(checked=1, unchanged=1))
    code, out = run(data_dir, "ujednolicone", "sprawdz", "DU/1992/86", capsys=capsys)

    assert code == 0
    assert "zakończone" not in out and ": ok" in out
    assert "aktów sprawdzonych: 1" in out


def test_ujednolicone_sprawdz_exits_one_when_an_act_would_not_answer(data_dir, capsys, monkeypatch):
    from polish_law_toolkit.modules.unified.jobs import SweepReport

    _sweeping(monkeypatch, SweepReport(checked=1, failed=["DU/1992/86: HTTP 503"]))
    code, out = run(data_dir, "ujednolicone", "sprawdz", capsys=capsys)

    assert code == 1
    assert "DU/1992/86: HTTP 503" in out


def test_ujednolicone_sprawdz_does_not_start_a_second_run_over_a_running_one(
        data_dir, capsys, monkeypatch):
    from polish_law_toolkit.modules.unified import jobs as unified_jobs
    from polish_law_toolkit.modules.unified.jobs import SweepReport

    _sweeping(monkeypatch, SweepReport())
    settings = Settings(root=Path(data_dir))
    with Database(settings.database_url) as db:
        held = unified_jobs.claim(db)
        db.conn.commit()
        assert held.started

    code, out = run(data_dir, "ujednolicone", "sprawdz", capsys=capsys)

    assert code == 2
    assert f"/importy/{held.run_id}" in out


def test_ujednolicone_stan_and_historia_read_the_register(data_dir, capsys):
    from polish_law_toolkit.modules.unified import registry

    settings = Settings(root=Path(data_dir))
    with Database(settings.database_url) as db:
        act = db.get_act("DU/1992/86")
        for digest, at in (("aaa", "2026-10-01T06:00:00"), ("aaa", "2026-10-01T18:00:00"),
                           ("bbb", "2026-10-02T06:00:00")):
            sighted = registry.register_sighting(
                db, settings, act, digest=digest, payload=b"%PDF-" + digest.encode(),
                file_name="D19920086Lj.pdf", source_url="https://example/x.pdf", seen_at=at)
            db.record_unified_check(act["id"], sighted.outcome, checked_at=at)
        db.conn.commit()

    code, out = run(data_dir, "ujednolicone", "stan", capsys=capsys)
    assert code == 0 and "DU/1992/86" in out and "wersji 2" in out and "CZEKA NA ODCZYT" in out

    code, out = run(data_dir, "ujednolicone", "historia", "DU/1992/86", capsys=capsys)
    assert code == 0
    assert "wersja 1" in out and "wersja 2" in out
    assert "2026-10-01T06:00:00 → 2026-10-01T18:00:00 (2 sprawdzeń)" in out


def test_one_act_raising_does_not_stop_the_rest_of_the_list_and_leaves_no_run_open(
        data_dir, capsys, monkeypatch):
    """An exception outside the stages used to end the command with a
    traceback, skip the remaining acts and leave the act's run at 'running'."""
    from polish_law_toolkit import full_import as full
    from polish_law_toolkit.full_import import StageResult

    def import_everything(reference, client, db, *, on_stage=None, on_result=None,
                          refresh=False, **kw):
        if reference == "DU/1992/86":
            raise RuntimeError("baza padła")
        stage = StageResult("ujednolicony", "ok")
        on_result(stage)
        return full.FullResult(requested=reference, eli=reference, stages=[stage])

    monkeypatch.setattr(full, "import_everything", import_everything)
    code, out = run(data_dir, "import", "DU/1992/86", "DU/1964/296", capsys=capsys)
    assert code == 1
    assert "baza padła" in out
    assert "DU/1964/296" in out
    with Database(Settings(root=Path(data_dir)).database_url) as db:
        assert db.running_runs() == []


def test_an_act_a_server_is_already_importing_is_left_alone_by_the_command(
        data_dir, capsys, monkeypatch):
    from polish_law_toolkit.jobs import target_of

    asked = _full_import(monkeypatch)
    with Database(Settings(root=Path(data_dir)).database_url) as db:
        db.claim_run("DU/1992/86", None, None, kind="full",
                     target=target_of("DU/1992/86"), job="import")
    code, out = run(data_dir, "import", "DU/1992/86", capsys=capsys)
    assert code == 1
    assert "już obsługiwany" in out
    assert asked == []
