"""The downloaded files, on disk or in the database, and the setting that chooses.

The place decides where a write goes; a read looks there first and then in the other place,
so changing the setting never hides a file that is already there.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from test_pipeline import CIT_META, StubClient

from polish_law_toolkit.config import Settings, read_overrides, settings_from_args
from polish_law_toolkit.db import Database
from polish_law_toolkit.eli_client import EliClient
from polish_law_toolkit.filestore import FileStore
from polish_law_toolkit.ids import parse_act_id
from polish_law_toolkit.web.app import create_app

pytestmark = pytest.mark.core

PDF = b"%PDF-1.4 a file"


def _settings(tmp_path, **kwargs):
    made = Settings(root=tmp_path, **kwargs)
    made.ensure_dirs()
    return made


def _rows(settings):
    with Database(settings.database_url) as db:
        return db.conn.execute("SELECT path, size FROM stored_files ORDER BY path").fetchall()


def test_a_file_written_with_the_setting_on_is_in_the_database_and_not_on_the_disk(tmp_path):
    settings = _settings(tmp_path, files_in_postgres=1)
    path = settings.cache_dir / "DU" / "1992" / "86" / "U_a.pdf"

    assert FileStore(settings).write(path, PDF) == "postgres"

    assert not path.exists()
    assert [(r["path"], r["size"]) for r in _rows(settings)] == [("DU/1992/86/U_a.pdf", len(PDF))]
    assert FileStore(settings).read(path) == PDF


def test_a_file_written_with_the_setting_off_is_on_the_disk_only(tmp_path):
    settings = _settings(tmp_path)
    path = settings.cache_dir / "DU" / "1992" / "86" / "U_a.pdf"

    assert FileStore(settings).write(path, PDF) == "dysk"

    assert path.read_bytes() == PDF and _rows(settings) == []


def test_turning_the_setting_on_does_not_hide_the_files_already_on_the_disk(tmp_path):
    path = _settings(tmp_path).cache_dir / "DU" / "1992" / "86" / "U_a.pdf"
    FileStore(_settings(tmp_path)).write(path, PDF)

    assert FileStore(_settings(tmp_path, files_in_postgres=1)).read(path) == PDF


def test_turning_the_setting_off_does_not_hide_the_files_already_in_the_database(tmp_path):
    on = _settings(tmp_path, files_in_postgres=1)
    path = on.cache_dir / "DU" / "1992" / "86" / "U_a.pdf"
    FileStore(on).write(path, PDF)

    assert FileStore(_settings(tmp_path)).read(path) == PDF


def test_rewriting_a_file_in_the_other_place_leaves_one_copy(tmp_path):
    path = _settings(tmp_path).cache_dir / "DU" / "1992" / "86" / "U_a.pdf"
    FileStore(_settings(tmp_path)).write(path, b"%PDF old")
    FileStore(_settings(tmp_path, files_in_postgres=1)).write(path, PDF)
    assert not path.exists()

    FileStore(_settings(tmp_path)).write(path, b"%PDF newest")

    assert _rows(_settings(tmp_path)) == []
    assert FileStore(_settings(tmp_path, files_in_postgres=1)).read(path) == b"%PDF newest"


def test_the_names_in_a_folder_come_from_both_places(tmp_path):
    settings = _settings(tmp_path)
    folder = settings.cache_dir / "DU" / "1992" / "86"
    FileStore(settings).write(folder / "U_a.pdf", PDF)
    FileStore(_settings(tmp_path, files_in_postgres=1)).write(folder / "O_b.pdf", PDF)
    FileStore(_settings(tmp_path, files_in_postgres=1)).write(folder.parent / "99" / "O_c.pdf", PDF)

    assert [p.name for p in FileStore(settings).names(folder)] == ["O_b.pdf", "U_a.pdf"]


def test_a_path_with_a_percent_or_underscore_does_not_list_its_neighbours(tmp_path):
    settings = _settings(tmp_path, files_in_postgres=1)
    store = FileStore(settings)
    store.write(settings.cache_dir / "DU" / "1_92" / "x.pdf", PDF)
    store.write(settings.cache_dir / "DU" / "1X92" / "y.pdf", PDF)

    assert [p.name for p in store.names(settings.cache_dir / "DU" / "1_92")] == ["x.pdf"]


def test_what_is_not_under_the_cache_is_not_the_stores(tmp_path):
    settings = _settings(tmp_path, files_in_postgres=1)
    other = tmp_path / "archiwum" / "x.pdf"

    FileStore(settings).write(other, PDF)

    assert other.read_bytes() == PDF and _rows(settings) == []
    assert not FileStore(settings).manages(tmp_path / "archiwum")


def test_a_download_with_the_setting_on_is_kept_in_the_database_and_read_back_from_it(tmp_path):
    settings = _settings(tmp_path, files_in_postgres=1)
    client = StubClient(settings, CIT_META)
    act = parse_act_id("DU/1992/86")
    rendition = next(r for r in client.renditions(act, CIT_META) if r.is_pdf)

    payload, _ = client.download(act, rendition)
    calls = len(client.calls)
    held = client.cached(act, rendition)

    assert held is not None and held[0] == payload
    assert _rows(settings) and not list(settings.cache_dir.rglob("*.pdf"))
    client.download(act, rendition)
    assert len(client.calls) == calls          # no second request: the cache is the database


def test_the_page_stores_the_place_and_it_applies_without_a_restart(tmp_path):
    settings = _settings(tmp_path)
    client = TestClient(create_app(settings), follow_redirects=False)

    assert 'name="files_in_postgres"' in client.get("/ustawienia/pliki").text
    answer = client.post("/ustawienia/pliki", data={"files_in_postgres": "1"})

    assert answer.status_code == 303 and "zapisano=" in answer.headers["location"]
    assert settings.files_in_postgres == 1
    assert read_overrides(settings) == {"files_in_postgres": 1}
    assert settings_from_args(tmp_path).files_in_postgres == 1


def test_the_place_cannot_be_changed_from_a_server_open_to_the_network(tmp_path):
    settings = _settings(tmp_path)
    client = TestClient(create_app(settings, host="0.0.0.0"), follow_redirects=False)

    assert client.post("/ustawienia/pliki", data={"files_in_postgres": "1"}).status_code == 403
    assert settings.files_in_postgres == 0


def test_the_page_refuses_a_place_that_is_neither_the_disk_nor_the_database(tmp_path):
    settings = _settings(tmp_path)
    client = TestClient(create_app(settings), follow_redirects=False)

    answer = client.post("/ustawienia/pliki", data={"files_in_postgres": "chmura"})

    assert answer.status_code == 303 and "blad=" in answer.headers["location"]
    assert settings.files_in_postgres == 0


def test_the_environment_is_the_starting_value_for_the_place(tmp_path, monkeypatch):
    monkeypatch.setenv("POLISH_LAW_TOOLKIT_PLIKI_W_POSTGRES", "1")

    assert settings_from_args(tmp_path).files_in_postgres == 1


def test_files_move_to_the_database_and_back_and_the_source_can_be_emptied(tmp_path):
    settings = _settings(tmp_path)
    store = FileStore(settings)
    first = settings.cache_dir / "DU" / "1992" / "86" / "U_a.pdf"
    second = settings.cache_dir / "DU" / "1999" / "5" / "U_b.pdf"
    store.write(first, PDF)
    store.write(second, PDF + b"2")

    moved = store.move_to_postgres()
    assert (moved.files, first.is_file()) == (2, True)
    again = store.move_to_postgres(remove_from_disk=True)
    assert (again.files, again.skipped, first.exists(), second.exists()) == (0, 2, False, False)
    assert store.count() == {"postgres_files": 2, "postgres_bytes": len(PDF) * 2 + 1,
                             "disk_files": 0, "disk_bytes": 0}

    back = store.move_to_disk(remove_from_postgres=True)

    assert (back.files, first.read_bytes(), second.read_bytes()) == (2, PDF, PDF + b"2")
    assert _rows(settings) == []


def test_the_command_reports_and_moves(tmp_path, capsys):
    from polish_law_toolkit.cli.parser import build_parser

    settings = _settings(tmp_path)
    FileStore(settings).write(settings.cache_dir / "DU" / "1992" / "86" / "U_a.pdf", PDF)
    parser = build_parser()

    args = parser.parse_args(["--data-dir", str(tmp_path), "pliki", "przenies", "--do-postgresa"])
    assert args.func(args) == 0
    args = parser.parse_args(["--data-dir", str(tmp_path), "pliki", "status"])
    assert args.func(args) == 0

    assert len(_rows(settings)) == 1
    assert "PostgreSQL: 1 plików" in capsys.readouterr().out


def test_deleting_from_the_database_keeps_a_file_that_has_no_equal_copy_on_the_disk(tmp_path):
    settings = _settings(tmp_path)
    store = FileStore(settings)
    both = settings.cache_dir / "DU" / "1992" / "86" / "U_a.pdf"
    only_held = settings.cache_dir / "DU" / "1999" / "5" / "U_b.pdf"
    store.write(both, PDF, to="postgres")
    store.write(only_held, PDF + b"2", to="postgres")
    both.parent.mkdir(parents=True, exist_ok=True)
    both.write_bytes(PDF)

    deleted = store.delete_from_postgres()

    assert (deleted.files, deleted.skipped) == (1, 1)
    assert [row[0] for row in _rows(settings)] == ["DU/1999/5/U_b.pdf"]
    assert store.read(both) == PDF


def test_deleting_everything_from_the_database_needs_the_confirmation_box(tmp_path):
    settings = _settings(tmp_path)
    FileStore(settings).write(settings.cache_dir / "DU" / "1992" / "86" / "U_a.pdf", PDF, to="postgres")
    client = TestClient(create_app(settings), follow_redirects=False)

    assert 'action="/ustawienia/pliki/usun-z-postgresa"' in client.get("/ustawienia/pliki").text
    refused = client.post("/ustawienia/pliki/usun-z-postgresa", data={"scope": "all"})
    assert refused.status_code == 303 and "blad=" in refused.headers["location"]
    assert len(_rows(settings)) == 1

    done = client.post("/ustawienia/pliki/usun-z-postgresa", data={"scope": "all", "confirm": "1"})
    assert done.status_code == 303 and "zapisano=" in done.headers["location"]
    assert _rows(settings) == []


def test_files_cannot_be_deleted_from_the_database_by_a_server_open_to_the_network(tmp_path):
    settings = _settings(tmp_path)
    FileStore(settings).write(settings.cache_dir / "DU" / "1992" / "86" / "U_a.pdf", PDF, to="postgres")
    client = TestClient(create_app(settings, host="0.0.0.0"), follow_redirects=False)

    answer = client.post("/ustawienia/pliki/usun-z-postgresa", data={"scope": "all", "confirm": "1"})

    assert answer.status_code == 403
    assert len(_rows(settings)) == 1
