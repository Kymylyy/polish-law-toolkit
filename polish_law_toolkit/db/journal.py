"""Dziennik zmian tekstów: co program zrobił z tekstem, do testów i porównywania parserów.

Part of `Database`; `db/__init__.py` says why it is a mixin.

`replace_text` deletes a text's units before the fresh reading goes in, so
afterwards nothing says what the previous reading looked like.  When the
journal is on, `replace_text` first takes a fingerprint of every unit of the
text it is about to replace (`journal_snapshot`), and `insert_units` - which
runs next, in the same transaction - compares it with the units just written
and appends one row: what kind of write it was, the parser before and after,
how many units were added, removed and changed, and a few examples.  Read the
rows for one act in order and two parsers' readings of the same PDF stand side
by side.

Off by default and cheap when off: one read of a one-row table per write.  It
must never stop an import, so the comparison is guarded; the only thing it
leaves undone on failure is its own row.  Addressed by the act's ELI and not by
row id, for the reason `db/events.py` gives.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from polish_law_toolkit.db.conn import Conn

from .. import rows as _rows

logger = logging.getLogger(__name__)

#: What a write to a text was, as written in the `event` column and shown on the page.
EVENTS = {
    "nowy": "pierwszy odczyt tekstu",
    "ten-sam-plik": "ten sam plik przeczytany ponownie",
    "nowy-plik": "źródło podmieniło plik",
    "zbudowana": "wersja zbudowana przez inny moduł",
}

#: How many changed provisions a row keeps as examples, and how much of each wording.
EXAMPLES = 25
SNIPPET = 240

_FINGERPRINTS_SQL = """
    SELECT path, unit_type,
           md5(coalesce(heading, '') || '|' || coalesce(intro_text, '') || '|'
               || coalesce(text, '') || '|' || coalesce(outro_text, '')) AS digest,
           left(trim(both ' ' from coalesce(heading, '') || ' ' || coalesce(intro_text, '') || ' '
                     || coalesce(text, '') || ' ' || coalesce(outro_text, '')), %s) AS snippet,
           row_number() OVER (PARTITION BY path ORDER BY seq) AS nth
      FROM units WHERE text_id = %s ORDER BY seq"""


class JournalQueries:
    conn: Conn

    # ------------------------------------------------------------- the switch

    def journal_enabled(self) -> bool:
        row = self.conn.execute(
            "SELECT enabled FROM change_journal_state WHERE id = 1").fetchone()
        return bool(row and row[0])

    def set_journal_enabled(self, enabled: bool) -> None:
        self.conn.execute(
            "INSERT INTO change_journal_state (id, enabled, changed_at) VALUES (1, %s, %s) "
            "ON CONFLICT (id) DO UPDATE SET enabled = excluded.enabled, "
            "changed_at = excluded.changed_at",
            (1 if enabled else 0, _rows.now()))

    def clear_journal(self) -> int:
        """Delete every row; the switch stays as it is.  Returns how many went."""
        count = self.conn.execute("SELECT count(*) FROM change_journal").fetchone()[0]
        self.conn.execute("DELETE FROM change_journal")
        return int(count)

    # ----------------------------------------------------------------- writing

    def _fingerprints(self, text_id: int) -> dict[str, tuple[str, str]]:
        found = {}
        for row in self.conn.execute(_FINGERPRINTS_SQL, (SNIPPET, text_id)):
            key = row["path"] or ""
            if row["nth"] > 1:
                key = f"{key}#{row['nth']}"
            found[key] = (row["digest"], row["snippet"])
        return found

    def journal_snapshot(self, act_id: int, text_type: str, file_name: str | None,
                         archive_kind: str) -> dict[str, Any] | None:
        """The text about to be replaced, as it stands; `None` when the journal is off.

        Called by `replace_text` before it deletes anything.  A first reading has no
        predecessor, which is a snapshot with `before = None`.
        """
        if not self.journal_enabled():
            return None
        old = self.conn.execute(
            """SELECT id, sha256, parser_version FROM act_texts
                WHERE act_id = %s AND text_type = %s AND file_name IS NOT DISTINCT FROM %s
                  AND kind IS DISTINCT FROM %s""",
            (act_id, text_type, file_name, archive_kind)).fetchone()
        if old is None:
            return {"before": None}
        return {"before": self._fingerprints(old["id"]),
                "sha256": old["sha256"], "parser": old["parser_version"]}

    def journal_record(self, text_id: int, snapshot: dict[str, Any]) -> None:
        """Compare the units just written with the snapshot and append the row."""
        try:
            self._journal_record(text_id, snapshot)
        except Exception:  # noqa: BLE001 - the journal must never stop an import
            logger.exception("dziennik zmian: nie udało się zapisać wpisu dla tekstu %s", text_id)

    def _journal_record(self, text_id: int, snapshot: dict[str, Any]) -> None:
        text = self.conn.execute(
            """SELECT t.text_type, t.file_name, t.sha256, t.parser_version, t.source_format,
                      a.eli
                 FROM act_texts t JOIN acts a ON a.id = t.act_id WHERE t.id = %s""",
            (text_id,)).fetchone()
        if text is None:
            return
        after = self._fingerprints(text_id)
        before = snapshot.get("before")
        if text["source_format"] == "derived":
            event = "zbudowana"
        elif before is None:
            event = "nowy"
        elif snapshot.get("sha256") == text["sha256"]:
            event = "ten-sam-plik"
        else:
            event = "nowy-plik"
        added = removed = changed = 0
        examples: list[dict[str, str]] = []
        if before is not None:
            for key, (digest, snippet) in after.items():
                if key not in before:
                    added += 1
                    if len(examples) < EXAMPLES:
                        examples.append({"path": key, "co": "dodane", "po": snippet})
                elif before[key][0] != digest:
                    changed += 1
                    if len(examples) < EXAMPLES:
                        examples.append({"path": key, "co": "zmienione",
                                         "przed": before[key][1], "po": snippet})
            for key, (_digest, snippet) in before.items():
                if key not in after:
                    removed += 1
                    if len(examples) < EXAMPLES:
                        examples.append({"path": key, "co": "usunięte", "przed": snippet})
        self.conn.execute(
            """INSERT INTO change_journal
                   (at, act_eli, text_type, file_name, event, sha256, sha256_before,
                    parser_version, parser_before, units_before, units_after,
                    added, removed, changed, detail)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (_rows.now(), text["eli"], text["text_type"], text["file_name"], event,
             text["sha256"], snapshot.get("sha256"), text["parser_version"],
             snapshot.get("parser"), None if before is None else len(before), len(after),
             added, removed, changed, json.dumps({"przyklady": examples}, ensure_ascii=False)))

    # ----------------------------------------------------------------- reading

    def journal_rows(self, act_eli: str | None = None, limit: int = 200) -> list:
        if act_eli:
            return self.conn.execute(
                "SELECT * FROM change_journal WHERE act_eli = %s ORDER BY id DESC LIMIT %s",
                (act_eli, limit)).fetchall()
        return self.conn.execute(
            "SELECT * FROM change_journal ORDER BY id DESC LIMIT %s", (limit,)).fetchall()

    def journal_count(self) -> int:
        return int(self.conn.execute("SELECT count(*) FROM change_journal").fetchone()[0])
