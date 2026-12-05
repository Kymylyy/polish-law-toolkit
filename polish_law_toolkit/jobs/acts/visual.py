"""The visual check (BETA) of one act, run from the panel.

The same work `polish_law_toolkit wizualna` does, through `visual.act.generate_for_act`
so the button and the command cannot come to read a PDF differently.  Nothing
is downloaded: a PDF that is not in the disk cache is reported on the run as
missing, and the versions that are there are still done.

Not a `provenance` stage - `docs/proces-importu.md` §15 says why - so it writes
no `etapy zlecone` and `jobs.aftermath` has nothing to mark torn when it is
killed: every text is one atomic `replace_page_visual`, so a stopped run leaves
each version either as it was or fully redone.
"""

from __future__ import annotations

import time
from typing import Callable, Sequence

from ...config import Settings
from ...db import Database
from ...eli_client import EliClient
from ...ids import ActIdError, parse_act_id
from ...visual.act import generate_for_act, page_range
from .. import runner

#: What a run that reads the whole library's waiting pages is claimed under: it
#: belongs to no act, so no act's own address can stand for it.
BACKLOG_TARGET = "wizualna:zalegle"


def visual_body(
    settings: Settings, run_id: int, reference: str, *, ocr: bool = True,
    pages: str = "", text_id: int | None = None, variant: str | None = None,
    pending: bool = False,
):
    """Look at the stored PDFs of one act and record what was seen.

    `pending` reads only the pages an import left `w_kolejce`.  With no
    `reference` it does so for every act in the library that has any - the run
    `visual_follow_up` queues after a job that touched many acts at once.
    """

    def body(db: Database, client: EliClient) -> None:
        stats = {"variant": variant} if variant else {}
        if pending and not reference.strip():
            _backlog(db, client, run_id, stats)
            return
        try:
            act_ref = parse_act_id(reference)
            wanted = page_range(pages)
        except (ActIdError, ValueError) as exc:
            db.finish_run(run_id, "error", stats=stats, error=str(exc) or
                          "Zakres stron: podaj numer, zakres (2-5) albo listę (2-5,9).")
            return
        act = db.get_act(act_ref.eli)
        if act is None:
            db.finish_run(run_id, "error", stats=stats,
                          error=f"{reference} nie został jeszcze zaimportowany.")
            return
        db.update_run_progress(run_id, "kontrola wizualna", act_id=act["id"])
        last = [0.0]

        def on_progress(pages_done: int, pages_total: int, name: str,
                        index: int, files: int) -> None:
            # Layer 1 alone takes a few hundredths of a second a page, and each
            # write here is a commit: say it at most twice a second, and always
            # at the end of a file.
            now = time.monotonic()
            if now - last[0] < 0.5 and pages_done < pages_total:
                return
            last[0] = now
            db.merge_run_stats(run_id, {"postęp": {
                "zrobione": pages_done, "razem": pages_total, "jednostka": "stron"}})
            db.update_run_progress(
                run_id, f"{name} (wersja {index} z {files})", act_id=act["id"])

        done = generate_for_act(
            db, client, act, act_ref, pages=wanted, ocr=ocr, only_text_id=text_id,
            on_text=lambda name: db.update_run_progress(
                run_id, f"kontrola wizualna: {name}", act_id=act["id"]),
            on_progress=on_progress, pending_only=pending)
        db.conn.commit()
        failed = [d for d in done if d.failure]
        figures = {"wersji sprawdzonych": len(done) - len(failed)}
        if failed:
            figures["wersji z błędem"] = len(failed)
        if text_id is not None:
            figures["pozycja"] = str(text_id)
        if not done:
            figures["note"] = ("Żadna strona tego aktu nie czeka na OCR." if pending
                               else "Nie ma wersji z plikiem PDF do obejrzenia.")
        error = "; ".join(f"{d.file_name}: {d.failure}" for d in failed)[:500]
        db.finish_run(run_id, "error" if failed and len(failed) == len(done) else "ok",
                      act_id=act["id"], error=error or None,
                      stats={**stats, **figures})

    return body


def _backlog(db: Database, client: EliClient, run_id: int, stats: dict) -> None:
    """Read every page in the library that is waiting for it, act by act."""
    acts = db.acts_with_pending_ocr()
    total = sum(len(db.pending_ocr_pages(t["id"]))
                for act_id in acts for t in db.get_texts(act_id))
    finished = [0]
    read = failed = 0
    last = [0.0]
    for act_id in acts:
        act = db.get_act_by_id(act_id)
        if act is None:
            continue
        try:
            act_ref = parse_act_id(act["eli"])
        except ActIdError:
            continue
        db.update_run_progress(run_id, act["display_address"] or act["eli"],
                               act_id=act["id"])
        before = finished[0]

        def on_progress(done: int, _total: int, name: str, index: int,
                        files: int, _before=before) -> None:
            finished[0] = _before + done
            now = time.monotonic()
            if now - last[0] < 0.5 and finished[0] < total:
                return
            last[0] = now
            db.merge_run_stats(run_id, {"postęp": {
                "zrobione": finished[0], "razem": total, "jednostka": "stron"}})

        for done in generate_for_act(db, client, act, act_ref, pending_only=True,
                                     on_progress=on_progress):
            failed += bool(done.failure)
            read += not done.failure
        db.conn.commit()
    figures = {"wersji sprawdzonych": read}
    if failed:
        figures["wersji z błędem"] = failed
    if not acts:
        figures["note"] = "Żadna strona nie czeka na OCR."
    db.finish_run(run_id, "error" if failed and not read else "ok",
                  stats={**stats, **figures})


def start_visual_job(
    settings: Settings, run_id: int, reference: str, *, ocr: bool = True,
    pages: str = "", text_id: int | None = None, variant: str | None = None,
    pending: bool = False,
) -> None:
    runner.start(settings, run_id, "wizualna", reference,
                 {"ocr": ocr, "pages": pages, "text_id": text_id,
                  "variant": variant, "pending": pending})


def visual_follow_up(settings: Settings,
                     reference: str | Sequence[str]) -> Callable[[], None]:
    """A callable that queues the reading of what a job left waiting.

    Handed to `runner.start(after=...)` for every job but the check itself, the
    way `runner.follow_ups` is for what the modules queue, and for the same two reasons.
    The import holds `import_lock` for as long as it runs; OCR is a second and
    a half a page, so a long act read inside it would stop every other fetch
    in the application for ten minutes.  And it has to run *after*: a job that
    rewrites a version replaces its pages, and a reading racing it would be
    thrown away or would read a file the import was still deciding about.

    What it queues is decided when it runs, not when it is built: whether any
    page is waiting is a question about the database after the job.  A job
    about one act gets a run under that act's address - so a second import of
    the act queues behind it rather than beside it - and a job about the whole
    library (a reload, a reprocess of everything) gets one backlog run.  The
    check itself is never given a follow-up, which is what ends the chain.
    Nothing waiting, or a run for the target already under way, is no run.
    """
    def queue() -> None:
        with Database(settings.database_url) as db:
            act = None
            if isinstance(reference, str):
                try:
                    act = db.get_act(parse_act_id(reference).eli)
                except ActIdError:
                    act = None
            if act is not None:
                if not any(db.pending_ocr_pages(t["id"])
                           for t in db.get_texts(act["id"])):
                    return
                claim = db.claim_run(
                    reference, act["eli"], None, kind="update",
                    act_id=act["id"], job="wizualna",
                    target=runner.target_of(reference))
            else:
                if not db.acts_with_pending_ocr():
                    return
                claim = db.claim_run(
                    "strony czekające na OCR", None, None, kind="update",
                    job="wizualna", target=BACKLOG_TARGET)
        if not claim.started:
            return
        start_visual_job(settings, claim.run_id,
                         reference if act is not None else "",
                         pending=True, variant="OCR stron z kolejki")

    return queue
