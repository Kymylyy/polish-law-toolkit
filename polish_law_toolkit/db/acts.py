"""The act itself: its metadata and its renditions.

Part of `Database`; `db/__init__.py` says why it is a mixin.
"""

from __future__ import annotations

from polish_law_toolkit.db._row import Row
from polish_law_toolkit.db.conn import Conn

import json
from typing import Sequence

from .. import PARSER_VERSION
from ..parsing.model import Unit
from ..rows import now as _now
from ..kinds import UNIFIED_ARCHIVE_KIND, UNIFIED_TEXT_TYPE


class ActQueries:
    conn: Conn

    # ------------------------------------------------------------------ acts

    def upsert_act(self, meta: dict) -> int:
        """Insert or refresh an act's metadata, returning its row id.

        Does not commit: an import writes the act, its text and its units in one
        transaction, so a failure part-way through leaves nothing behind.
        """
        eli = meta["ELI"] if "ELI" in meta else f"{meta['publisher']}/{meta['year']}/{meta['pos']}"
        row = {
            "eli": eli,
            "publisher": meta.get("publisher"),
            "year": meta.get("year"),
            "position": meta.get("pos"),
            "volume": meta.get("volume") or None,
            "address": meta.get("address"),
            "display_address": meta.get("displayAddress"),
            "title": meta.get("title") or eli,
            "act_type": meta.get("type"),
            "status": meta.get("status"),
            "in_force": meta.get("inForce"),
            "announcement_date": meta.get("announcementDate"),
            "promulgation_date": meta.get("promulgation"),
            "entry_into_force": meta.get("entryIntoForce"),
            "valid_from": meta.get("validFrom"),
            "repeal_date": meta.get("repealDate"),
            "change_date": meta.get("changeDate"),
            "keywords_json": json.dumps(meta.get("keywords") or [], ensure_ascii=False),
            "metadata_json": json.dumps(meta, ensure_ascii=False),
            "imported_at": _now(),
        }
        cols = ", ".join(row)
        placeholders = ", ".join(f"%({c})s" for c in row)
        updates = ", ".join(f"{c}=excluded.{c}" for c in row if c != "eli")
        self.conn.execute(
            f"INSERT INTO acts ({cols}) VALUES ({placeholders}) "
            f"ON CONFLICT(eli) DO UPDATE SET {updates}",
            row,
        )
        act_id = int(self.conn.execute("SELECT id FROM acts WHERE eli = %s", (eli,)).fetchone()[0])
        self._store_references(act_id, meta.get("references") or {})
        return act_id

    #: What `refresh_metadata` is allowed to touch.  Deliberately excludes
    #: `title` and the address columns (an act does not get renamed under a
    #: reader mid-session) and, above all, `imported_at`: the main page reads
    #: that as "ostatnio wgrano", and re-reading an act's metadata has not
    #: re-uploaded its text.
    _REFRESHED = ("status", "in_force", "valid_from", "repeal_date",
                  "change_date", "keywords_json", "metadata_json")

    def refresh_metadata(self, act_id: int, meta: dict) -> None:
        """Bring a stored act's metadata up to date, without re-importing it.

        The counts the main page shows against - how many publications the
        Sejm lists for the act, in each relation - come from `act_references`,
        which until now was written only by `upsert_act`, and so only by a text
        import.  Anything else that fetched this metadata threw it away, which
        left the denominators frozen at whatever they were when the text was
        last fetched.  A newly published text would not appear as missing until
        somebody re-imported the act to find out.
        """
        row = {
            "status": meta.get("status"),
            "in_force": meta.get("inForce"),
            "valid_from": meta.get("validFrom"),
            "repeal_date": meta.get("repealDate"),
            "change_date": meta.get("changeDate"),
            "keywords_json": json.dumps(meta.get("keywords") or [], ensure_ascii=False),
            "metadata_json": json.dumps(meta, ensure_ascii=False),
            "act_id": act_id,
        }
        assignments = ", ".join(f"{c} = %({c})s" for c in self._REFRESHED)
        self.conn.execute(f"UPDATE acts SET {assignments} WHERE id = %(act_id)s", row)
        self._store_references(act_id, meta.get("references") or {})

    def unified_text(self, act_id: int) -> Row | None:
        """The act's own tekst ujednolicony, if it has been fetched.

        Told apart from a version by what it is: a rendition of type `U` that no
        placement has claimed (`kind IS NULL`), rather than one a module placed
        among the dated versions or holds undated.  Not `is_primary`, which
        answers the different question of which text the act opens at - an act
        can have a primary text and no tekst ujednolicony at all.

        `text_type = 'U'` only (`kinds.UNIFIED_TEXT_TYPE`) - a `T` found here
        is not a second way to reach the current text, it is a rendition that
        was fetched and parked.  Treating it as "ujednolicony" showed a dated,
        older text under a label that promises today's state.
        """
        return self.conn.execute(
            "SELECT * FROM act_texts WHERE act_id = %s AND kind IS NULL "
            "AND text_type = 'U' "
            "ORDER BY parsed_at DESC NULLS LAST LIMIT 1",
            (act_id,),
        ).fetchone()

    def unplaced_rendition(self, act_id: int, text_type: str) -> Row | None:
        """One rendition of this act that is not among its dated versions.

        An import that reads several printings of the same text can open the
        act's history with only one of them, so the rest are parked by
        `unplace_version` - stored whole, with their units, their source lines
        and their own kontrola, and until now addressable by nothing at all.
        Every act view selects a version by date, and a parked rendition has no
        date to select it with.

        Keyed by the API's own rendition code, which is unique among an act's
        unplaced rows and needs no database id in a URL.  Placed versions are
        deliberately out of scope: they already have a date, and answering
        `?wydanie=T` with a version that `?na=` also reaches would give one
        text two addresses.
        """
        return self.conn.execute(
            "SELECT * FROM act_texts WHERE act_id = %s AND text_type = %s "
            "AND kind IS NULL ORDER BY parsed_at DESC NULLS LAST LIMIT 1",
            (act_id, text_type),
        ).fetchone()

    def _store_references(self, act_id: int, refs: dict) -> None:
        self.conn.execute("DELETE FROM act_references WHERE act_id = %s", (act_id,))
        rows = [
            (act_id, relation, entry.get("id"), entry.get("date"), entry.get("art"))
            for relation, entries in refs.items()
            if isinstance(entries, list)
            for entry in entries
            if isinstance(entry, dict) and entry.get("id")
        ]
        self.conn.executemany(
            "INSERT INTO act_references (act_id, relation, target, date, article) "
            "VALUES (%s, %s, %s, %s, %s)",
            rows,
        )

    # ----------------------------------------------------------------- texts

    def replace_text(
        self,
        act_id: int,
        *,
        text_type: str,
        text_type_label: str,
        file_name: str,
        source_url: str,
        source_format: str,
        sha256: str,
        byte_size: int,
        page_count: int,
        basis_note: str | None,
        stats: dict,
        warnings: Sequence[str],
        make_primary: bool = True,
    ) -> int:
        """Store a rendition, dropping anything previously imported for it.

        The parser stamp is taken from `source_format` rather than written
        unconditionally, because for years it was unconditional: this method
        put `PARSER_VERSION` on everything it wrote, `versions.derive` goes
        through it too, and so every version a module built out of others
        claimed to have been read by a PDF parser that never saw it - which
        `_zestawienie.html` duly printed.  A derived version's provenance is
        stamped by the stage that built it.

        Decided here, off the one field that already says what kind of thing
        this is, rather than as an argument each caller passes: an argument is
        something the next writer of derived versions can get wrong the same
        way, and this is not.
        """
        # Before anything is deleted: the journal (`db/journal.py`) compares the
        # fresh reading with what is about to disappear.  `None` when it is off.
        snapshot = self.journal_snapshot(act_id, text_type, file_name, UNIFIED_ARCHIVE_KIND)
        # The same moment serves the id map (`db/stability.py`): what the text and its
        # units were numbered before the delete-and-insert below.
        remap = self.remap_snapshot(act_id, text_type, file_name, UNIFIED_ARCHIVE_KIND)
        # The act's own tekst ujednolicony is republished by the Kancelaria
        # under one file name, so "the same rendition" is not "the same text":
        # a different digest means the source has moved on, and what was read
        # before is the previous publication - kept, not dropped.  Only the
        # unified text from the act's own address qualifies; every other
        # rendition is replaced as before, and the same digest (a re-read by a
        # newer parser) rebuilds in place.
        if text_type == UNIFIED_TEXT_TYPE:
            self.conn.execute(
                """UPDATE act_texts SET kind = %s, is_primary = 0
                    WHERE act_id = %s AND text_type = %s AND file_name = %s
                      AND kind IS NULL
                      AND sha256 IS DISTINCT FROM %s""",
                (UNIFIED_ARCHIVE_KIND, act_id, text_type, file_name, sha256),
            )
        # Delete the units explicitly rather than leaning on the cascade, so the
        # full-text triggers definitely run.
        self.conn.execute(
            """DELETE FROM units WHERE text_id IN (
                   SELECT id FROM act_texts
                    WHERE act_id = %s AND text_type = %s AND file_name = %s
                      AND kind IS DISTINCT FROM %s)""",
            (act_id, text_type, file_name, UNIFIED_ARCHIVE_KIND),
        )
        self.conn.execute(
            "DELETE FROM act_texts WHERE act_id = %s AND text_type = %s AND file_name = %s "
            "AND kind IS DISTINCT FROM %s",
            (act_id, text_type, file_name, UNIFIED_ARCHIVE_KIND),
        )
        cur = self.conn.execute(
            """INSERT INTO act_texts
               (act_id, text_type, text_type_label, file_name, source_url, source_format,
                sha256, byte_size, page_count, basis_note, is_primary, parser_version,
                parsed_at, stats_json, warnings_json)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               RETURNING id""",
            (
                act_id, text_type, text_type_label, file_name, source_url, source_format,
                sha256, byte_size, page_count, basis_note, 1 if make_primary else 0,
                None if source_format == "derived" else PARSER_VERSION, _now(),
                json.dumps(stats, ensure_ascii=False),
                json.dumps(list(warnings), ensure_ascii=False),
            ),
        )
        text_id = int(cur.fetchone()[0])
        if snapshot is not None:
            # `insert_units` runs next for this text and finishes the entry.
            self.__dict__.setdefault("_journal_pending", {})[text_id] = snapshot
        if remap is not None:
            self.__dict__.setdefault("_remap_pending", {})[text_id] = remap
        if make_primary:
            self.conn.execute(
                "UPDATE act_texts SET is_primary = 0 WHERE act_id = %s AND id != %s",
                (act_id, text_id),
            )
        return text_id

    # ----------------------------------------------------------------- units

    def insert_units(self, act_id: int, text_id: int, root: Unit) -> dict[int, int]:
        """Write a whole unit tree depth-first, preserving document order.

        Returns ``id(unit) -> row id`` so the caller can resolve which unit each
        source line fed.
        """
        seq = 0
        rows: list[tuple] = []
        id_of: dict[int, int] = {}

        def size(unit: Unit) -> int:
            return 1 + sum(size(child) for child in unit.children)

        # Every id is needed before its row is written - a child names its
        # parent's - so they are all taken at once, from the sequence.
        ids = iter(self._reserve_ids(
            "units", sum(size(child) for child in root.children)))

        def visit(unit: Unit, parent_db_id: int | None) -> None:
            nonlocal seq
            db_id = next(ids)
            id_of[id(unit)] = db_id
            seq += 1
            rows.append(
                (
                    db_id, act_id, text_id, parent_db_id, unit.unit_type,
                    unit.number or None, unit.number_raw or None, unit.sort_key,
                    unit.ordinal, seq, unit.depth, unit.label, unit.citation, unit.path,
                    unit.heading, unit.intro_text, unit.text, unit.outro_text,
                    unit.page_from or None, unit.page_to or None,
                    json.dumps(unit.footnote_refs) if unit.footnote_refs else None,
                    getattr(unit, "node_id", None),
                    getattr(unit, "status", None) or "in_force",
                    json.dumps(unit.blocks) if getattr(unit, "blocks", None) else None,
                    1 if getattr(unit, "corrected", False) else 0,
                    getattr(unit, "bracket", "") or "",
                )
            )
            for child in unit.children:
                visit(child, db_id)

        for child in root.children:
            visit(child, None)

        self.conn.executemany(
            """INSERT INTO units
               (id, act_id, text_id, parent_id, unit_type, number, number_raw, sort_key,
                ordinal, seq, depth, label, citation, path, heading, intro_text, text,
                outro_text, page_from, page_to, footnote_refs, node_id, status, blocks,
                corrected, bracket)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                       %s, %s)""",
            rows,
        )
        pending = self.__dict__.get("_journal_pending")
        if pending and text_id in pending:
            self.journal_record(text_id, pending.pop(text_id))
        moved = self.__dict__.get("_remap_pending")
        if moved and text_id in moved:
            self.remap_record(text_id, moved.pop(text_id))
        self.refresh_node_uids(r[21] for r in rows)
        return id_of

    def record_remote_digest(self, text_id: int, digest: str, *,
                             when: str | None = None) -> None:
        """What the source is serving under this file's address right now.

        Written on *every* re-check, not only where it differs.  The row that
        says "looked again, identical" is the whole reason the pair of columns
        exists: without it a file verified this morning and a file nobody has
        opened since the import are the same row, and the interface would have
        to call both of them fine.
        """
        self.conn.execute(
            "UPDATE act_texts SET remote_sha256 = %s, remote_checked_at = %s "
            "WHERE id = %s", (digest, when or _now(), text_id))

