"""One look at the source: is the act's tekst ujednolicony still the PDF we hold?

The step the rest of the pipeline never had.  `sync` reconciles metadata and
`verify --refresh` compares digests only when somebody asks; nothing asked the
source, on a schedule, what it is serving.  This does, for one act, and
leaves reading the PDF to `unified.read` so that a slow parse can be put off
without losing the file that was seen.
"""

from __future__ import annotations

from dataclasses import dataclass

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.eli_client import EliClient, sha256
from polish_law_toolkit.ids import parse_act_id
from polish_law_toolkit.rows import now as _now
from polish_law_toolkit.kinds import UNIFIED_TEXT_TYPE
from polish_law_toolkit.modules.unified import registry

#: No `U` among the renditions the source lists for the act.
NO_UNIFIED = "brak-u"
FAILED = "blad"


@dataclass(frozen=True, slots=True)
class CheckOutcome:
    eli: str
    outcome: str
    publication_id: int | None = None
    ordinal: int | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.outcome != FAILED


def check_act(db: Database, client: EliClient, act, settings: Settings,
              run_id: int | None = None) -> CheckOutcome:
    """Ask the source what it serves for this act, and record the answer.

    One act's trouble is this act's: the API refusing, a malformed answer, a
    database error - each is logged as `blad` with its message and handed back,
    never raised, so a sweep over the library goes on to the next act.  What
    the failed attempt half-wrote is rolled back first, because after an error
    PostgreSQL refuses every statement on the connection until it is.
    """
    eli = act["eli"]
    try:
        outcome = _check(db, client, act, settings, run_id)
    except Exception as exc:                          # noqa: BLE001 - reported, not raised
        db.conn.rollback()
        message = f"{type(exc).__name__}: {exc}"
        db.record_unified_check(act["id"], FAILED, run_id=run_id, error=message)
        db.conn.commit()
        return CheckOutcome(eli, FAILED, error=message)
    db.conn.commit()
    return outcome


def _check(db: Database, client: EliClient, act, settings: Settings,
           run_id: int | None) -> CheckOutcome:
    act_id = act["id"]
    # Before anything is downloaded: a refresh overwrites the cached PDF, and
    # the cache is the only copy of the one the text on file was read from.
    registry.backfill(db, client, settings, act)

    actid = parse_act_id(act["eli"])
    metadata = client.act_metadata(actid)
    change_date = metadata.get("changeDate")
    if change_date:
        db.conn.execute("UPDATE acts SET change_date = %s WHERE id = %s",
                        (change_date, act_id))
    renditions = client.renditions(actid, metadata)
    if not any(r.text_type == UNIFIED_TEXT_TYPE for r in renditions):
        db.record_unified_check(act_id, NO_UNIFIED, run_id=run_id,
                                eli_change_date=change_date)
        return CheckOutcome(act["eli"], NO_UNIFIED)
    rendition = client.pick_rendition(renditions, UNIFIED_TEXT_TYPE)

    payload, _path = client.download(actid, rendition, refresh=True)
    digest = sha256(payload)
    seen_at = _now()
    current = db.unified_text(act_id)
    sighted = registry.register_sighting(
        db, settings, act, digest=digest, payload=payload,
        file_name=rendition.file_name, source_url=rendition.url,
        eli_change_date=change_date, seen_at=seen_at)
    db.record_unified_check(
        act_id, sighted.outcome, run_id=run_id, publication_id=sighted.publication_id,
        eli_change_date=change_date, checked_at=seen_at)
    if sighted.outcome == registry.RETURNED:
        # The source went back to a PDF already read once: no parsing, the
        # act just shows that reading again.  Before the digest is recorded,
        # because this swaps which row is current.
        registry.settle_current(db, act_id)
        current = db.unified_text(act_id)
    # Written on every look, same or different - "looked again, identical" is
    # what keeps `/ujednolicone` from calling a file nobody has re-checked
    # current (`Database.record_remote_digest`).  On the row that is current
    # *now*: after a return it is the restored one, and writing the digest to
    # the row just archived would leave the restored text with a stale one.
    if current is not None:
        db.record_remote_digest(int(current["id"]), digest, when=seen_at)
    return CheckOutcome(act["eli"], sighted.outcome, sighted.publication_id, sighted.ordinal)
