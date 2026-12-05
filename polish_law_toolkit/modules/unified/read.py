"""Reading an archived publication into the act's text.

The PDF that was *checked* is the PDF that is *read*: the archived file goes
back into the download cache and `import_act` runs against it without a
refresh.  Fetching again would read whichever third version the source happens
to serve by then, and the register would claim a text for a publication it did
not come from.
"""

from __future__ import annotations

from pathlib import Path

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.filestore import FileStore
from polish_law_toolkit.eli_client import EliClient, TextRendition, sha256
from polish_law_toolkit.graph import import_act
from polish_law_toolkit.ids import parse_act_id
from polish_law_toolkit.kinds import UNIFIED_ARCHIVE_KIND, UNIFIED_TEXT_TYPE
from polish_law_toolkit.modules.unified import registry


def read_publication(db: Database, client: EliClient, settings: Settings, publication) -> int | None:
    """Make this publication's text the act's, returning the text row's id.

    `None` and a `read_error` on the publication when it could not be read: no
    file in the archive, a file that does not match its digest, or a parse
    that failed - in each the publication stays pending and the next run
    tries again.
    """
    act = db.get_act_by_id(int(publication["act_id"]))
    pub_id = int(publication["id"])
    if publication["text_id"] is not None:
        held = db.get_text(int(publication["text_id"]))
        if held is not None and held["kind"] == UNIFIED_ARCHIVE_KIND:
            # Read once, put aside when a newer one arrived: swap, don't parse.
            registry.settle_current(db, act["id"])
            db.conn.commit()
            return int(held["id"])
        if held is not None:
            return int(held["id"])

    problem = _unreadable(publication)
    if problem:
        db.link_unified_publication(pub_id, None, error=problem)
        db.conn.commit()
        return None

    actid = parse_act_id(act["eli"])
    rendition = TextRendition(UNIFIED_TEXT_TYPE, publication["file_name"],
                              publication["source_url"])
    cache = client._cache_file_for(actid, rendition)
    FileStore(client.settings).write(cache, Path(publication["archive_path"]).read_bytes())

    state = import_act(act["eli"], client, db, text_type=UNIFIED_TEXT_TYPE, refresh=False)
    if state.get("error"):
        db.conn.rollback()
        db.link_unified_publication(
            pub_id, None, error=f"{state.get('failed_stage')}: {state['error']}")
        db.conn.commit()
        return None
    row = db.unified_text(act["id"])
    if row is None or row["sha256"] != publication["sha256"]:
        db.link_unified_publication(
            pub_id, None, error="Odczytany plik nie zgadza się z sumą publikacji.")
        db.conn.commit()
        return None
    db.link_unified_publication(pub_id, int(row["id"]))
    last = db.last_unified_sighting(act["id"])
    if last is not None:
        db.record_remote_digest(int(row["id"]), last["sha256"])
    # A plain import makes its text primary; see `unified_body`.
    db.mark_in_force(act["id"])
    # An older publication read after a newer one must not leave itself on top.
    registry.settle_current(db, act["id"])
    db.conn.commit()
    return int(row["id"])


def _unreadable(publication) -> str | None:
    path = publication["archive_path"]
    if not path or not Path(path).is_file():
        return "Brak pliku tej publikacji w archiwum."
    if sha256(Path(path).read_bytes()) != publication["sha256"]:
        return "Plik w archiwum nie zgadza się z sumą publikacji."
    return None
