"""Fetching an act: all of it, or the one rendition that is its text.

What a module adds to an act - further texts, their history - has commands
of its own (`Module.cli`).
"""

from __future__ import annotations

import argparse
from ... import modules
from ...config import settings_from_args
from ...db import Database
from ...eli_client import EliClient
from ...graph import import_act
from ...ids import ActIdError, parse_act_id
from ..output import _print, _print_report, _wrap


def _queued_ocr(db: Database, client: EliClient, reference: str,
                skip: bool) -> None:
    """Read the pages the import left for later, or say how to.

    The import measures ink only - OCR of a long file would hold its lock for
    minutes - and leaves each page `w_kolejce`.  A person at a terminal is
    not running a queue, so this command finishes the work itself; `--bez-ocr`
    leaves it, and the line printed says how to ask for it later.
    """
    from ...visual.act import generate_for_act

    try:
        act_ref = parse_act_id(reference)
    except ActIdError:
        return
    act = db.get_act(act_ref.eli)
    if act is None:
        return
    waiting = sum(len(db.pending_ocr_pages(t["id"])) for t in db.get_texts(act["id"]))
    if not waiting:
        return
    if skip:
        _print(_wrap(f"OCR {waiting} stron czeka - dokończ go poleceniem: "
                     f"polish_law_toolkit wizualna \"{reference}\" --zalegle", "  "))
        return
    last = [0]

    def on_progress(done: int, total: int, name: str, index: int, files: int) -> None:
        if done == total or done - last[0] >= 25:
            last[0] = done
            _print(f"  OCR: {done} z {total} stron ({name})")

    generate_for_act(db, client, act, act_ref, pending_only=True,
                     on_progress=on_progress)


def cmd_import(args: argparse.Namespace) -> int:
    """Import an act - by default, everything the API says belongs to it.

    The default used to be one rendition, which is what this command did
    when fetching one text was all this program was for.  `--tylko-tekst`
    keeps that behaviour for anyone who wants one file, and naming a
    `--text-type` or `--max-pages` implies it: both are about reading one
    particular rendition.
    """
    if not args.tylko_tekst and not args.text_type and not args.max_pages:
        return _import_everything(args)
    settings = settings_from_args(args.data_dir)
    client = EliClient(settings)
    exit_code = 0
    with Database(settings.database_url) as db:
        for reference in args.act:
            _print(f"\n=== {reference}")

            def on_stage(state, _ref=reference):
                if args.verbose:
                    done = [k for k in ("act", "metadata", "rendition", "payload",
                                        "document", "parsed", "text_db_id") if state.get(k)]
                    _print(f"    · {', '.join(done) or 'start'}")

            try:
                result = import_act(
                    reference, client, db,
                    text_type=args.text_type,
                    max_pages=args.max_pages,
                    on_stage=on_stage if args.verbose else None,
                    refresh=args.refresh,
                )
            except Exception as exc:                  # noqa: BLE001 - one act, not the list
                db.conn.rollback()
                _print(f"  FAILED: {type(exc).__name__}:")
                _print(_wrap(str(exc), "    "))
                exit_code = 1
                continue
            if result.get("error"):
                _print(f"  FAILED at stage '{result.get('failed_stage')}':")
                _print(_wrap(str(result["error"]), "    "))
                exit_code = 1
                continue

            meta = result["metadata"]
            rendition = result["rendition"]
            if not args.max_pages:
                # A fetch is a sighting of what the source serves; a module
                # that keeps such a record hears of it (`unified.registry`).
                stored = db.get_act(result["act"].eli)
                modules.emit(modules.TEXT_FETCHED, db=db, client=client,
                             act_id=int(stored["id"]) if stored else None,
                             text_type=rendition.text_type)
            stats = result.get("stats", {})
            _print(f"  {meta.get('displayAddress')} — {meta.get('title')}")
            _print(f"  source     : {rendition.label} ({rendition.text_type}) {rendition.file_name}")
            _print(f"  pages      : {stats.get('pages')}   body lines: {stats.get('body_lines')}")
            _print(f"  units      : {result['unit_count']}")
            counts = stats.get("unit_counts", {})
            if counts:
                _print("  breakdown  : " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
            if result.get("report"):
                _print_report(result["report"])
            for warning in result.get("warnings", []):
                _print(_wrap(f"! {warning}", "  "))
            _queued_ocr(db, client, reference, args.bez_ocr)
    return exit_code


def _import_everything(args: argparse.Namespace) -> int:
    """Every stage, in order, reporting each as it finishes.

    The same orchestration the web interface runs (`full_import`), so the two
    cannot drift apart the way `cmd_history` and `start_history_job` did.
    """
    from ...full_import import import_everything

    settings = settings_from_args(args.data_dir)
    client = EliClient(settings)
    exit_code = 0
    with Database(settings.database_url) as db:
        for reference in args.act:
            _print(f"\n=== {reference}")

            def on_stage(_name: str, label: str) -> None:
                _print(f"  -> {label}...")

            def on_result(stage) -> None:
                # `uwagi` is a success carrying findings, so it is neither the
                # bare `ok` of a clean stage nor the `!!` of one that produced
                # nothing - the artefact is on file, and the note below says
                # what to look at.
                mark = {"ok": "ok", "uwagi": "?!", "error": "!!",
                        "pominięty": "--"}.get(stage.status, "  ")
                figures = ", ".join(f"{k}={v}" for k, v in stage.figures.items()
                                    if isinstance(v, (int, float, str)))
                _print(f"  {mark} {stage.label:26s} {figures}")
                if stage.note:
                    _print(_wrap(stage.note, "     "))

            # Claimed like the web form's import: the same act worked on by a
            # server and by this command at once was two writers on one act, and
            # nothing of what the command did showed in the run log.
            from ...jobs import target_of

            claim = db.claim_run(reference, None, None, kind="full",
                                 target=target_of(reference), job="import")
            if not claim.started:
                _print(f"  Ten akt jest już obsługiwany (zadanie {claim.run_id}) — pomijam.")
                exit_code = 1
                continue
            db.mark_run_working_in_this_process(claim.run_id)
            db.conn.commit()
            try:
                result = import_everything(
                    reference, client, db, on_stage=on_stage, on_result=on_result,
                    refresh=args.refresh)
            except Exception as exc:                  # noqa: BLE001 - one act, not the list
                # A failed statement leaves the connection unusable until it is
                # rolled back; the run is closed so the act is not held, and the
                # rest of the list goes on.
                db.conn.rollback()
                db.finish_run(claim.run_id, "error", error=f"{type(exc).__name__}: {exc}")
                _print(_wrap(f"{type(exc).__name__}: {exc}", "  "))
                exit_code = 1
                continue
            db.finish_run(
                claim.run_id, "ok" if result.ok else "error",
                act_id=result.act_id, eli=result.eli or None,
                error=result.error or None,
                stats={**result.figures(),
                       **({"etapy nieudane": [s.label for s in result.failed]}
                          if result.failed else {})})
            if result.error:
                _print(_wrap(result.error, "  "))
                exit_code = 1
                continue
            if not result.ok:
                # Nothing failed need not mean anything landed: every text
                # stage can have had nothing to do.  Said outright, because
                # the table above is a column of `--` and `!!` that the reader
                # would otherwise have to add up for themselves.
                _print("  Nie zapisano żadnego tekstu aktu.")
                exit_code = 1
            if result.failed:
                # The stages that worked are on file, and an act with thirteen
                # of its fourteen consolidated texts is worth having - but a
                # script driving this has to learn that something is missing,
                # so the exit code says so.  Named so it can be retried on its
                # own.
                _print("  Etapy nieudane: "
                       + ", ".join(s.label for s in result.failed))
                exit_code = 1
            _queued_ocr(db, client, reference, args.bez_ocr)
    return exit_code
