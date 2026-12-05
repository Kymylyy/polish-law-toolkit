"""The page of the AI export: it orders an archive of its own and the job zips what the command writes."""

from __future__ import annotations

import zipfile

import pytest
from fastapi.testclient import TestClient

from helpers.acts import META, store
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.modules.eksport import jobs
from polish_law_toolkit.web.app import create_app

OTHER = dict(META, ELI="DU/2000/1", year=2000, pos=1,
             displayAddress="Dz.U. 2000 nr 1 poz. 1", title="Inna ustawa", references={})


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    return made


@pytest.fixture
def client(settings):
    return TestClient(create_app(settings))


def test_the_page_is_in_the_menu_and_offers_both_archives(client, monkeypatch):
    assert 'href="/eksport-ai"' in client.get("/").text
    page = client.get("/eksport-ai").text
    assert "Przygotuj (tylko JSONL)" in page
    started = []
    monkeypatch.setattr(jobs, "start_ai_export_job", lambda s, run_id, **kw: started.append(kw))
    client.post("/eksport-ai", follow_redirects=False)
    client.post("/eksport-ai", data={"ulubione": "1", "tylko_jsonl": "1"}, follow_redirects=False)
    assert [(kw["favorites_only"], kw["formats"]) for kw in started] == [
        (False, "jsonl,md"), (True, "jsonl")]


def test_the_job_zips_the_favorites_only_in_the_format_asked(settings):
    with Database(settings.database_url) as db:
        store(db)
        store(db, OTHER)
        db.add_unified_favorite("DU/1992/86")
        db.conn.commit()
        run_id = db.start_run("eksport", None, None, kind="update", job=jobs.JOB)
        jobs.ai_body(settings, run_id, favorites_only=True, formats="jsonl")(db, client=None)
    with zipfile.ZipFile(settings.exports_dir / f"{jobs.archive_name(run_id)}.zip") as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
    assert "manifest.json" in names and "DU-1992-86/jednostki.jsonl" in names
    assert not any(n.endswith("tekst.md") or n.startswith("DU-2000-1/") for n in names)
    # The archive is the export: the directory it was made from does not stay beside it.
    assert not (settings.exports_dir / jobs.archive_name(run_id)).exists()


def test_a_finished_archive_downloads_and_is_thrown_away_with_its_row(client, settings):
    with Database(settings.database_url) as db:
        store(db)
        run_id = db.start_run("eksport", None, None, kind="update", job=jobs.JOB)
        jobs.ai_body(settings, run_id)(db, client=None)
    assert client.get(f"/eksport-ai/{run_id}.zip").status_code == 200
    assert client.post(f"/eksport-ai/{run_id}/usun", follow_redirects=False).status_code == 303
    assert client.get(f"/eksport-ai/{run_id}.zip").status_code == 404


def test_the_api_serves_one_act_as_json_jsonl_and_markdown(client, settings):
    with Database(settings.database_url) as db:
        store(db)
    base = "/api/eksport/DU/1992/86"
    document = client.get(base).json()
    assert document["id"] == "DU/1992/86" and document["jednostki"] == base + "/jednostki"
    lines = client.get(base + "/jednostki").text.splitlines()
    assert len(lines) == document["tekst"]["jednostek"]
    assert client.get(base + "/jednostki").headers["content-type"].startswith("application/x-ndjson")
    assert client.get(base + "/tekst").text.startswith("---\nid:")
    assert client.get("/api/eksport/DU/2000/9").status_code == 404
    assert [a["id"] for a in client.get("/api/eksport").json()["akty"]] == ["DU/1992/86"]


def test_the_api_orders_an_archive_once_and_reports_its_run(client, monkeypatch):
    started = []
    monkeypatch.setattr(jobs, "start_ai_export_job", lambda s, run_id, **kw: started.append(kw))
    first = client.post("/api/eksport/archiwa", json={"ulubione": True, "format": "jsonl"})
    assert first.status_code == 202 and started == [
        {"variant": "eksport dla AI: ulubione teksty ujednolicone, sam JSONL",
         "favorites_only": True, "formats": "jsonl"}]
    again = client.post("/api/eksport/archiwa", json={"ulubione": True, "format": "jsonl"})
    assert again.status_code == 200 and again.json()["run_id"] == first.json()["run_id"]
    assert client.get(first.json()["stan"]).json()["stan"] == "running"
    assert client.post("/api/eksport/archiwa", json={"format": "xml"}).status_code == 422
    assert client.post("/api/eksport/archiwa", json={"ulubione": "może"}).status_code == 422


def test_favorites_sent_as_text_false_order_the_archive_of_everything(client, monkeypatch):
    started = []
    monkeypatch.setattr(jobs, "start_ai_export_job", lambda s, run_id, **kw: started.append(kw))
    client.post("/api/eksport/archiwa", json={"ulubione": "false", "format": "jsonl"})
    assert started[0]["favorites_only"] is False
    assert client.get("/api/eksport/archiwa/99999").status_code == 404


def test_the_command_composes_the_archive_and_the_status_lists_it(settings, monkeypatch, capsys):
    from polish_law_toolkit.modules.eksport import cli

    with Database(settings.database_url) as db:
        store(db)
    monkeypatch.setattr(cli, "settings_from_args", lambda _d: settings)
    args = cli.argparse.Namespace(data_dir=None, ulubione=False, format="jsonl,md")
    assert cli.cmd_eksport_zamow(args) == 0
    assert cli.cmd_eksport_stan(args) == 0
    assert "eksport-ai-" in capsys.readouterr().out or list(settings.exports_dir.glob("eksport-ai-*.zip"))


def test_the_list_of_acts_links_the_markdown_file_of_each_act_that_has_a_text(settings, client):
    with Database(settings.database_url) as db:
        store(db, META)
        db.upsert_act(OTHER)
        db.conn.commit()
    page = client.get("/ujednolicone").text
    assert 'href="/api/eksport/DU/1992/86/tekst?download=true"' in page
    assert 'href="/api/eksport/DU/1992/86/tekst"' in page          # the preview, in the act's documents
    assert "/api/eksport/DU/2000/1/" not in page                   # no text: it would lead to a 404
    assert client.get("/api/eksport/DU/1992/86/tekst?download=true").headers[
        "content-disposition"].endswith('.md"')


def test_without_the_export_module_the_list_draws_no_markdown_link(settings, client, monkeypatch):
    from polish_law_toolkit import modules
    with Database(settings.database_url) as db:
        store(db, META)
    real = modules.active
    monkeypatch.setattr(modules, "active", lambda: tuple(m for m in real() if m.name != "eksport"))
    assert "/api/eksport/" not in client.get("/ujednolicone").text
