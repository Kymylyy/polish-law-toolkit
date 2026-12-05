"""The register of what the source has published as an act's tekst ujednolicony.

Three tables (`0002_publikacje_u`): one row per distinct PDF, the unbroken
stretches during which the source served it, and a log of every look.  The
decisions - is this PDF new, unchanged, or an old one come back - are
`polish_law_toolkit.modules.unified.registry`'s; this is only what it reads and writes.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

from polish_law_toolkit.db._row import Row
from polish_law_toolkit.db.conn import Conn

from polish_law_toolkit.rows import now as _now
from polish_law_toolkit.kinds import UNIFIED_ARCHIVE_KIND


class UnifiedQueries:
    conn: Conn

    #: The inventory of current texts, read from this module's
    #: `queries/unified_inventory.sql` at import time - the same arrangement
    #: as the core's act summary.
    _UNIFIED_SQL = (Path(__file__).resolve().parent / "queries"
                    / "unified_inventory.sql").read_text(encoding="utf-8")

    def list_unified_texts(self, query: str | None = None, *,
                           favorites_only: bool = False) -> list[Row]:
        """Every act beside its tekst ujednolicony, in one statement.

        Deliberately not a variant of `list_acts`: its `checks_total` and
        `checks_failed` count every check of every rendition the act holds,
        which for an act carrying a hundred and forty-eight derived versions
        is a figure about the act's whole history rather than about its
        current text.  Here the counters are per `text_id`.

        The same filter as `list_acts`, so the search box on one page means
        what it means on the other.
        """
        sql = self._UNIFIED_SQL
        params: list[Any] = []
        clauses: list[str] = []
        if query:
            clauses.append("(a.title ILIKE %s OR a.display_address ILIKE %s OR a.eli ILIKE %s)")
            params += [f"%{query}%"] * 3
        if favorites_only:
            clauses.append("EXISTS (SELECT 1 FROM unified_favorites f WHERE f.eli = a.eli)")
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY favorite DESC, a.year DESC, a.position DESC"
        return self.conn.execute(sql, params).fetchall()

    def count_outdated_unified_texts(self, parser_version: str, *,
                                     favorites_only: bool = False) -> int:
        """How many acts hold a tekst ujednolicony read by a parser other than `parser_version`.

        The number `jobs.reparse_candidates` would return as the length of its
        first list, in one statement rather than in two queries per act.  The
        front page of the area shows it twice (favorites and all) on every
        load, and counting it by fetching every act and every text turned a
        page of a few hundred acts into a thousand round trips.  The text is
        the one `unified_text` picks (the newest parsed `U` that no placement
        has claimed), and one with no stamp counts as outdated, as there.
        """
        sql = """SELECT COUNT(*) FROM (
                     SELECT DISTINCT ON (t.act_id) t.act_id, t.parser_version
                       FROM act_texts t
                      WHERE t.kind IS NULL AND t.text_type = 'U'
                      ORDER BY t.act_id, t.parsed_at DESC NULLS LAST) u
                  JOIN acts a ON a.id = u.act_id
                 WHERE u.parser_version IS DISTINCT FROM %s"""
        if favorites_only:
            sql += " AND EXISTS (SELECT 1 FROM unified_favorites f WHERE f.eli = a.eli)"
        return int(self.conn.execute(sql, (parser_version,)).fetchone()[0])

    # ------------------------------------------------------------ publications

    def unified_publications(self, act_id: int) -> list[Row]:
        """Every PDF the source has served for this act, oldest first."""
        return self.conn.execute(
            "SELECT * FROM unified_publications WHERE act_id = %s ORDER BY ordinal",
            (act_id,)).fetchall()

    def unified_publication(self, act_id: int, ordinal: int) -> Row | None:
        return self.conn.execute(
            "SELECT * FROM unified_publications WHERE act_id = %s AND ordinal = %s",
            (act_id, ordinal)).fetchone()

    def unified_publication_by_digest(self, act_id: int, digest: str) -> Row | None:
        return self.conn.execute(
            "SELECT * FROM unified_publications WHERE act_id = %s AND sha256 = %s",
            (act_id, digest)).fetchone()

    def add_unified_publication(
        self, act_id: int, *, sha256: str, byte_size: int | None, file_name: str | None,
        source_url: str | None, archive_path: str | None, eli_change_date: str | None,
        seen_at: str, estimated: bool = False, text_id: int | None = None,
    ) -> int:
        """A new numbered publication, with its first period opened.

        The number is the next free one for the act, taken inside the insert so
        two checks of the same act cannot both be "version 2".
        """
        row = self.conn.execute(
            """INSERT INTO unified_publications
               (act_id, ordinal, sha256, byte_size, file_name, source_url, archive_path,
                eli_change_date, first_seen_at, last_seen_at, seen_estimated, text_id)
               VALUES (%s, (SELECT COALESCE(MAX(ordinal), 0) + 1
                              FROM unified_publications WHERE act_id = %s),
                       %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               RETURNING id""",
            (act_id, act_id, sha256, byte_size, file_name, source_url, archive_path,
             eli_change_date, seen_at, seen_at, 1 if estimated else 0, text_id),
        ).fetchone()
        publication_id = int(row[0])
        self.open_unified_sighting(publication_id, act_id, seen_at)
        return publication_id

    def set_unified_archive_path(self, publication_id: int, path: str) -> None:
        self.conn.execute(
            "UPDATE unified_publications SET archive_path = %s WHERE id = %s",
            (path, publication_id))

    # ---------------------------------------------------------------- sightings

    def last_unified_sighting(self, act_id: int) -> Row | None:
        """The most recent period, with the publication it belongs to."""
        return self.conn.execute(
            """SELECT s.*, p.ordinal, p.sha256 FROM unified_sightings s
                 JOIN unified_publications p ON p.id = s.publication_id
                WHERE s.act_id = %s ORDER BY s.to_at DESC, s.id DESC LIMIT 1""",
            (act_id,)).fetchone()

    def open_unified_sighting(self, publication_id: int, act_id: int, at: str) -> None:
        self.conn.execute(
            "INSERT INTO unified_sightings (publication_id, act_id, from_at, to_at) "
            "VALUES (%s, %s, %s, %s)", (publication_id, act_id, at, at))
        self.conn.execute(
            "UPDATE unified_publications SET last_seen_at = %s WHERE id = %s",
            (at, publication_id))

    def extend_unified_sighting(self, sighting_id: int, publication_id: int, at: str) -> None:
        self.conn.execute(
            "UPDATE unified_sightings SET to_at = %s, checks = checks + 1 WHERE id = %s",
            (at, sighting_id))
        self.conn.execute(
            "UPDATE unified_publications SET last_seen_at = %s WHERE id = %s",
            (at, publication_id))

    def unified_sightings(self, act_id: int) -> list[Row]:
        return self.conn.execute(
            """SELECT s.*, p.ordinal FROM unified_sightings s
                 JOIN unified_publications p ON p.id = s.publication_id
                WHERE s.act_id = %s ORDER BY s.from_at, s.id""",
            (act_id,)).fetchall()

    # ------------------------------------------------------------------- checks

    def record_unified_check(
        self, act_id: int, outcome: str, *, run_id: int | None = None,
        publication_id: int | None = None, eli_change_date: str | None = None,
        error: str | None = None, checked_at: str | None = None,
    ) -> None:
        self.conn.execute(
            """INSERT INTO unified_checks
               (act_id, run_id, checked_at, outcome, publication_id, eli_change_date, error)
               VALUES (%s, %s, %s, %s, %s, %s, %s)""",
            (act_id, run_id, checked_at or _now(), outcome, publication_id,
             eli_change_date, error))

    def last_unified_check(self, act_id: int) -> Row | None:
        return self.conn.execute(
            "SELECT * FROM unified_checks WHERE act_id = %s "
            "ORDER BY checked_at DESC, id DESC LIMIT 1", (act_id,)).fetchone()

    def unified_checks(self, act_id: int, limit: int = 50) -> list[Row]:
        return self.conn.execute(
            "SELECT * FROM unified_checks WHERE act_id = %s "
            "ORDER BY checked_at DESC, id DESC LIMIT %s", (act_id, limit)).fetchall()

    def last_finished_unified_run(self) -> Row | None:
        """The newest whole-library check that ended, however it ended.

        What the schedule compares against.  Counts `error` as well as `ok`: a
        sweep that failed on one act was still a sweep, and retrying the whole
        library every ten minutes because one address is down would be the
        failure the interval exists to prevent.  A sweep a person stopped
        counts too, or the schedule started a new one within ten minutes of
        the stop (which is how somebody short of memory stopped it).  One cut
        short by a restart does not: it never finished, and the interval
        should not be waited out on its account.
        """
        return self.conn.execute(
            """SELECT * FROM import_runs
                WHERE job = 'sprawdz_ujednolicone'
                  AND status IN ('ok', 'error', 'stopped')
                  AND NOT (status = 'error' AND COALESCE(error, '') LIKE 'Przerwano%%')
                  AND finished_at IS NOT NULL
             ORDER BY finished_at DESC, id DESC LIMIT 1""").fetchone()

    # ---------------------------------------------------------------- favorites

    def unified_favorites(self) -> list[Row]:
        """Every favorite act, by address; the act may not be in the database yet."""
        return self.conn.execute(
            "SELECT * FROM unified_favorites ORDER BY eli").fetchall()

    def unified_favorite_set(self) -> set[str]:
        return {row["eli"] for row in self.conn.execute(
            "SELECT eli FROM unified_favorites").fetchall()}

    def is_unified_favorite(self, eli: str) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM unified_favorites WHERE eli = %s", (eli,)).fetchone() is not None

    def add_unified_favorite(self, eli: str, source: str = "reczne") -> bool:
        """Mark an act; `False` when it already was (its `source` is left as it was)."""
        cursor = self.conn.execute(
            "INSERT INTO unified_favorites (eli, added_at, source) VALUES (%s, %s, %s) "
            "ON CONFLICT (eli) DO NOTHING", (eli, _now(), source))
        return cursor.rowcount > 0

    def saved_views(self) -> list:
        """The saved views of the list of acts, in the order they were saved."""
        return self.conn.execute(
            "SELECT id, name, address FROM unified_views ORDER BY position, id").fetchall()

    def save_view(self, name: str, address: str) -> int:
        """Keep a view of the list under a name; the address is the whole of its state."""
        row = self.conn.execute(
            "INSERT INTO unified_views (name, address, position, created_at) "
            "VALUES (%s, %s, (SELECT COALESCE(MAX(position), 0) + 1 FROM unified_views), %s) "
            "RETURNING id", (name, address, _now())).fetchone()
        return int(row[0])

    def remove_view(self, view_id: int) -> bool:
        return self.conn.execute("DELETE FROM unified_views WHERE id = %s", (view_id,)).rowcount > 0

    def remove_unified_favorite(self, eli: str) -> bool:
        cursor = self.conn.execute("DELETE FROM unified_favorites WHERE eli = %s", (eli,))
        return cursor.rowcount > 0

    def remove_unified_favorites_from(self, source: str) -> int:
        """Take back every favorite a given source marked, leaving the others."""
        cursor = self.conn.execute(
            "DELETE FROM unified_favorites WHERE source = %s", (source,))
        return cursor.rowcount

    def held_unified_elis(self) -> list[str]:
        """The addresses of the acts that hold a tekst ujednolicony now."""
        return [row["eli"] for row in self.conn.execute(
            """SELECT DISTINCT a.eli FROM acts a
                 JOIN act_texts t ON t.act_id = a.id
                WHERE t.kind IS NULL AND t.text_type = 'U'
                ORDER BY a.eli""").fetchall()]

    def favorite_all_held_unified(self, source: str) -> int:
        """Mark every act that holds a tekst ujednolicony; return how many were new."""
        added = 0
        for eli in self.held_unified_elis():
            if self.add_unified_favorite(eli, source):
                added += 1
        return added

    # -------------------------------------------------------------------- reads

    def pending_unified_reads(self, act_ids: Sequence[int] | None = None) -> list[Row]:
        """Publications that were archived but are not what the act now shows.

        Two cases: never read (`text_id` null), and read once and since put
        aside when a newer one arrived, while the source has gone back to it
        (it is the latest period's publication but its row is archived).
        """
        sql = """SELECT p.*, a.eli FROM unified_publications p
                    JOIN acts a ON a.id = p.act_id
                   WHERE p.archive_path IS NOT NULL
                     AND (p.text_id IS NULL
                          OR (p.id = (SELECT s.publication_id FROM unified_sightings s
                                       WHERE s.act_id = p.act_id
                                    ORDER BY s.to_at DESC, s.id DESC LIMIT 1)
                              AND EXISTS (SELECT 1 FROM act_texts t
                                           WHERE t.id = p.text_id AND t.kind = %s)))"""
        params: list = [UNIFIED_ARCHIVE_KIND]
        if act_ids is not None:
            if not act_ids:
                return []
            sql += " AND p.act_id IN (" + ",".join(["%s"] * len(act_ids)) + ")"
            params.extend(act_ids)
        return self.conn.execute(sql + " ORDER BY p.act_id, p.ordinal", params).fetchall()

    def link_unified_publication(self, publication_id: int, text_id: int | None, *,
                                 error: str | None = None) -> None:
        self.conn.execute(
            "UPDATE unified_publications SET text_id = %s, read_error = %s, "
            "read_attempted_at = %s WHERE id = %s",
            (text_id, error, _now(), publication_id))

    def archive_unified_row(self, text_id: int) -> None:
        self.conn.execute(
            "UPDATE act_texts SET kind = %s, is_primary = 0 WHERE id = %s",
            (UNIFIED_ARCHIVE_KIND, text_id))

    def restore_unified_row(self, text_id: int) -> None:
        self.conn.execute(
            "UPDATE act_texts SET kind = NULL WHERE id = %s", (text_id,))
