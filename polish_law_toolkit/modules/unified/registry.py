"""What the source has served as an act's tekst ujednolicony, and for how long.

The source gives no `ETag`, `Last-Modified` or `Content-Length`, so the only
way to know the PDF changed is to fetch it and compare digests.  Each fetch is
therefore a *sighting*: "at this moment the source was serving PDF X".  This
module turns sightings into the register - numbered publications and the
unbroken periods each was seen for - and nothing else; fetching is
`unified.check`'s, reading is `unified.read`'s.

A period is not a publication date.  A PDF seen from the 3rd to the 9th was
served *at least* then; it may have appeared a minute after the check that
found it absent, or eleven hours.  The precision is the interval between
checks, and a publication rebuilt from a text already on file
(`seen_estimated`) carries the date it was read, which is later than the truth.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta
from dataclasses import dataclass
from pathlib import Path

from polish_law_toolkit.config import Settings
from polish_law_toolkit.fileio import write_atomically
from polish_law_toolkit.db import Database
from polish_law_toolkit.eli_client import TextRendition, sha256
from polish_law_toolkit.ids import parse_act_id
from polish_law_toolkit.rows import now as _now
from polish_law_toolkit.kinds import UNIFIED_ARCHIVE_KIND, UNIFIED_TEXT_TYPE

NEW = "nowa"
UNCHANGED = "bez-zmian"
RETURNED = "powrot"


@dataclass(frozen=True, slots=True)
class Sighted:
    """What one sighting came to."""

    outcome: str
    publication_id: int
    ordinal: int


def archive_path_for(settings: Settings, act, digest: str, when: str) -> Path:
    """`ujednolicone/DU/1997/483/2026-10-03_ab12cd34ef56.pdf`.

    Dated by the day it was first seen and named by the start of its digest, so
    two PDFs seen on one day cannot collide and the listing reads in order.
    """
    return (settings.unified_archive_dir / str(act["publisher"]) / str(act["year"])
            / str(act["position"]) / f"{when[:10]}_{digest[:12]}.pdf")


def write_archive(path: Path, payload: bytes) -> None:
    """Whole file or none, as `EliClient.download` writes its cache."""
    write_atomically(path, payload)


def register_sighting(
    db: Database, settings: Settings, act, *, digest: str, payload: bytes | None,
    file_name: str | None, source_url: str | None, eli_change_date: str | None = None,
    text_id: int | None = None, seen_at: str | None = None,
) -> Sighted:
    """Record that the source served this PDF now, and say what that means.

    `nowa` - a digest the act has never had: a numbered publication and its
    file in the archive.  `bez-zmian` - the same as the latest period, which
    is extended.  `powrot` - a digest the act had *before* the latest one, so
    the source went back; a second period opens for it rather than the first
    being stretched across the interval it was not being served.

    `payload` may be absent for a caller that knows the digest but not the
    bytes (a text read before the register existed); the publication is then
    registered without a file, and gets one the next time its PDF is seen.
    """
    seen_at = seen_at or _now()
    publication = db.unified_publication_by_digest(act["id"], digest)
    last = db.last_unified_sighting(act["id"])
    if publication is None:
        path = None
        if payload is not None:
            target = archive_path_for(settings, act, digest, seen_at)
            write_archive(target, payload)
            path = str(target)
        publication_id = db.add_unified_publication(
            act["id"], sha256=digest, byte_size=len(payload) if payload is not None else None,
            file_name=file_name, source_url=source_url, archive_path=path,
            eli_change_date=eli_change_date, seen_at=seen_at, text_id=text_id)
        ordinal = int(db.conn.execute(
            "SELECT ordinal FROM unified_publications WHERE id = %s",
            (publication_id,)).fetchone()[0])
        return Sighted(NEW, publication_id, ordinal)

    publication_id = int(publication["id"])
    if payload is not None and not _archived(publication):
        target = archive_path_for(settings, act, digest, str(publication["first_seen_at"]))
        write_archive(target, payload)
        db.set_unified_archive_path(publication_id, str(target))
    if text_id is not None and publication["text_id"] != text_id:
        db.link_unified_publication(publication_id, text_id)
    if last is not None and int(last["publication_id"]) == publication_id:
        db.extend_unified_sighting(int(last["id"]), publication_id, seen_at)
        return Sighted(UNCHANGED, publication_id, int(publication["ordinal"]))
    db.open_unified_sighting(publication_id, act["id"], seen_at)
    return Sighted(RETURNED, publication_id, int(publication["ordinal"]))


def _archived(publication) -> bool:
    return bool(publication["archive_path"]) and Path(publication["archive_path"]).is_file()


def backfill(db: Database, client, settings: Settings, act,
             fresh_text_id: int | None = None) -> int:
    """Turn the unified texts already on file into the first publications.

    For an act that has been imported before the register existed: whatever it
    holds as a `U` - the current one and any archived by `replace_text` - was
    read from some PDF, and that is the best account there is of what the
    source served.  Dated by when each was read, and marked `seen_estimated`
    so no page presents that as when the source began serving it.  The newest
    gets its PDF from the download cache if the cache still holds that very
    file; the others cannot be recovered and are registered without one.

    Done *before* a check downloads anything, because a check refreshes the
    cache and with it the only copy of the PDF the text on file was read from.
    `fresh_text_id` is a text the caller has just read from the source: it is
    left to be registered as the sighting it is, not guessed at from its
    reading date.  Returns how many publications it made.
    """
    if db.unified_publications(act["id"]):
        return 0
    rows = db.conn.execute(
        """SELECT * FROM act_texts
            WHERE act_id = %s AND text_type = %s
              AND (kind IS NULL OR kind = %s)
              AND sha256 IS NOT NULL
         ORDER BY parsed_at NULLS FIRST, id""",
        (act["id"], UNIFIED_TEXT_TYPE, UNIFIED_ARCHIVE_KIND)).fetchall()
    rows = [row for row in rows if row["id"] != fresh_text_id]
    made = 0
    newest = rows[-1]["id"] if rows else None
    seen: set[str] = set()
    for row in rows:
        if row["sha256"] in seen:
            continue
        seen.add(row["sha256"])
        payload = _cached_payload(client, act, row) if row["id"] == newest else None
        at = row["parsed_at"] or _now()
        path = None
        if payload is not None:
            target = archive_path_for(settings, act, row["sha256"], at)
            write_archive(target, payload)
            path = str(target)
        db.add_unified_publication(
            act["id"], sha256=row["sha256"], byte_size=row["byte_size"],
            file_name=row["file_name"], source_url=row["source_url"], archive_path=path,
            eli_change_date=None, seen_at=at, estimated=True, text_id=row["id"])
        made += 1
    return made


def _cached_payload(client, act, row) -> bytes | None:
    """The cached copy of this row's PDF, if it is still that very file."""
    if not row["source_url"] or not row["file_name"]:
        return None
    rendition = TextRendition(UNIFIED_TEXT_TYPE, row["file_name"], row["source_url"])
    held = client.cached(parse_act_id(act["eli"]), rendition)
    if held is None:
        return None
    payload, _path = held
    return payload if sha256(payload) == row["sha256"] else None


def register_current(db: Database, client, settings: Settings, act_id: int, *,
                     seen_at: str | None = None) -> Sighted | None:
    """Record the text on file as a sighting - for the paths that fetch without checking.

    The button, `import` and the full import all fetch the act's own `U`
    outside the schedule.  Those fetches are as good a sighting as the
    scheduled one - they are the source answering - and leaving them out would
    mean the register missed whatever the Kancelaria published between the
    two scheduled looks that someone happened to download.
    """
    act = db.get_act_by_id(act_id)
    row = db.unified_text(act_id)
    if act is None or row is None or not row["sha256"]:
        return None
    seen_at = seen_at or _now()
    # Before this one is registered, or it would be the only one - and the
    # row it replaced, now archived, would never be.  The text on file is
    # left out when it was read by the very fetch being recorded: a first
    # import used to register it twice over, once "estimated" from its
    # reading date and once as seen, so a text downloaded a minute ago was
    # labelled as one held "before the source was checked".
    backfill(db, client, settings, act,
             fresh_text_id=row["id"] if _read_just_now(row, seen_at) else None)
    sighted = register_sighting(
        db, settings, act, digest=row["sha256"], payload=_cached_payload(client, act, row),
        file_name=row["file_name"], source_url=row["source_url"],
        eli_change_date=act["change_date"],
        text_id=row["id"], seen_at=seen_at)
    # The fetch asked the source and was given this file: that is a look at
    # the source as much as the scheduled one is, so it goes in the same log
    # and leaves the same digest behind.  Without it an act fetched a minute
    # ago read "nie sprawdzano u źródła" on every page about it.
    db.record_unified_check(act_id, sighted.outcome, publication_id=sighted.publication_id,
                            eli_change_date=act["change_date"], checked_at=seen_at)
    db.record_remote_digest(int(row["id"]), row["sha256"], when=seen_at)
    return sighted


#: How recently a text must have been read to count as read by the fetch
#: being recorded.  A fetch that brings a new file reads it in the same job,
#: minutes before the sighting; a text read days ago and fetched again
#: unchanged keeps its old reading date as the earliest it is known served.
JUST_NOW = timedelta(hours=1)


def _read_just_now(row, seen_at: str) -> bool:
    if not row["parsed_at"]:
        return False
    try:
        return (datetime.fromisoformat(seen_at)
                - datetime.fromisoformat(str(row["parsed_at"]))) <= JUST_NOW
    except ValueError:
        return False


def note_fetch(db: Database, client, act_id: int | None) -> Sighted | None:
    """`register_current`, for a caller whose own work must not depend on it.

    The register is a record of what happened; an import that fetched and
    stored a text has succeeded whether or not the record could be kept, so a
    failure here is rolled back and swallowed rather than turned into a failed
    import.  Settings come from the client that made the fetch, which is how
    the callers - some of them deep in `full_import` - reach them without
    each growing a parameter.
    """
    settings = getattr(client, "settings", None)
    if act_id is None or settings is None:
        return None
    try:
        sighted = register_current(db, client, settings, act_id)
        db.conn.commit()
        return sighted
    except Exception:                                 # noqa: BLE001 - a record, not the work
        db.conn.rollback()
        return None


def on_text_fetched(*, db: Database, client, act_id: int | None,
                    text_type: str | None, **_ignored) -> None:
    """Hear of a text fetched from the act's own address (`modules.TEXT_FETCHED`).

    Only the tekst ujednolicony is a sighting of what this register tracks;
    any other rendition fetched the same way is not the source's current
    text and is ignored.
    """
    if text_type == UNIFIED_TEXT_TYPE:
        note_fetch(db, client, act_id)


def archived_pdf(db: Database, act_id: int, digest: str | None) -> bytes | None:
    """The archived file of the publication with this digest, if it is still intact.

    What serves a version's PDF: the download cache holds only whichever file
    was fetched last, so for any publication but the newest it holds the wrong
    one, and the archive is the only place the right one is.
    """
    if not digest:
        return None
    publication = db.unified_publication_by_digest(act_id, digest)
    if publication is None or not _archived(publication):
        return None
    payload = Path(publication["archive_path"]).read_bytes()
    return payload if sha256(payload) == digest else None


def settle_current(db: Database, act_id: int) -> bool:
    """Make the act's current `U` row the one the source is serving now.

    Reading publications can finish in any order - one that failed is read on
    the next run, after a newer one - and the source can go back to an old
    PDF.  Either way what the act shows must be the publication of the latest
    period, so if its text is held as an archive row the two swap.
    """
    last = db.last_unified_sighting(act_id)
    if last is None:
        return False
    publication = db.unified_publication(act_id, int(last["ordinal"]))
    if publication is None or publication["text_id"] is None:
        return False
    target = db.get_text(int(publication["text_id"]))
    if target is None or target["kind"] != UNIFIED_ARCHIVE_KIND:
        return False
    current = db.unified_text(act_id)
    if current is not None:
        db.archive_unified_row(int(current["id"]))
    db.restore_unified_row(int(target["id"]))
    db.mark_in_force(act_id)
    return True
