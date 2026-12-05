"""The archive of the export, composed in the background and zipped.

The same shape as every other long job of the application: a claimed run, a
process of its own, a row the interface can watch.  Under `import_lock` like the
rest, so it never reads a text another job is rewriting underneath it.  The
command line (`cli.py`) writes the same files without the zip.
"""

from __future__ import annotations

import shutil

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.jobs import runner
from polish_law_toolkit.jobs.runner import _variant_stats
from polish_law_toolkit.modules.eksport import writer

JOB = "eksport_ai"

#: One claim target per archive, so a second click finds the first run and a
#: different archive starts a run of its own.
TARGETS = {
    (False, "jsonl,md"): "eksport dla AI wszystkich tekstów ujednoliconych",
    (True, "jsonl,md"): "eksport dla AI ulubionych tekstów ujednoliconych",
    (False, "jsonl"): "eksport dla AI wszystkich tekstów ujednoliconych (sam JSONL)",
    (True, "jsonl"): "eksport dla AI ulubionych tekstów ujednoliconych (sam JSONL)",
}


def target_for(favorites_only: bool, formats: str) -> str:
    return TARGETS[(favorites_only, formats)]


def order_archive(db, settings: Settings, favorites_only: bool, formats: str):
    """Claim the run of the archive asked for and start it; answers `(claim, started_now)`.

    One place for the page, the API and the command, so that a second order for the
    same archive finds the first run in all three instead of composing it twice.
    """
    what = "ulubione teksty ujednolicone" if favorites_only else "wszystkie teksty ujednolicone"
    only_json = formats == "jsonl"
    claim = db.claim_run(what + (" (sam JSONL)" if only_json else ""), None, None,
                         kind="update", job=JOB, target=target_for(favorites_only, formats))
    if claim.started:
        start_ai_export_job(settings, claim.run_id, favorites_only=favorites_only, formats=formats,
                            variant=f"eksport dla AI: {what}" + (", sam JSONL" if only_json else ""))
    return claim


def archive_name(run_id: int) -> str:
    return f"eksport-ai-{run_id}"


def ai_body(settings: Settings, run_id: int, reference: str = "", *,
            variant: str | None = None, favorites_only: bool = False, formats: str = "jsonl,md"):
    """Every act written into one directory and zipped; `reference` is unused (see `jobs.worker`)."""

    def body(db: Database, client) -> None:                     # noqa: ARG001
        # Here, not at the top: `web.export` imports `create_app`, which imports the routers.
        from polish_law_toolkit.web.export import zip_export

        rows = writer.exportable_acts(db, favorites_only=favorites_only)
        if not rows:
            db.finish_run(run_id, "ok", stats={**_variant_stats(variant), "uwaga": (
                "żaden ulubiony akt nie ma żadnego tekstu" if favorites_only
                else "nie ma żadnego tekstu")})
            return
        settings.ensure_dirs()
        out_dir = settings.exports_dir / archive_name(run_id)
        manifest = writer.export_all(
            db, rows, out_dir, tuple(formats.split(",")),
            progress=lambda i, n, name: db.update_run_progress(run_id, f"{i} z {n}: {name}"))
        archive = zip_export(out_dir)
        # The archive is what is served and what "usuń" throws away; the
        # directory it was made from would only hold every file a second time
        # (and `data/` may be in a synchronised folder, which copies both).
        shutil.rmtree(out_dir, ignore_errors=True)
        failed = manifest.get("nieudane", [])
        ok = len(manifest["akty"])
        db.finish_run(
            run_id, "ok" if ok else "error",
            error=None if ok else "; ".join(failed)[:1000],
            stats={**_variant_stats(variant), "aktów": len(rows), "aktów gotowych": ok,
                   **({"aktów z błędem": len(failed), "nieudane": failed} if failed else {}),
                   "rozmiar archiwum": f"{archive.stat().st_size / 1024 / 1024:.1f} MB",
                   "plik": archive.name,
                   "pobierz": f"/eksport-ai/{run_id}.zip"})

    return body


def start_ai_export_job(settings: Settings, run_id: int, *, variant: str | None = None,
                        favorites_only: bool = False, formats: str = "jsonl,md") -> None:
    runner.start(settings, run_id, JOB, "",
                 {"variant": variant, "favorites_only": favorites_only, "formats": formats})


JOBS = {JOB: ai_body}


def sweep_after_kill(settings: Settings, row, job: str) -> bool:
    """Remove a killed export's half-written directory (`jobs.aftermath`)."""
    if job != JOB:
        return False
    shutil.rmtree(settings.exports_dir / archive_name(int(row["id"])), ignore_errors=True)
    return True
