"""A person's own reading of a file, and how that fragment has been read since.

Part of `Database`; `db/__init__.py` says why it is a mixin.

Two tables, and the shape of both follows from one decision: the record is
append-only.  Changing one's mind writes a row pointing back at the old one,
withdrawing sets a date, and nothing is ever deleted - because the chain of
rows over one anchor *is* the history of what was decided about that fragment,
and a history that can be overwritten is not one.

So "what applies now" is a query rather than a row, and it lives here so that
it cannot drift: the newest row per anchor that nobody has withdrawn.
"""

from __future__ import annotations

from polish_law_toolkit.db._row import Row
from polish_law_toolkit.db.conn import Conn

import json
from typing import Any, Mapping, Sequence

from .. import PARSER_VERSION, actor as _actor
from ..rows import now as _now


def scope_key_of(text: Mapping[str, Any]) -> str:
    """How a version is named in `text_corrections`.

    Its natural key, `text_type|file_name` - the one
    `UNIQUE(act_id, text_type, file_name)` guarantees - because `text_id` is
    deleted and re-minted by the very re-import a correction has to survive.
    The same reasoning, and the same key, as `web.verdicts._text_of`.
    """
    return f"{text['text_type']}|{text['file_name']}"


#: The newest row per anchor that nobody has withdrawn.  `kind` is part of the
#: grouping because two different things can be said about one line - that it
#: reads differently *and* that it belongs elsewhere - and neither supersedes
#: the other.
_IN_FORCE = """
    SELECT c.* FROM text_corrections c
     WHERE c.act_id = %s AND c.scope = %s AND c.scope_key = %s
       AND c.withdrawn_at IS NULL
       AND c.id = (SELECT MAX(d.id) FROM text_corrections d
                    WHERE d.act_id = c.act_id AND d.scope = c.scope
                      AND d.scope_key = c.scope_key
                      AND d.anchor = c.anchor AND d.kind = c.kind
                      AND d.withdrawn_at IS NULL)
     ORDER BY c.ordinal_hint NULLS FIRST, c.id
"""


class CorrectionQueries:
    conn: Conn

    # ------------------------------------------------------------ reading

    def corrections_in_force(self, act_id: int, scope: str,
                             scope_key: str) -> list[Row]:
        """What a parse of this artefact should replay."""
        return list(self.conn.execute(_IN_FORCE, (act_id, scope, scope_key)))

    def corrections_for_act(self, act_id: int,
                            scope: str | None = None) -> list[Row]:
        """Every correction on the act, newest first, withdrawn ones included.

        The queue shows withdrawn and superseded rows too: a correction
        somebody took back is part of what happened to this act, and hiding it
        would make the queue a picture of the present rather than a record.
        """
        sql = "SELECT * FROM text_corrections WHERE act_id = %s"
        args: list[Any] = [act_id]
        if scope:
            sql += " AND scope = %s"
            args.append(scope)
        return list(self.conn.execute(sql + " ORDER BY made_at DESC, id DESC", args))

    def correction(self, correction_id: int) -> Row | None:
        return self.conn.execute(
            "SELECT * FROM text_corrections WHERE id = %s", (correction_id,)
        ).fetchone()

    def correction_history(self, act_id: int, scope: str, scope_key: str,
                           anchor: str, kind: str) -> list[Row]:
        """Every decision ever made about this fragment, oldest first."""
        return list(self.conn.execute(
            """SELECT * FROM text_corrections
                WHERE act_id = %s AND scope = %s AND scope_key = %s
                  AND anchor = %s AND kind = %s
                ORDER BY id""",
            (act_id, scope, scope_key, anchor, kind),
        ))

    def correction_readings(self, correction_id: int) -> list[Row]:
        """How the parser read this fragment, parse by parse, oldest first."""
        return list(self.conn.execute(
            "SELECT * FROM correction_readings WHERE correction_id = %s ORDER BY id",
            (correction_id,),
        ))

    def correction_summary(self, act_id: int) -> dict[str, int]:
        """Counts for the badge and the completeness strip."""
        row = self.conn.execute(
            """SELECT
                 COUNT(*)                                            AS total,
                 COUNT(*) FILTER (WHERE applied_at IS NULL)          AS unapplied,
                 COUNT(*) FILTER (WHERE lapsed IS NOT NULL)          AS lapsed
               FROM text_corrections
              WHERE act_id = %s AND withdrawn_at IS NULL""",
            (act_id,),
        ).fetchone()
        return {
            "total": row["total"] or 0,
            "unapplied": row["unapplied"] or 0,
            "lapsed": row["lapsed"] or 0,
            "open": (row["unapplied"] or 0) + (row["lapsed"] or 0),
        }

    def corrected_units(self, text_id: int) -> set[int]:
        """Which provisions of this version somebody put their hand to."""
        return {
            row["id"] for row in self.conn.execute(
                "SELECT id FROM units WHERE text_id = %s AND corrected = 1", (text_id,)
            )
        }

    # ------------------------------------------------------------ writing

    def save_correction(self, act_id: int, *, scope: str, scope_key: str, kind: str,
                        anchor: str, value: str | None, guard: str | None = None,
                        ordinal_hint: int | None = None, slot: str | None = None,
                        parser_read: Mapping[str, Any] | None = None,
                        because_kind: str | None = None,
                        because_fingerprint: str | None = None,
                        because_said: str | None = None,
                        citation: str | None = None, note: str | None = None,
                        author: str | None = None) -> int:
        """Record one correction, superseding whatever it replaces.

        Never an UPDATE.  A second opinion about the same fragment is a second
        row that names the first, so both the old reading and the fact that
        somebody changed their mind stay on file.
        """
        # The person signed in, when there is one, is the author: the page that
        # asks for a correction does not have to remember to say so.
        author = _actor.CURRENT.get() or author
        previous = self.conn.execute(
            """SELECT id FROM text_corrections
                WHERE act_id = %s AND scope = %s AND scope_key = %s
                  AND anchor = %s AND kind = %s AND withdrawn_at IS NULL
                ORDER BY id DESC LIMIT 1""",
            (act_id, scope, scope_key, anchor, kind),
        ).fetchone()
        cur = self.conn.execute(
            """INSERT INTO text_corrections
               (act_id, scope, scope_key, kind, anchor, guard, ordinal_hint, slot,
                value, parser_read, parser_version, because_kind,
                because_fingerprint, because_said, citation, note, author,
                made_at, supersedes)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               RETURNING id""",
            (act_id, scope, scope_key, kind, anchor, guard, ordinal_hint, slot,
             value, json.dumps(dict(parser_read or {}), ensure_ascii=False),
             PARSER_VERSION, because_kind, because_fingerprint, because_said,
             citation, note, author, _now(),
             previous["id"] if previous else None),
        )
        if previous:
            # The one it replaces stops applying, but stays readable.
            self.conn.execute(
                "UPDATE text_corrections SET withdrawn_at = %s WHERE id = %s",
                (_now(), previous["id"]),
            )
        new_id = int(cur.fetchone()[0])
        self.record_event(
            "correction.add", act_id, f"{scope}|{scope_key}|{kind}|{anchor}",
            {"scope": scope, "scope_key": scope_key, "kind": kind, "anchor": anchor,
             "guard": guard, "slot": slot, "value": value, "parser_read": dict(parser_read or {}),
             "parser_version": PARSER_VERSION, "citation": citation, "note": note,
             # What picks the right row when the anchor matches several, and what
             # the correction answered: without them it expires as ambiguous elsewhere.
             "ordinal_hint": ordinal_hint, "because_kind": because_kind,
             "because_fingerprint": because_fingerprint, "because_said": because_said},
            by=author or None)
        self.conn.commit()
        return new_id

    def withdraw_correction(self, correction_id: int) -> None:
        """Take a correction back without erasing that it was made."""
        row = self.conn.execute(
            "SELECT act_id, scope, scope_key, kind, anchor FROM text_corrections "
            "WHERE id = %s AND withdrawn_at IS NULL", (correction_id,)).fetchone()
        if row is not None:
            self.record_event("correction.withdraw", row["act_id"],
                              f"{row['scope']}|{row['scope_key']}|{row['kind']}|{row['anchor']}")
        self.conn.execute(
            "UPDATE text_corrections SET withdrawn_at = %s WHERE id = %s "
            "AND withdrawn_at IS NULL",
            (_now(), correction_id),
        )
        self.conn.commit()

    def record_reading(self, correction_id: int, *, outcome: str,
                       parser_read: Mapping[str, Any] | None = None,
                       text_id: int | None = None, why: str | None = None) -> None:
        """What the parser made of this fragment on this pass.

        Written whether the correction could be placed or not, because "it
        stopped matching, at this parser version, on this date" is exactly the
        thing somebody will need to know later.  Also refreshes the row's own
        `lapsed`, which is what the check and the queue read.
        """
        self.conn.execute(
            """INSERT INTO correction_readings
               (correction_id, at, parser_version, text_id, outcome, parser_read, why)
               VALUES (%s, %s, %s, %s, %s, %s, %s)""",
            (correction_id, _now(), PARSER_VERSION, text_id, outcome,
             json.dumps(dict(parser_read or {}), ensure_ascii=False) if parser_read else None,
             why),
        )
        self.conn.execute(
            "UPDATE text_corrections SET lapsed = %s WHERE id = %s",
            (why if outcome == "lapsed" else None, correction_id),
        )

    def mark_corrections_applied(self, ids: Sequence[int]) -> None:
        """Say that the stored text now reflects these.

        Kept apart from recording them: a correction written down and a
        correction carried out are two states, and collapsing them would let a
        page claim the text says something it does not yet say.
        """
        if not ids:
            return
        self.conn.executemany(
            "UPDATE text_corrections SET applied_at = %s WHERE id = %s",
            [(_now(), int(i)) for i in ids],
        )
        self.conn.commit()
