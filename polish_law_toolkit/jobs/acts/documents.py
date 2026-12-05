"""One document, fetched and imported as a version of the act.

A text published under another address, the act's own tekst ujednolicony and
its first text differ in where the PDF comes from and in what the resulting
version means, not in what happens to it afterwards.  `start_correction_job` is here
for that reason too: it re-reads an edition already on file, with a person's
corrections laid over the parser, which is the same import down to the source.

Each job is split in two: a `*_body` factory that builds the closure, and the
`start_*_job` that asks for it to be run.  They are apart because the process
that runs a job is no longer the process that asked for it - `jobs.worker`
rebuilds the body from `(name, run_id, reference, options)` in a child, so that
the job can be killed.  Nothing is pickled and no signature changed.
"""

from __future__ import annotations

from ... import modules
from ...config import Settings
from ...db import Database
from ...eli_client import EliClient
from ...graph import import_act
from ...ids import parse_act_id
from ...identity.chain import reidentify
from .. import runner
from ..runner import _act_id, _variant_stats


def correction_body(
    settings: Settings, run_id: int, reference: str, *, text_type: str,
    file_name: str, variant: str | None = None,
):
    """Read one stored edition again, with the operator's corrections on it.

    The body of `cmd_reparse`'s loop for a single version, and deliberately so:
    a correction reaches the stored text by the same route every import takes,
    so the two cannot come to disagree about what a PDF says.  Nothing is
    downloaded - the file comes from the disk cache, and usually from the
    editor's own reading of it, which is what makes this minutes rather than
    tens of them.

    Under `import_lock` like every other job that rewrites units: the text's
    `act_texts` row is deleted and rebuilt, taking its units, source lines,
    checks, differences and identity pairings with it.

    Derived versions rest on the units this rebuilds and are left as they
    stand, reported as needing `derive` to catch up - the same sentence
    `reparse` has always ended on, for the same reason.
    """

    def body(db: Database, client: EliClient) -> None:
        from ...web import documents

        act_id = _act_id(db, reference)
        act = db.get_act_by_id(act_id) if act_id else None
        if act is None:
            db.finish_run(run_id, "error", stats=_variant_stats(variant),
                          error=f"{reference} nie został jeszcze zaimportowany.")
            return
        text = next((t for t in db.get_texts(act_id)
                     if t["text_type"] == text_type and t["file_name"] == file_name), None)
        if text is None:
            db.finish_run(run_id, "error", act_id=act_id, stats=_variant_stats(variant),
                          error=f"Nie ma wydania {text_type}/{file_name} tego aktu.")
            return

        scope_key = f"{text_type}|{file_name}"
        pending = [r["id"] for r in db.corrections_in_force(act_id, "text", scope_key)]
        db.update_run_progress(run_id, f"czytanie {file_name}", act_id=act_id)
        _payload, document = documents.read(settings, parse_act_id(act["eli"]), text)

        version = modules.placement_of(text)
        placed = version is not None
        # From the copy kept on the act: this job is "nothing fetched", and
        # asking the API for the metadata made it fail offline over files
        # that were all on disk.
        from ...reprocess import _stored_metadata

        metadata = _stored_metadata(act) or client.act_metadata(parse_act_id(act["eli"]))
        db.update_run_progress(run_id, "nanoszenie poprawek", act_id=act_id)
        result = import_act(
            modules.source_act(text, parse_act_id(act["eli"])).eli, client, db,
            text_type=text["text_type"],
            attach_to=metadata if placed else None,
            version=version,
            document=document,
            primary=bool(text["is_primary"]),
        )
        if result.get("error"):
            db.finish_run(run_id, "error", act_id=act_id, error=result["error"],
                          stats=_variant_stats(variant))
            return

        # Only now, and only for the ones this parse could actually place: a
        # correction that lapsed on the way through is not in the text, and
        # saying it was applied would be the one lie this record must not tell.
        # `correct` has just rewritten `lapsed` on every row it replayed.
        applied = [i for i in pending
                   if (row := db.correction(i)) is not None and not row["lapsed"]]
        db.mark_corrections_applied(applied)
        reidentify(db, act_id)
        db.mark_in_force(act_id)
        db.conn.commit()

        derived = [t for t in db.get_texts(act_id) if t["source_format"] == "derived"]
        db.finish_run(
            run_id, "ok", act_id=act_id,
            stats={
                **_variant_stats(variant),
                "wydanie": text["valid_from"] or text["text_type_label"] or file_name,
                "jednostek": result.get("unit_count", 0),
                "poprawek naniesionych": len(applied),
                "poprawek wygasłych": len(pending) - len(applied),
                "wersji pochodnych do odświeżenia": len(derived),
            },
        )

    return body


def start_correction_job(
    settings: Settings, run_id: int, reference: str, *, text_type: str,
    file_name: str, variant: str | None = None,
) -> None:
    runner.start(settings, run_id, "poprawki", reference,
                 {"text_type": text_type, "file_name": file_name, "variant": variant})
