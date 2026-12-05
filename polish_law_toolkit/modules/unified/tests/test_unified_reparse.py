"""Reading the held texts again with today's parser: who is asked, and who is spared."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from polish_law_toolkit import PARSER_VERSION
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.full_import import FullResult, StageResult
from polish_law_toolkit.modules.unified import jobs
from polish_law_toolkit.web.app import create_app
from helpers.acts import META, store

OTHER = dict(META, ELI="DU/2000/1", year=2000, pos=1,
             displayAddress="Dz.U. 2000 nr 1 poz. 1",
             title="Ustawa o czymś innym", references={})


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    return made


def stamp(db, text_id, version):
    db.conn.execute("UPDATE act_texts SET parser_version = %s WHERE id = %s",
                    (version, text_id))
    db.conn.commit()


def two_acts(db, *, first="stara", second="stara"):
    """META (the favorite) and OTHER, each holding a text stamped as asked."""
    _, first_text, _ = store(db, META)
    stamp(db, first_text, first)
    act_id = db.upsert_act(OTHER)
    second_text = db.replace_text(
        act_id, text_type="U", text_type_label="tekst ujednolicony",
        file_name="x.pdf", source_url="https://example/x.pdf", source_format="pdf",
        sha256="def", byte_size=1, page_count=1, basis_note="", stats={}, warnings=[])
    stamp(db, second_text, second)
    db.add_unified_favorite("DU/1992/86")
    db.conn.commit()
    return first_text, second_text


class Recorder:
    """Stands in for `reprocess_act`: records the request and stamps the text read."""

    def __init__(self, fail=()):
        self.calls, self.fail = [], set(fail)

    def __call__(self, db, client, act_id, *, stages, only_text_id, **_):
        self.calls.append((act_id, tuple(stages), only_text_id))
        result = FullResult(requested=str(act_id))
        if act_id in self.fail:
            result.stages.append(StageResult("tekst", "error", "ValueError: zepsuty"))
            return result
        db.conn.execute("UPDATE act_texts SET parser_version = %s WHERE id = %s",
                        (PARSER_VERSION, only_text_id))
        return result


def test_only_the_favorites_are_read_when_that_scope_is_asked(settings):
    with Database(settings.database_url) as db:
        two_acts(db)
        stale, current, _ = jobs.reparse_candidates(db, "ulubione")
        assert [act["eli"] for act, _ in stale] == ["DU/1992/86"]
        everything, _, _ = jobs.reparse_candidates(db, "wszystkie")
        assert [act["eli"] for act, _ in everything] == ["DU/1992/86", "DU/2000/1"]


def test_an_act_already_read_by_the_current_parser_is_not_read_again(settings):
    with Database(settings.database_url) as db:
        two_acts(db, first=PARSER_VERSION)
        stale, current, _ = jobs.reparse_candidates(db, "wszystkie")
        assert [act["eli"] for act, _ in stale] == ["DU/2000/1"]
        assert current == 1


def test_a_text_with_no_stamp_counts_as_read_by_an_older_parser(settings):
    with Database(settings.database_url) as db:
        two_acts(db, first=None, second=PARSER_VERSION)
        stale, _, _ = jobs.reparse_candidates(db, "wszystkie")
        assert [act["eli"] for act, _ in stale] == ["DU/1992/86"]


def test_an_act_without_a_unified_text_is_counted_and_passed_over(settings):
    with Database(settings.database_url) as db:
        store(db, META)
        db.upsert_act(OTHER)
        db.conn.commit()
        assert jobs.reparse_candidates(db, "wszystkie")[2] == 1


def test_a_second_run_reads_nothing_because_the_first_stamped_everything(settings, monkeypatch):
    recorder = Recorder()
    monkeypatch.setattr(jobs, "reprocess_act", recorder)
    with Database(settings.database_url) as db:
        two_acts(db)
        first = jobs.reparse(db, None, "wszystkie")
        second = jobs.reparse(db, None, "wszystkie")
    assert first.reread == 2 and second.reread == 0 and second.current == 2
    assert len(recorder.calls) == 2


def test_each_act_is_read_for_its_own_text_through_the_per_version_stages_only(settings, monkeypatch):
    recorder = Recorder()
    monkeypatch.setattr(jobs, "reprocess_act", recorder)
    with Database(settings.database_url) as db:
        first_text, _ = two_acts(db)
        jobs.reparse(db, None, "ulubione")
    (_, stages, text_id), = recorder.calls
    assert stages == ("tekst", "tozsamosc", "kontrola") and text_id == first_text


def test_one_act_failing_is_reported_and_does_not_stop_the_rest(settings, monkeypatch):
    with Database(settings.database_url) as db:
        two_acts(db)
        monkeypatch.setattr(jobs, "reprocess_act",
                            Recorder(fail={db.get_act("DU/1992/86")["id"]}))
        report = jobs.reparse(db, None, "wszystkie")
    assert report.reread == 1 and len(report.failed) == 1
    assert "DU/1992/86" in report.failed[0]


def test_the_page_offers_the_two_scopes_with_how_many_acts_each_would_read(settings):
    with Database(settings.database_url) as db:
        two_acts(db)
    body = TestClient(create_app(settings)).get("/ujednolicone/zarzadzanie").text
    assert "Odczytaj ulubione (1)" in body and "Odczytaj wszystkie (2)" in body


def test_the_buttons_are_disabled_when_nothing_is_out_of_date(settings):
    with Database(settings.database_url) as db:
        two_acts(db, first=PARSER_VERSION, second=PARSER_VERSION)
    body = TestClient(create_app(settings)).get("/ujednolicone/zarzadzanie").text
    assert "Odczytaj wszystkie (0)" in body
    assert "disabled>Odczytaj wszystkie (0)" in body


def test_an_unknown_scope_is_refused(settings):
    response = TestClient(create_app(settings)).post(
        "/ujednolicone/odczytaj-ponownie", data={"zakres": "nic"})
    assert response.status_code == 400


def test_the_reparse_buttons_are_a_card_of_their_own_and_not_part_of_checking_at_the_source(settings):
    with Database(settings.database_url) as db:
        two_acts(db)
    body = TestClient(create_app(settings)).get("/ujednolicone/zarzadzanie").text
    source, reading = (body.index("<strong>Sprawdzanie u źródła"),
                       body.index("<strong>Odczyt PDF-ów od nowa"))
    card_end = body.index("</details>", reading)
    assert source < reading
    assert "odczytaj-ponownie" not in body[source:reading]
    assert body[reading:card_end].count("odczytaj-ponownie") == 2


def test_the_list_no_longer_offers_moving_acts_as_a_json_list(settings):
    """Acts move between machines in packs only; the JSON list is gone."""
    client = TestClient(create_app(settings))
    body = client.get("/ujednolicone").text
    assert "Przenieś listę aktów" not in body and "lista.json" not in body
    assert client.get("/ujednolicone/lista.json").status_code == 404


def order_on_page(body):
    """The two acts, in the order their rows appear on the page."""
    return sorted(("DU/1992/86", "DU/2000/1"),
                  key=lambda eli: body.index(f'href="/ujednolicone/{eli}"'))


def test_the_parser_version_has_a_column_of_its_own_with_the_reread_button_in_it(settings):
    with Database(settings.database_url) as db:
        two_acts(db, first=PARSER_VERSION, second="2.9.0")
    body = TestClient(create_app(settings)).get("/ujednolicone").text
    header = body.index("Wersja odczytu")
    first_row, second_row = body.index("Dz.U. 1992"), body.index("Dz.U. 2000")
    assert header < min(first_row, second_row)
    # Only the act read by an older parser offers to be read again.
    assert body.count('name="przetworz_tekst"') == 1
    assert "2.9.0" in body


def test_sorting_by_parser_orders_versions_as_numbers_and_flips_on_the_second_click(settings):
    with Database(settings.database_url) as db:
        two_acts(db, first="2.12.0", second="2.9.0")
    client = TestClient(create_app(settings))
    ascending = client.get("/ujednolicone?sortuj=parser&kierunek=rosnaco").text
    descending = client.get("/ujednolicone?sortuj=parser&kierunek=malejaco").text
    assert order_on_page(ascending) == ["DU/2000/1", "DU/1992/86"]
    assert order_on_page(descending) == ["DU/1992/86", "DU/2000/1"]
    assert "kierunek=malejaco" in ascending      # the header offers the flip


def test_texts_nobody_read_sort_before_the_oldest_parser(settings):
    with Database(settings.database_url) as db:
        two_acts(db, first="2.9.0", second=None)
    body = TestClient(create_app(settings)).get("/ujednolicone?sortuj=parser").text
    assert order_on_page(body) == ["DU/2000/1", "DU/1992/86"]


def test_the_sort_link_keeps_the_filter(settings):
    with Database(settings.database_url) as db:
        two_acts(db)
    body = TestClient(create_app(settings)).get("/ujednolicone?q=podatku&ulubione=1").text
    assert "/ujednolicone?q=podatku&amp;ulubione=1&amp;sortuj=parser" in body


def test_a_sort_address_with_empty_filter_fields_still_gives_a_page(settings):
    """The address the page's own header link used to produce: `q=&ulubione=`."""
    with Database(settings.database_url) as db:
        two_acts(db)
    response = TestClient(create_app(settings)).get(
        "/ujednolicone?q=&ulubione=&sortuj=parser&kierunek=rosnaco")
    assert response.status_code == 200


def test_the_header_links_leave_empty_filters_out_of_the_address(settings):
    with Database(settings.database_url) as db:
        two_acts(db)
    body = TestClient(create_app(settings)).get("/ujednolicone").text
    assert 'href="/ujednolicone?sortuj=parser"' in body
    assert "q=&amp;" not in body and "ulubione=&amp;" not in body


def test_sorting_by_favorites_puts_them_first_and_flips_on_the_second_click(settings):
    with Database(settings.database_url) as db:
        two_acts(db)                       # DU/1992/86 is the favorite
        db.remove_unified_favorite("DU/1992/86")
        db.add_unified_favorite("DU/2000/1")
        db.conn.commit()
    client = TestClient(create_app(settings))
    ascending = client.get("/ujednolicone?sortuj=ulubione").text
    descending = client.get("/ujednolicone?sortuj=ulubione&kierunek=malejaco").text
    assert order_on_page(ascending)[0] == "DU/2000/1"
    assert order_on_page(descending)[0] == "DU/1992/86"
    assert "sortuj=ulubione&amp;kierunek=malejaco" in ascending


def test_the_columns_of_the_list_are_the_ones_of_the_approved_mockup(settings):
    """Akt, Dokumenty, Stan prawny na, Źródło, Do przejrz. - in that order."""
    with Database(settings.database_url) as db:
        two_acts(db)
    body = TestClient(create_app(settings)).get("/ujednolicone").text
    body = body[body.index('id="lista-aktow"'):]
    heads = [">Akt<", ">Dokumenty<", ">Stan prawny na<", ">Źródło<", ">Do przejrzenia<"]
    assert [body.index(h) for h in heads] == sorted(body.index(h) for h in heads)

def test_the_count_of_outdated_texts_matches_the_acts_a_reread_would_take(settings):
    with Database(settings.database_url) as db:
        two_acts(db)
        for scope in jobs.REPARSE_SCOPES:
            assert db.count_outdated_unified_texts(
                PARSER_VERSION, favorites_only=scope == "ulubione"
            ) == len(jobs.reparse_candidates(db, scope)[0])
        assert db.count_outdated_unified_texts(PARSER_VERSION) == 2
        assert db.count_outdated_unified_texts(PARSER_VERSION, favorites_only=True) == 1
        assert db.count_outdated_unified_texts("stara") == 0


def test_an_act_read_by_the_current_parser_is_not_counted_as_outdated(settings):
    with Database(settings.database_url) as db:
        two_acts(db, first=PARSER_VERSION)
        assert db.count_outdated_unified_texts(PARSER_VERSION) == 1
        assert db.count_outdated_unified_texts(PARSER_VERSION, favorites_only=True) == 0


@pytest.fixture
def started(monkeypatch):
    """The reparse jobs a start-up asked for, in place of really starting a process."""
    calls = []
    monkeypatch.setattr(jobs, "start_reparse_job", lambda settings, run_id, scope="wszystkie": calls.append(run_id))
    return calls


def test_a_server_starting_over_outdated_texts_asks_for_one_reparse_of_them(settings, started):
    settings.unified_reparse_on_start = 1
    with Database(settings.database_url) as db:
        two_acts(db)

    run_id = jobs.reparse_once_on_start(settings)

    assert started == [run_id] and run_id is not None
    with Database(settings.database_url) as db:
        row = db.conn.execute("SELECT stats_json FROM import_runs WHERE id = %s", (run_id,)).fetchone()
        assert row is not None


def test_a_reparse_that_was_started_for_this_parser_is_not_asked_for_again_at_the_next_start(settings, started):
    settings.unified_reparse_on_start = 1
    with Database(settings.database_url) as db:
        two_acts(db)

    first = jobs.reparse_once_on_start(settings)
    with Database(settings.database_url) as db:
        # What `reparse_body` writes first, and the run then ends - failed, stopped or done.
        db.merge_run_stats(first, {jobs.REPARSE_VERSION_KEY: PARSER_VERSION})
        db.finish_run(first, "error", error="przerwano")

    assert jobs.reparse_once_on_start(settings) is None
    assert started == [first]


def test_a_server_with_nothing_outdated_or_the_switch_off_asks_for_no_reparse(settings, started):
    settings.unified_reparse_on_start = 1
    with Database(settings.database_url) as db:
        two_acts(db, first=PARSER_VERSION, second=PARSER_VERSION)
    assert jobs.reparse_once_on_start(settings) is None

    with Database(settings.database_url) as db:
        stamp(db, db.conn.execute("SELECT id FROM act_texts LIMIT 1").fetchone()[0], "stara")
    settings.unified_reparse_on_start = 0
    assert jobs.reparse_once_on_start(settings) is None
    assert started == []


def test_an_app_built_inside_a_running_process_does_not_start_a_reparse(settings, started):
    settings.unified_reparse_on_start = 1
    with Database(settings.database_url) as db:
        two_acts(db)

    jobs.start_with_app(None, settings, interrupt_stale=False)

    assert started == []
