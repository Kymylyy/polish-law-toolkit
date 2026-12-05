"""The export over HTTP: one act as JSON, JSONL or Markdown, and the archive as an order.

Served under `/api/eksport/...` once the API module mounts it (`service.py`).  An act is read
from the stored text and composed on the request (`writer.build_act`), the very
function that writes the files, so the three can never disagree.  The archive of
many acts is a job like the page's: ordering it answers at once with the run, and
the file is fetched from `/eksport-ai/<run>.zip` when the run is `ok`.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response

from polish_law_toolkit.modules.eksport import jobs, markdown, writer
from polish_law_toolkit.web.deps import Deps


def router(deps: Deps) -> APIRouter:
    router = APIRouter()
    get_db, settings = deps.get_db, deps.settings

    def compose(db, publisher: str, year: int, position: int):
        act = db.get_act(f"{publisher.upper()}/{year}/{position}")
        text = db.unified_text(act["id"]) if act else None
        if text is None:
            raise HTTPException(404, "Ten akt nie ma pobranego tekstu ujednoliconego.")
        document, rows = writer.build_act(db, act, text)
        return document, rows, text

    @router.get("", description="Wszystkie akty z tekstem ujednoliconym, po jednej linii na akt.")
    def api_list(ulubione: bool = False):
        """Akty z tekstem ujednoliconym, po jednym wierszu (`ulubione` — tylko ulubione)."""
        with get_db() as db:
            rows = [r for r in db.list_unified_texts(favorites_only=ulubione) if r["text_id"]]
        return JSONResponse({"schemat": writer.records.SCHEMA_VERSION, "uwaga": writer.DISCLAIMER, "akty": [
            {"id": r["eli"], "adres": r["display_address"], "tytul": r["title"], "sha256": r["sha256"],
             "akt": f"/api/eksport/{r['publisher']}/{r['year']}/{r['position']}"} for r in rows]})

    @router.get("/archiwa", description="Dotychczas zamówione archiwa, od najnowszego, ze stanem każdego przebiegu.")
    def api_archives():
        """Zamówione archiwa, od najnowszego, ze stanem każdego."""
        with get_db() as db:
            runs = db.runs_for_job(jobs.JOB)
        return JSONResponse({"archiwa": [_run(r) for r in runs]})

    @router.post("/archiwa", description="Zamawia archiwum; w treści zapytania opcjonalne pola ulubione i format.")
    def api_order(body: dict = Body(default_factory=dict)):
        """Zamów archiwum: `{"ulubione": false, "format": "jsonl,md"}` (oba pola opcjonalne)."""
        formats = ",".join(f.strip() for f in str(body.get("format", "jsonl,md")).split(",") if f.strip())
        if formats not in ("jsonl,md", "jsonl"):
            raise HTTPException(422, "format: „jsonl,md” albo „jsonl”.")
        favorites = _yes(body.get("ulubione", False))
        if favorites is None:
            raise HTTPException(422, "ulubione: true albo false.")
        with get_db() as db:
            claim = jobs.order_archive(db, settings, favorites, formats)
        return JSONResponse({"run_id": claim.run_id, "rozpoczete": claim.started,
                             "stan": f"/api/eksport/archiwa/{claim.run_id}"},
                            status_code=202 if claim.started else 200)

    @router.get("/archiwa/{run_id}/plik", description="Gotowe archiwum jako plik ZIP.")
    def api_archive_file(run_id: int):
        """Gotowe archiwum jako ZIP."""
        from pathlib import Path

        archive = Path(f"{settings.exports_dir / jobs.archive_name(run_id)}.zip")
        if not archive.is_file():
            raise HTTPException(404, "Tego archiwum nie ma na dysku — albo jeszcze się składa.")
        return FileResponse(archive, media_type="application/zip", filename=archive.name)

    @router.delete("/archiwa/{run_id}", description="Usuwa gotowe archiwum (409, dopóki się przygotowuje).")
    def api_archive_delete(run_id: int):
        """Usuń gotowe archiwum (409, gdy jeszcze się przygotowuje)."""
        import shutil
        from pathlib import Path

        with get_db() as db:
            run = db.get_run(run_id)
            if run is None or run["job"] != jobs.JOB:
                raise HTTPException(404, "Nie ma takiego eksportu.")
            if run["status"] in ("running", "suspended"):
                raise HTTPException(409, "Ten eksport jeszcze się przygotowuje.")
            db.delete_finished_run(run_id)
        Path(f"{settings.exports_dir / jobs.archive_name(run_id)}.zip").unlink(missing_ok=True)
        shutil.rmtree(settings.exports_dir / jobs.archive_name(run_id), ignore_errors=True)
        return JSONResponse({"usuniete": run_id})

    @router.get("/archiwa/{run_id}", description="Stan jednego zamówienia i miejsce pliku, gdy jest gotowy.")
    def api_archive(run_id: int):
        """Stan jednego archiwum i adres pliku, gdy jest gotowe."""
        with get_db() as db:
            run = db.get_run(run_id)
        if run is None or run["job"] != jobs.JOB:
            raise HTTPException(404, "Nie ma takiego eksportu.")
        return JSONResponse(_run(run))

    @router.get("/{publisher}/{year}/{position}", description="Opis aktu w JSON, z odnośnikami do dwóch pozostałych postaci.")
    def api_act(publisher: str, year: int, position: int):
        """Opis aktu (`akt.json`) z odnośnikami do jednostek i tekstu."""
        with get_db() as db:
            document, _rows, _text = compose(db, publisher, year, position)
        base = f"/api/eksport/{publisher}/{year}/{position}"
        return JSONResponse({**document, "jednostki": base + "/jednostki", "tekst_md": base + "/tekst"})

    @router.get("/{publisher}/{year}/{position}/jednostki", description="Przepisy jako JSONL, po jednym w linii.")
    def api_units(publisher: str, year: int, position: int, download: bool = False):
        """Przepisy jako JSONL, jeden w wierszu."""
        with get_db() as db:
            document, rows, _text = compose(db, publisher, year, position)
        headers = {"Content-Disposition": f'attachment; filename="{writer.slug(document["id"])}.jsonl"'} if download else {}
        return Response(writer.jsonl(rows), media_type="application/x-ndjson; charset=utf-8", headers=headers)

    @router.get("/{publisher}/{year}/{position}/tekst", description="Cały akt jako Markdown.")
    def api_markdown(publisher: str, year: int, position: int, download: bool = False):
        """Cały akt jako Markdown."""
        with get_db() as db:
            document, rows, _text = compose(db, publisher, year, position)
        headers = {"Content-Disposition": f'attachment; filename="{writer.slug(document["id"])}.md"'} if download else {}
        return PlainTextResponse(markdown.render(document, rows), media_type="text/markdown; charset=utf-8",
                                 headers=headers)

    return router


def _yes(value) -> bool | None:
    """A yes or no as JSON may carry it; `None` for anything else.

    `bool("false")` is true, so a program that sent the flag as text would have
    been given the archive of the favorites when it asked for everything.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str) and value.strip().lower() in ("true", "1", "tak"):
        return True
    if isinstance(value, str) and value.strip().lower() in ("false", "0", "nie", ""):
        return False
    return None


def _run(run) -> dict:
    stats = json.loads(run["stats_json"]) if run["stats_json"] else {}
    return {"run_id": run["id"], "stan": run["status"], "rozpoczeto": run["started_at"],
            "zakonczono": run["finished_at"], "postep": stats.get("aktów gotowych"),
            "statystyki": stats,
            "pobranie": f"/api/eksport/archiwa/{run['id']}/plik" if run["status"] == "ok" and stats.get("plik") else None}
