"""⬇ ZIP of one act is a job in the queue, not a request that renders for minutes.

`GET /export.zip` used to build the Tekst and Kontrola pages - and, since the
Kontrola's views became files of their own, every view it links to - before
answering.  What is worth pinning is the arrangement: the click only claims a
run and goes to its page, a second click finds the first, the body leaves an
archive that the run's own address serves, and the run's page offers it.
"""

from __future__ import annotations

import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from helpers.acts import store
from polish_law_toolkit import jobs
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.jobs.acts.export import export_body, export_name
from polish_law_toolkit.web import export as export_mod
from polish_law_toolkit.web.app import create_app


@pytest.fixture(autouse=True)
def no_network_download(monkeypatch):
    """`export_act` fetches the source PDF too; keep that off the network."""
    monkeypatch.setattr(export_mod.EliClient, "download",
                        lambda self, act, rend: (b"%PDF", None))


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    with Database(made.database_url) as db:
        store(db)
    return made


@pytest.fixture
def client(settings):
    return TestClient(create_app(settings))






def test_an_export_does_not_wait_behind_an_import_of_the_same_act(
        settings, client, monkeypatch):
    monkeypatch.setattr(jobs, "start_export_job", lambda *a, **kw: None)
    with Database(settings.database_url) as db:
        importing = db.claim_run("DU/1992/86", "DU/1992/86", None, kind="full",
                                 job="import", target=jobs.target_of("DU/1992/86"))

    response = client.get("/act/DU/1992/86/export.zip", follow_redirects=False)

    assert response.headers["location"] != f"/importy/{importing.run_id}"




def test_the_body_leaves_an_archive_the_run_address_serves(settings, client):
    with Database(settings.database_url) as db:
        run_id = db.start_run("DU/1992/86", None, None, kind="update",
                              job="eksport_aktu")
        export_body(settings, run_id, "DU/1992/86")(db, client=None)
        run = db.get_run(run_id)

    assert run["status"] == "ok", run["error"]
    archive = settings.exports_dir / f"{export_name('DU/1992/86', run_id)}.zip"
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
    assert "index.html" in names and "kontrola.html" in names
    # only the archive is kept, not the directory it was built from
    assert not (settings.exports_dir / export_name("DU/1992/86", run_id)).exists()

    served = client.get(f"/act/DU/1992/86/export.zip?plik={run_id}")
    assert served.status_code == 200
    assert served.headers["content-type"] == "application/zip"


def test_the_page_of_a_finished_export_offers_the_archive(settings, client):
    with Database(settings.database_url) as db:
        run_id = db.start_run("DU/1992/86", None, None, kind="update",
                              job="eksport_aktu")
        export_body(settings, run_id, "DU/1992/86")(db, client=None)
        link = json.loads(db.get_run(run_id)["stats_json"])["pobierz"]

    page = client.get(f"/importy/{run_id}")

    assert f'href="{link}"' in page.text


def test_an_archive_nobody_built_is_a_404_not_an_error(client):
    assert client.get("/act/DU/1992/86/export.zip?plik=999").status_code == 404
