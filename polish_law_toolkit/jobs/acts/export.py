"""One text's Tekst and Kontrola pages as a zip, built in the background.

`GET /export.zip` used to render them inside the request.  That was a few
seconds when it held four files, and is minutes now that the Kontrola's
summary leads to every view it links to and each of them to the pictures of
the PDF's pages (`web.export.single._export_kontrola_pages`): the reader sat
in front of a spinner with nothing to say how far it had got or whether to
wait.  So the route only claims a run and the work goes where every other long
job goes - a process of its own, a row the interface can watch, and an archive
left on disk to come back for.

Claimed under a target of its own rather than the act's: an export reads one
text and changes nothing, so it must not be refused because the same act is
being imported, nor hold the import back.  It still queues on `import_lock`
like the rest, so the pages it renders are never a half-written text.
"""

from __future__ import annotations

import shutil

from ...config import Settings
from ...db import Database
from ...eli_client import EliClient
from ...ids import parse_act_id
from .. import runner


def export_target(reference: str, na: str | None, wydanie: str | None) -> str:
    """What a click on ⬇ ZIP claims, so a second click finds the first.

    The text is part of it: the same act exported at two dates is two
    archives, and the second must not be answered with the first's progress.
    """
    parts = [runner.target_of(reference)]
    if na:
        parts.append(f"na {na}")
    if wydanie:
        parts.append(f"wydanie {wydanie}")
    return "eksport " + " ".join(parts)


def export_name(reference: str, run_id: int) -> str:
    """What the archive of one run is called, wherever it is referred to."""
    return f"{parse_act_id(reference).eli.replace('/', '-')}-{run_id}"


def export_body(settings: Settings, run_id: int, reference: str, *,
                na: str | None = None, wydanie: str | None = None,
                variant: str | None = None):
    """Render the text into `settings.exports_dir` and zip it.

    The renderer is imported inside, not at the top: it builds the real web
    application, which imports `jobs`, which imports this module.
    """

    def body(db: Database, client: EliClient) -> None:      # noqa: ARG001
        from ...web.export import export_act, zip_export

        settings.ensure_dirs()
        out_dir = settings.exports_dir / export_name(reference, run_id)
        db.update_run_progress(run_id, "składam strony tekstu i kontroli")
        export_act(settings, reference, out_dir, na=na, wydanie=wydanie)
        archive = zip_export(out_dir)
        # The directory was only the archive's contents; keeping both would
        # double what a few hundred cards of pictures already weigh.
        shutil.rmtree(out_dir, ignore_errors=True)
        act_id = parse_act_id(reference)
        db.finish_run(
            run_id, "ok",
            stats={
                **({"variant": variant} if variant else {}),
                "rozmiar archiwum": f"{archive.stat().st_size / 1024 / 1024:.1f} MB",
                "plik": archive.name,
                # Where the run's page offers it: the finished archive is the
                # only thing the reader came back for.
                "pobierz": (f"/act/{act_id.publisher}/{act_id.year}/{act_id.position}"
                            f"/export.zip?plik={run_id}"),
            },
        )

    return body


def start_export_job(settings: Settings, run_id: int, reference: str, *,
                     na: str | None = None, wydanie: str | None = None,
                     variant: str | None = None) -> None:
    runner.start(settings, run_id, "eksport_aktu", reference,
                 {"na": na, "wydanie": wydanie, "variant": variant})


def sweep_after_kill(settings: Settings, row, job: str) -> bool:
    """Remove a killed export's half-written directory and its half archive."""
    if job != "eksport_aktu":
        return False
    try:
        name = export_name(row["requested"], int(row["id"]))
    except Exception:  # noqa: BLE001 - an unreadable reference names no files
        return True
    shutil.rmtree(settings.exports_dir / name, ignore_errors=True)
    (settings.exports_dir / f"{name}.zip").unlink(missing_ok=True)
    return True
