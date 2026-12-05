"""Node identity across versions, and the pairings a person confirms.

Part of `Database`; `db/__init__.py` says why it is a mixin.
"""

from __future__ import annotations

from polish_law_toolkit.db._row import Row
from polish_law_toolkit.db.conn import Conn

import json
from typing import Any, Iterable, Mapping, Sequence

from ..provenance import IDENTITY_VERSION
from ..rows import now as _now


def named_key(value: str) -> str:
    """How a provision's name is compared, wherever it is typed or stored.

    Case- and space-insensitive, because the stored citation is typeset
    ("art. 505¹") and a typed or quoted one will not be; and a trailing full
    stop is dropped, because an act prints "Art. 16." and whoever copies from
    the PDF brings the stop along, while no stored citation or path ends in
    one.  One function rather than one rule written twice: `node_named` and
    `evidence.name_index` both match names this way, and two copies of
    a normalisation drift the moment one of them learns something.
    """
    return " ".join(value.split()).rstrip(".").casefold()


class VersionQueries:
    conn: Conn

    # ------------------------------------------------------- node identity

    def _reserve_ids(self, table: str, count: int) -> list[int]:
        """`count` ids from the table's own sequence, in increasing order.

        The importer states its ids (a unit's children need their parent's
        before either is written), and it used to take them as one past the
        largest in the table - safe only while one writer at a time was
        guaranteed.  A sequence hands each caller its own, and, being the
        sequence the column's default draws on, stays ahead of every id stated
        this way, so a row inserted without one cannot collide with them.
        """
        rows = self.conn.execute(
            "SELECT nextval(pg_get_serial_sequence(%s, 'id')) "
            "FROM generate_series(1, %s)", (table, count)).fetchall()
        return [int(row[0]) for row in rows]

    def mint_nodes(self, act_id: int, count: int) -> list[int]:
        """Fresh identities for `count` provisions of an act."""
        now = _now()
        ids = self._reserve_ids("act_nodes", count)
        self.conn.executemany(
            "INSERT INTO act_nodes (id, act_id, created_at) VALUES (%s, %s, %s)",
            [(node_id, act_id, now) for node_id in ids],
        )
        return ids

    def set_node_ids(self, assignments: Mapping[int, int]) -> None:
        """Attach identities to stored units - `unit row id -> node id`."""
        self.conn.executemany(
            "UPDATE units SET node_id = %s WHERE id = %s",
            [(node_id, unit_id) for unit_id, node_id in assignments.items()],
        )
        self.refresh_node_uids(assignments.values())

    def record_node_provenance(
        self, node_id: int, derived_from: int | None, note: str = ""
    ) -> None:
        """Where a new provision's wording came from, when it came from one."""
        self.conn.execute(
            "UPDATE act_nodes SET derived_from = %s, note = %s WHERE id = %s",
            (derived_from, note or None, node_id),
        )

    def node_provenance(self, node_id: int) -> Row | None:
        return self.conn.execute(
            "SELECT * FROM act_nodes WHERE id = %s", (node_id,)
        ).fetchone()

    def unit_by_node(self, text_id: int, node_id: int) -> Row | None:
        return self.conn.execute(
            "SELECT * FROM units WHERE text_id = %s AND node_id = %s", (text_id, node_id)
        ).fetchone()

    def text_stamp(self, text_id: int) -> str | None:
        """The date printed in a stored file's footer, where it prints one.

        Not the same fact as `valid_from`, and the difference is the whole
        point: a tekst ujednolicony is generated on demand and stamped with the
        day it was produced, which can be a year after the date it is filed
        under - and it then already carries changes later than that date.  A
        version rebuilt and checked against it is being checked against a moving
        target, and a reader comparing two wordings has to be told so.
        """
        row = self.conn.execute(
            """SELECT text FROM source_lines
                WHERE text_id = %s AND role = 'running_head'
                  AND text ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
                ORDER BY ordinal DESC LIMIT 1""",
            (text_id,),
        ).fetchone()
        return row[0] if row is not None else None

    def insert_footnotes(self, act_id: int, text_id: int, footnotes: Iterable) -> None:
        self.conn.executemany(
            "INSERT INTO footnotes (act_id, text_id, number, text, page) "
            "VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT (text_id, number) DO UPDATE SET "
            "act_id = excluded.act_id, text = excluded.text, page = excluded.page",
            [(act_id, text_id, f.number, f.text, f.page) for f in footnotes],
        )

    def insert_margin_notes(self, act_id: int, text_id: int, notes: Sequence[str]) -> None:
        """Store the notes, each read into fields (N4) and tied to its provision.

        The link is by the citation the note itself names; where a provision is
        printed in two wordings both carry that citation and the note is tied to
        the first, the one in force.
        """
        from ..margin import read_notes

        by_citation: dict[str, int] = {}
        for row in self.conn.execute(
                "SELECT id, citation FROM units WHERE text_id = %s ORDER BY seq", (text_id,)):
            by_citation.setdefault(row["citation"], row["id"])
        rows = []
        for i, (text, reading) in enumerate(zip(notes, read_notes(notes)), start=1):
            rows.append((act_id, text_id, i, text, reading.kind, reading.change or None,
                         reading.target or None, reading.effective_date or None,
                         reading.amending_eli or None, by_citation.get(reading.target)))
        self.conn.executemany(
            "INSERT INTO margin_notes (act_id, text_id, ordinal, text, kind, change, target, "
            "effective_date, amending_eli, unit_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            rows,
        )

    # ------------------------------------------------------------ provenance

    def replace_source_lines(self, act_id: int, text_id: int, lines: Sequence) -> None:
        """Record every PDF line and the unit it fed."""
        self.conn.execute("DELETE FROM source_lines WHERE text_id = %s", (text_id,))
        self.conn.executemany(
            """INSERT INTO source_lines
               (act_id, text_id, ordinal, page, kind, text, unit_id, role,
                opened_ids, intended_unit_id, bbox_x0, bbox_y0, bbox_x1, bbox_y1,
                note_number, refused_because, set_aside_by)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            [
                (act_id, text_id, ln.ordinal, ln.page, ln.kind, ln.text, ln.unit_id,
                 ln.role, json.dumps(list(ln.opened_ids)), ln.intended_unit_id,
                 ln.x0, ln.y0, ln.x1, ln.y1, ln.note_number,
                 getattr(ln, "refused_because", "") or None,
                 getattr(ln, "set_aside_by", "") or None)
                for ln in lines
            ],
        )

    def get_source_lines(self, text_id: int) -> list[Row]:
        return self.conn.execute(
            "SELECT * FROM source_lines WHERE text_id = %s ORDER BY ordinal", (text_id,)
        ).fetchall()

    def get_source_lines_for_units(self, unit_ids: Sequence[int]) -> list[Row]:
        if not unit_ids:
            return []
        marks = ", ".join(["%s"] * len(unit_ids))
        return self.conn.execute(
            f"SELECT * FROM source_lines WHERE unit_id IN ({marks}) ORDER BY ordinal",
            list(unit_ids),
        ).fetchall()

    def get_source_lines_in_spans(
        self, text_id: int, spans: Sequence[tuple[int, int]],
    ) -> list[Row]:
        """Every stored line inside any of these ordinal ranges, in file order.

        The one query that can show a line which reached no unit at all - the
        dropped `Oddział 2` whose title was glued onto the article before it -
        because it selects by position in the file rather than by the unit a
        line was filed under, which is exactly what a mis-filed line lies about.

        Unlike `get_source_lines_for_units` this filters on `text_id`: unit ids
        are per-version, so selecting by them alone is only accidentally right.
        """
        if not spans:
            return []
        merged: list[list[int]] = []
        for first, last in sorted((min(a, b), max(a, b)) for a, b in spans):
            # Adjacent as well as overlapping: twenty-five cards on one article
            # ask for one range, not twenty-five.
            if merged and first <= merged[-1][1] + 1:
                merged[-1][1] = max(merged[-1][1], last)
            else:
                merged.append([first, last])

        rows: dict[int, Row] = {}
        # Two bound parameters per span, plus the text - kept well inside
        # SQLite's default limit of 999.
        for i in range(0, len(merged), 200):
            chunk = merged[i:i + 200]
            where = " OR ".join(["ordinal BETWEEN %s AND %s"] * len(chunk))
            params: list[Any] = [text_id]
            for first, last in chunk:
                params += [first, last]
            for row in self.conn.execute(
                f"SELECT * FROM source_lines WHERE text_id = %s AND ({where})"
                " ORDER BY ordinal", params,
            ):
                rows[row["id"]] = row
        return sorted(rows.values(), key=lambda r: r["ordinal"])

    # ------------------------------------------------------- identity links

    def replace_version_links(
        self, act_id: int, text_id: int, against_text_id: int | None,
        records: Sequence[Mapping[str, Any]],
    ) -> None:
        """Store every pairing the identity matcher proposed for this version.

        Rewritten on every reconciliation - a fresh import, or a repair by
        `reidentify` - like `import_diffs`.  Every pairing is stored, additions
        and removals included, so a version with no rows here reads as *not
        yet reconciled*, never as reconciled cleanly.  Also stamps
        `identified_against`, which is what the `chain` check compares against
        the version's actual current predecessor.
        """
        now = _now()
        self.conn.execute("DELETE FROM version_links WHERE text_id = %s", (text_id,))
        self.conn.executemany(
            """INSERT INTO version_links
               (act_id, text_id, against_text_id, ordinal, earlier_unit_id,
                later_unit_id, node_id, how, score, confident, earlier_citation,
                later_citation, earlier_text, later_text, fingerprint, note)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            [
                (act_id, text_id, against_text_id, i,
                 r.get("earlier_unit_id"), r.get("later_unit_id"), r.get("node_id"),
                 r["how"], r["score"], 1 if r["confident"] else 0,
                 r.get("earlier_citation"), r.get("later_citation"),
                 r.get("earlier_text"), r.get("later_text"),
                 r["fingerprint"], r.get("note"))
                for i, r in enumerate(records, start=1)
            ],
        )
        self.conn.execute(
            "UPDATE act_texts SET identified_against = %s, identified_at = %s, "
            "identity_version = %s WHERE id = %s",
            (against_text_id, now, IDENTITY_VERSION, text_id),
        )

    #: Filters the identity-link list offers, kept beside the count query so
    #: the two cannot drift apart.
    _LINK_FILTERS = {
        "do-potwierdzenia": "l.confident = 0 AND a.id IS NULL",
        "nieprzejrzane": "a.id IS NULL",
        # What the matcher settled itself (K22.3): shown, never hidden, so a
        # person can look at the rule - the "Wyjaśnione" side of this queue.
        "pewne": "l.confident = 1 AND l.note LIKE 'pewne: %%'",
    }

    def _link_where(self, text_id: int, stan: str | None) -> tuple[str, list[Any]]:
        where = ["l.text_id = %s", "l.later_unit_id IS NOT NULL"]
        params: list[Any] = [text_id]
        clause = self._LINK_FILTERS.get(stan or "")
        if clause:
            where.append(clause)
        return " AND ".join(where), params

    def version_link(self, act_id: int, fingerprint: str) -> Row | None:
        """One pairing, by the fingerprint a verdict was recorded against.

        The fingerprint is what survives a re-import (see `_fingerprint`), so
        it is what a review form carries rather than a row id.  Returns the two
        texts the pairing spans, which is what re-running identity assignment
        for it needs.
        """
        return self.conn.execute(
            "SELECT text_id, against_text_id FROM version_links "
            "WHERE act_id = %s AND fingerprint = %s LIMIT 1",
            (act_id, fingerprint),
        ).fetchone()

    def get_version_links(
        self, text_id: int, stan: str | None = None,
        limit: int | None = None, offset: int = 0,
    ) -> list[Row]:
        """Pairings with their verdict joined in, one page at a time."""
        where, params = self._link_where(text_id, stan)
        sql = f"""SELECT l.*, a.verdict, a.node_id AS approved_node_id,
                         a.approved_at, a.note AS approval_note
                    FROM version_links l
                    LEFT JOIN link_approvals a
                           ON a.act_id = l.act_id AND a.fingerprint = l.fingerprint
                   WHERE {where}
                   ORDER BY l.ordinal"""
        if limit is not None:
            sql += " LIMIT %s OFFSET %s"
            params = params + [limit, offset]
        return self.conn.execute(sql, params).fetchall()

    def count_version_links(self, text_id: int, stan: str | None = None) -> int:
        where, params = self._link_where(text_id, stan)
        sql = f"""SELECT COUNT(*) FROM version_links l
                    LEFT JOIN link_approvals a
                           ON a.act_id = l.act_id AND a.fingerprint = l.fingerprint
                   WHERE {where}"""
        return self.conn.execute(sql, params).fetchone()[0]

    def link_summary(self, text_id: int) -> list[Row]:
        """How many pairings of each kind, and how many still unconfirmed."""
        return self.conn.execute(
            """SELECT l.how,
                      COUNT(*) AS total,
                      SUM(CASE WHEN l.confident = 0 AND a.id IS NULL
                               THEN 1 ELSE 0 END) AS pending
                 FROM version_links l
                 LEFT JOIN link_approvals a
                        ON a.act_id = l.act_id AND a.fingerprint = l.fingerprint
                WHERE l.text_id = %s AND l.later_unit_id IS NOT NULL
                GROUP BY l.how
                ORDER BY pending DESC, total DESC""",
            (text_id,),
        ).fetchall()

    def approved_links(self, act_id: int) -> dict[str, Row]:
        """Every verdict this act's reviewer has recorded, by fingerprint.

        Keyed on the fingerprint rather than a row id, so a verdict given once
        outlives the re-import and re-reconciliation that renumbers every
        pairing.
        """
        return {
            row["fingerprint"]: row
            for row in self.conn.execute(
                "SELECT * FROM link_approvals WHERE act_id = %s", (act_id,)
            )
        }

    def resolve_link(
        self, act_id: int, fingerprint: str, verdict: str,
        node_id: int | None = None, note: str | None = None,
    ) -> None:
        """Record a person's judgement on one identity pairing."""
        self.conn.execute(
            """INSERT INTO link_approvals (act_id, fingerprint, verdict, node_id, approved_at, note)
               VALUES (%s, %s, %s, %s, %s, %s)
               ON CONFLICT(act_id, fingerprint) DO UPDATE SET
                   verdict = excluded.verdict, node_id = excluded.node_id,
                   approved_at = excluded.approved_at, note = excluded.note""",
            (act_id, fingerprint, verdict, node_id, _now(), note),
        )
        # `node_id` is this database's own number and means nothing elsewhere,
        # so the event says only the verdict; the node follows the pairing.
        self.record_event("link.verdict", act_id, fingerprint, {"verdict": verdict, "note": note})

    def unresolve_link(self, act_id: int, fingerprint: str) -> None:
        self.conn.execute(
            "DELETE FROM link_approvals WHERE act_id = %s AND fingerprint = %s",
            (act_id, fingerprint),
        )
        self.record_event("link.unresolve", act_id, fingerprint)
        self.conn.commit()

    def units_with_unconfirmed_identity(self, text_id: int) -> dict[int, int]:
        """Unit id -> number of unconfirmed identity pairings naming it."""
        rows = self.conn.execute(
            """SELECT l.later_unit_id AS unit_id, COUNT(*) AS pending
                 FROM version_links l
                 LEFT JOIN link_approvals a
                        ON a.act_id = l.act_id AND a.fingerprint = l.fingerprint
                WHERE l.text_id = %s AND l.confident = 0 AND a.id IS NULL
                      AND l.later_unit_id IS NOT NULL
                GROUP BY l.later_unit_id""",
            (text_id,),
        ).fetchall()
        return {r["unit_id"]: r["pending"] for r in rows}

    def find_source_lines(self, text_id: int, words: str, *,
                          limit: int = 30) -> list[Row]:
        """The lines of one version whose text holds these words, in file order.

        How the correction editor is reached without a finding to start from:
        a reviewer who has the PDF open beside it types what they are looking
        at.  Whitespace is collapsed on both sides, since a typed phrase and a
        PDF line rarely agree on spacing, and the match is case-insensitive -
        the Polish letters are folded in Python, over the rows `strpos` has
        already narrowed down (the server's `lower` does fold them, so the
        fallback below is for a database whose locale does not).
        """
        wanted = " ".join((words or "").split()).casefold()
        if not wanted:
            return []
        # A cheap first cut on the rarest-looking word, then the exact test.
        probe = max(wanted.split(), key=len)
        rows = self.conn.execute(
            """SELECT * FROM source_lines
                WHERE text_id = %s AND strpos(lower(text), %s) > 0
                ORDER BY ordinal""",
            (text_id, probe.lower()),
        ).fetchall()
        if not rows:
            # `lower` leaves "Ż" as it is, so a probe carrying a folded Polish
            # capital finds nothing; every line is then the candidate set.
            rows = self.conn.execute(
                "SELECT * FROM source_lines WHERE text_id = %s ORDER BY ordinal",
                (text_id,),
            ).fetchall()
        out = []
        for row in rows:
            if wanted in " ".join((row["text"] or "").split()).casefold():
                out.append(row)
                if len(out) >= limit:
                    break
        return out

    def node_named(self, text_id: int, value: str) -> Row | None:
        """The provision a person named, in one version, by path or citation.

        The identity queue's "Popraw" asks which provision a later unit really
        continues, and the answer is a row in `act_nodes` - a number nothing in
        the interface ever shows.  So the field takes what a lawyer would
        actually write (`art. 16 ust. 1 pkt 19f`) or what a URL would carry
        (`art_16/ust_1/pkt_19f`), and this turns either into the node behind it.
        Matched case- and space-insensitively on the citation, because the
        stored form is typeset ("art. 505¹") and a typed one will not be.
        A trailing full stop is dropped too: an act prints "Art. 16." and a
        reviewer copying from the PDF brings the stop along, while no stored
        citation or path ends in one.

        One provision at a time, and a full scan of the version each time it is
        asked.  A caller with a page of names to resolve wants `named_key` and
        one map of its own - see `evidence.name_index`.
        """
        wanted = named_key(value)
        if not wanted:
            return None
        rows = self.conn.execute(
            "SELECT id, path, citation, node_id FROM units WHERE text_id = %s",
            (text_id,),
        ).fetchall()
        for row in rows:
            if named_key(row["path"] or "") == wanted:
                return row
        for row in rows:
            if named_key(row["citation"] or "") == wanted:
                return row
        return None

    #: The order a person works through a version's pairings in.
    _LINK_ORDER = "ORDER BY l.ordinal"

    def first_open_link(self, text_id: int) -> str | None:
        """The fingerprint of the first pairing nobody has confirmed."""
        row = self.conn.execute(
            f"""SELECT l.fingerprint FROM version_links l
                 LEFT JOIN link_approvals a
                        ON a.act_id = l.act_id AND a.fingerprint = l.fingerprint
                WHERE l.text_id = %s AND l.confident = 0 AND a.id IS NULL
                      AND l.later_unit_id IS NOT NULL
                {self._LINK_ORDER} LIMIT 1""",
            (text_id,),
        ).fetchone()
        return row["fingerprint"] if row else None
