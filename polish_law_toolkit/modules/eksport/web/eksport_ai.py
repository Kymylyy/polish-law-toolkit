"""`/eksport-ai`: the page of the module - order an archive, download it, throw it away."""

from __future__ import annotations

import shutil
from pathlib import Path

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

from polish_law_toolkit.modules.eksport import jobs
from polish_law_toolkit.web.deps import Deps


def router(deps: Deps) -> APIRouter:
    settings = deps.settings
    router = APIRouter()
    templates, get_db = deps.templates, deps.get_db

    def archive_of(run_id: int) -> Path:
        return Path(f"{settings.exports_dir / jobs.archive_name(run_id)}.zip")

    @router.get("/eksport-ai", response_class=HTMLResponse)
    def eksport_view(request: Request):
        with get_db() as db:
            exports = db.runs_for_job(jobs.JOB)
        return templates.TemplateResponse(request, "eksport_ai.html", {"exports": exports})

    @router.post("/eksport-ai")
    def start_export(ulubione: int = Form(0), tylko_jsonl: int = Form(0)):
        """Start composing the archive asked for; a second click on the same one watches the first."""
        with get_db() as db:
            claim = jobs.order_archive(db, settings, bool(ulubione), "jsonl" if tylko_jsonl else "jsonl,md")
        if not claim.started:
            return RedirectResponse(f"/importy/{claim.run_id}?juz_trwa=1", status_code=303)
        return RedirectResponse(f"/importy/{claim.run_id}", status_code=303)

    @router.get("/eksport-ai/{run_id}.zip")
    def download(run_id: int):
        archive = archive_of(run_id)
        if not archive.is_file():
            raise HTTPException(
                404, "Tego archiwum nie ma na dysku — albo jeszcze się składa, "
                     "albo ktoś je usunął. Zamów je jeszcze raz.")
        return FileResponse(archive, media_type="application/zip", filename=archive.name)

    @router.post("/eksport-ai/{run_id}/usun")
    def delete(run_id: int):
        """Throw away one finished archive and its row; only this module's own runs."""
        with get_db() as db:
            run = db.get_run(run_id)
            if run is None or run["job"] != jobs.JOB:
                raise HTTPException(404, "Nie ma takiego eksportu.")
            if run["status"] in ("running", "suspended"):
                raise HTTPException(
                    409, "Ten eksport jeszcze się przygotowuje — zatrzymaj go "
                         "na stronie zadania, zanim go usuniesz.")
            db.delete_finished_run(run_id)
        archive_of(run_id).unlink(missing_ok=True)
        shutil.rmtree(settings.exports_dir / jobs.archive_name(run_id), ignore_errors=True)
        return RedirectResponse("/eksport-ai", status_code=303)

    return router
