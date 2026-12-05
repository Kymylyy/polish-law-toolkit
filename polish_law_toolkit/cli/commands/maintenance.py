"""Re-reading and re-checking what is already stored.

`reparse` is the narrow, long-standing form - one stage, the PDF reader, for
named acts - and `reprocess` the general one, for whichever stages an older
version of a script produced.  Both go through
`reprocess.reprocess_act`, so the two cannot come to read a file
differently; `verify` stays apart, because it asks questions rather than
rewriting answers.
"""

from __future__ import annotations

import argparse
import json

from ...config import settings_from_args
from ...db import Database
from ...eli_client import EliClient, TextRendition, sha256
from ...graph import read_source_lines
from ...ids import ActIdError, parse_act_id
from ...pdf import extract_document
from ...visual.act import generate_for_act, page_range
from ...visual.run import record as record_visual
from ...verify import verify_against_history, verify_corrections, verify_text
from ... import modules
from ...kinds import has_file
from ... import provenance
from ...provenance import UNKNOWN_VERSION, stage_order
from ...reprocess import reprocess_act
from ..output import _print, _print_report, _source_act, _wrap


def cmd_reparse(args: argparse.Namespace) -> int:
    """Re-read every stored text's PDF with today's parser, using the disk cache.

    For when the parser has changed since an act was imported - a text's
    `act_texts.parser_version` says whether it has (see `verify`'s "Aktualność
    parsera" check).  The narrow, long-standing form of `reprocess`: one stage,
    named acts, nothing else touched.  It goes through the same code, so the
    two cannot read a PDF differently.

    What a module built out of the units this rebuilds is left as it stands,
    and the module says so (`Module.cli_notes`).
    """
    settings = settings_from_args(args.data_dir)
    client = EliClient(settings)
    exit_code = 0
    with Database(settings.database_url) as db:
        for reference in args.act:
            try:
                act_ref = parse_act_id(reference)
            except ActIdError as exc:
                _print(str(exc))
                exit_code = 1
                continue
            act = db.get_act(act_ref.eli)
            if act is None:
                _print(f"{act_ref.eli} is not in the database - import it first.")
                exit_code = 1
                continue

            _print(f"\n=== {act['display_address']} — {act['title'][:66]}")
            # `tozsamosc` alongside `tekst` because a re-read leaves every
            # pairing hanging off provisions that have just been replaced -
            # the belt-and-braces `reidentify` this command always ran.
            result = reprocess_act(db, client, act["id"],
                                   stages=("tekst", "tozsamosc"),
                                   refresh=args.refresh)
            if result.error:
                _print(_wrap(result.error, "  "))
                exit_code = 1
                continue
            for stage in result.stages:
                _print(f"  {stage.name:12s} {stage.note or stage.status}")
                for key, value in (stage.figures or {}).items():
                    if not isinstance(value, list):
                        _print(f"     {key}: {value}")
            if result.failed:
                exit_code = 1

            stored = db.get_act(act_ref.eli)
            if stored is not None:
                db.mark_in_force(stored["id"])
                db.conn.commit()

            for note in modules.cli_notes(db, act, "reparse"):
                _print(_wrap(note, "  "))
    return exit_code


def cmd_verify(args: argparse.Namespace) -> int:
    """Re-check stored acts against their PDFs, without re-importing them."""
    settings = settings_from_args(args.data_dir)
    client = EliClient(settings)
    exit_code = 0
    with Database(settings.database_url) as db:
        if args.act:
            targets = []
            for reference in args.act:
                try:
                    targets.append(parse_act_id(reference))
                except ActIdError as exc:
                    _print(str(exc))
                    exit_code = 1
        else:
            targets = [parse_act_id(row["eli"]) for row in db.list_acts()]
            if not targets:
                _print("No acts imported yet.")
                return 0

        for act_id in targets:
            act = db.get_act(act_id.eli)
            if act is None:
                _print(f"{act_id.eli} is not in the database.")
                exit_code = 1
                continue

            # Every version, not just the one the act opens at: each was read
            # from its own PDF and has its own differences, so an act with
            # thirteen sound versions and one broken one is a broken act.
            texts = [t for t in db.get_texts(act["id"])
                     if t["file_name"] and has_file(t)]
            fileless = [t for t in db.get_texts(act["id"]) if not has_file(t)]
            texts.sort(key=lambda t: (t["valid_from"] or "", t["id"]))
            if not texts:
                _print(f"{act_id.eli} has no imported text.")
                exit_code = 1
                continue

            _print(f"\n=== {act['display_address']} — {act['title'][:70]}")

            for note in modules.cli_notes(db, act, "verify"):
                _print(_wrap(note, "  "))

            # A version that was built rather than read has no PDF to be read
            # against.  The structural checks still mean something; the rest
            # are recorded as inapplicable rather than attempted and failed.
            built = 0
            for text in fileless:
                report = modules.fileless_report(
                    db, text, db.approved_fingerprints(act["id"]))
                if report is None:
                    continue
                built += 1
                report.checks.extend(verify_against_history(db, act["id"], text["id"], report.checks))
                report.checks.extend(verify_corrections(db, act["id"], text))
                with db.conn:
                    db.replace_checks(act["id"], text["id"], report)
                if not report.passed:
                    _print(f"\n  --- wersja bez pliku od {text['valid_from']}")
                    _print_report(report)
                    exit_code = 1
            if built:
                _print(f"  wersji bez pliku sprawdzonych strukturalnie: {built}")

            for text in texts:
                if len(texts) > 1:
                    _print(f"\n  --- wersja od {text['valid_from'] or '—'}"
                           f"  ({text['file_name']})")
                rendition = TextRendition(
                    text["text_type"], text["file_name"], text["source_url"])
                try:
                    # A file is cached under the address it was downloaded
                    # from, which is not always the act's own
                    # (`modules.source_act`).
                    payload, _path = client.download(
                        _source_act(text, act_id), rendition, refresh=args.refresh)
                    if args.refresh:
                        # Recorded whether or not it differs, so that the pages
                        # can tell a file looked at again from one nobody has
                        # opened since the import - see `record_remote_digest`.
                        # Until now this comparison lived for the length of a
                        # terminal window.
                        digest = sha256(payload)
                        with db.conn:
                            db.record_remote_digest(text["id"], digest)
                    if args.refresh and digest != text["sha256"]:
                        # The one case this refresh exists to catch: what is
                        # stored no longer matches what the Kancelaria serves.
                        _print(_wrap(
                            "Kancelaria opublikowała ten tekst ponownie - plik "
                            "różni się od tego, z którego zaimportowano; "
                            "uruchom `polish_law_toolkit import` lub `history` żeby "
                            "wczytać nową wersję.", "  "))
                    # Narrowed to the act's own position in an O/I issue, as
                    # the import narrowed it, or the check compares the stored
                    # text with a different document from the one it came from.
                    document = extract_document(payload, position=(
                        act["position"] if text["text_type"] in ("O", "I") else None))
                except Exception as exc:
                    _print(_wrap(f"could not read {text['file_name']}: {exc}", "  "))
                    exit_code = 1
                    continue

                report = verify_text(
                    document,
                    db.get_units(text["id"]),
                    stats=json.loads(text["stats_json"] or "{}"),
                    source_lines=read_source_lines(db, text["id"]),
                    footnote_numbers=[f["number"] for f in db.get_footnotes(text["id"])],
                    footnotes=db.get_footnotes(text["id"]),
                    margin_notes=[m["text"] for m in db.get_margin_notes(text["id"])],
                    page_count=text["page_count"],
                    approved=db.approved_fingerprints(act["id"]),
                    rejected=db.rejected_fingerprints(act["id"]),
                    parser_version=text["parser_version"],
                    basis_note=text["basis_note"],
                    own_eli=act["eli"],
                    as_original=text["kind"] == "original",
                    pdf_bytes=payload,
                    title=act["title"],
                )
                report.checks.extend(verify_against_history(db, act["id"], text["id"], report.checks))
                report.checks.extend(verify_corrections(db, act["id"], text))
                with db.conn:
                    db.replace_checks(act["id"], text["id"], report)
                    db.replace_diffs(act["id"], text["id"], report.differences)
                failure = record_visual(db, text["id"], payload, document)
                if failure:
                    _print(_wrap(failure, "  "))
                elif db.pending_ocr_pages(text["id"]):
                    _print(_wrap("Strony czekają na OCR - dokończ: polish_law_toolkit wizualna "
                                 f"\"{act['eli']}\" --zalegle", "  "))
                _print_report(report)
                if not report.passed:
                    exit_code = 1
    return exit_code


def cmd_reprocess(args: argparse.Namespace) -> int:
    """Redo whichever stages an older script produced.

    `reparse` answers one question - "the PDF reader has changed, read the
    files again" - and for years it was the only such command, because the PDF
    reader was the only stage that recorded which version of itself had run.
    Now all six do, and this is the general form: pick the stages whose
    recorded version is not today's, redo them in the order they depend on each
    other, and say what was done.

    `--dry-run` is the one to reach for first, especially with a stage that can cost a
    person's verdicts in the list: it prints what each act would lose before
    anything is lost.
    """
    settings = settings_from_args(args.data_dir)
    client = EliClient(settings)
    stages = stage_order(args.stage) if args.stage else provenance.DEFAULT_STAGES
    exit_code = 0

    destructive = set(stages) & provenance.DESTRUCTIVE
    if destructive and not args.yes and not args.dry_run:
        # Refused rather than confirmed interactively: this runs unattended
        # from scripts as often as from a terminal, and a prompt nobody is
        # there to answer is not a safeguard.
        for name in sorted(destructive):
            _print(_wrap(f"Etap {name}: {provenance.STAGES[name].confirm}", ""))
        _print(_wrap("Uruchom najpierw z --dry-run, a potem dodaj --yes.", ""))
        return 1

    with Database(settings.database_url) as db:
        if args.wszystkie:
            targets = [row["eli"] for row in db.list_acts()]
            if not targets:
                _print("Nie ma jeszcze zaimportowanego żadnego aktu.")
                return 0
        else:
            targets = list(args.act)
            if not targets:
                _print("Podaj akt albo --wszystkie.")
                return 1

        for reference in targets:
            try:
                act_ref = parse_act_id(reference)
            except ActIdError as exc:
                _print(str(exc))
                exit_code = 1
                continue
            act = db.get_act(act_ref.eli)
            if act is None:
                _print(f"{act_ref.eli} nie jest w bazie - najpierw go zaimportuj.")
                exit_code = 1
                continue

            _print(f"\n=== {act['display_address']} — {act['title'][:66]}")
            for state in db.stage_versions(act["id"]):
                if state.status == "brak":
                    continue
                _print(f"  {state.label:24s} {state.status:12s} "
                       f"{_stamps(state)}")

            result = reprocess_act(
                db, client, act["id"], stages=stages,
                only_stale=args.only_stale, dry_run=args.dry_run,
                refresh=args.refresh)
            if result.error:
                _print(_wrap(result.error, "  "))
                exit_code = 1
                continue
            for stage in result.stages:
                mark = {"ok": "ok", "uwagi": " !", "error": "!!",
                        "pominięty": "  "}.get(stage.status, "  ")
                _print(f"  {mark} {stage.name:14s} {stage.note or stage.status}")
                for key, value in (stage.figures or {}).items():
                    if not isinstance(value, list):
                        _print(f"       {key}: {value}")
            if result.failed:
                exit_code = 1
    return exit_code


def _stamps(state) -> str:
    """The versions found behind one stage, saying "unknown" where it is.

    `None` prints as words rather than as a blank or a dash: the point of
    recording the version is to be able to say we do not know what produced
    something, and a blank cell says the opposite by saying nothing.
    """
    if not state.recorded:
        return "nic jeszcze nie powstało"
    found = ", ".join(sorted(
        UNKNOWN_VERSION if v is None else v for v in state.recorded))
    return f"{found} (bieżąca {state.current})"


def cmd_wizualna(args: argparse.Namespace) -> int:
    """Look at the pages of stored texts and record what the eye would see (BETA).

    Reads each PDF from the disk cache - nothing is downloaded - and runs both
    layers of `polish_law_toolkit.visual`, OCR included whatever the page count: the
    import measures the ink and leaves each page's reading to a job, and this
    is the same work done by hand.  `--zalegle` reads only the pages the import
    left waiting.  Soft, like the check it feeds: the exit code is never
    non-zero for what it found, only for what it could not do.
    """
    from ...visual.check import visual_check
    from ...visual import ocr as tesseract

    settings = settings_from_args(args.data_dir)
    client = EliClient(settings)
    try:
        pages = page_range(args.strony)
    except ValueError:
        _print("--strony: podaj numer, zakres (2-5) albo listę (2-5,9).")
        return 1
    if not tesseract.available():
        _print(_wrap("Tesseract (z modelem pol) nie jest zainstalowany - sprawdzony "
                     "zostanie sam tusz, bez słów i liczb z OCR.", ""))
    exit_code = 0
    with Database(settings.database_url) as db:
        for reference in args.act:
            try:
                act_ref = parse_act_id(reference)
            except ActIdError as exc:
                _print(str(exc))
                exit_code = 1
                continue
            act = db.get_act(act_ref.eli)
            if act is None:
                _print(f"{act_ref.eli} nie jest w bazie - najpierw go zaimportuj.")
                exit_code = 1
                continue
            _print(f"\n=== {act['display_address']} — {act['title'][:66]}")
            if args.zalegle and not any(db.pending_ocr_pages(t["id"])
                                        for t in db.get_texts(act["id"])):
                _print("  Nic do dokończenia: żadna strona nie czeka na OCR.")
                continue
            for done in generate_for_act(db, client, act, act_ref, pages=pages,
                                         ocr=True, pending_only=args.zalegle):
                if done.failure:
                    _print(_wrap(f"{done.file_name}: {done.failure}", "  "))
                    exit_code = 1
                    continue
                text = next(t for t in db.get_texts(act["id"])
                            if t["file_name"] == done.file_name)
                check = visual_check(db, text["id"])
                _print(f"  {done.file_name}: {check.detail}")
                for item in check.items[:20]:
                    _print(f"    - {item}")
    return exit_code
