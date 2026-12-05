"""What the bulk fetching reads and writes: the catalog, the queue, the usage, the state.

Plain SQL over `db.conn`, as everywhere.  Times are stored as UTC ISO strings to
the second (`rows.now`), which sort as text; a caller compares them with strings
made the same way.
"""

from __future__ import annotations

from typing import Any, Iterable, Sequence

from polish_law_toolkit.db._row import Row
from polish_law_toolkit.db.conn import Conn
from polish_law_toolkit.rows import now as _now


class HarvestQueries:
    conn: Conn

    # ------------------------------------------------------------------ state

    def harvest_get(self, key: str, default: str | None = None) -> str | None:
        row = self.conn.execute(
            "SELECT value FROM harvest_state WHERE key = %s", (key,)).fetchone()
        return row["value"] if row else default

    def harvest_set(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO harvest_state (key, value, updated_at) VALUES (%s, %s, %s) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, "
            "updated_at = EXCLUDED.updated_at", (key, value, _now()))

    def harvest_del(self, key: str) -> None:
        self.conn.execute("DELETE FROM harvest_state WHERE key = %s", (key,))

    # ---------------------------------------------------------------- catalog

    def upsert_catalog_entry(self, entry: dict[str, Any], wave: int | None,
                             provider: str | None) -> bool:
        """Record what the listing says of one act; `True` when it was not known before."""
        now = _now()
        cursor = self.conn.execute(
            """INSERT INTO harvest_catalog
                   (eli, publisher, year, position, title, act_type, status, change_date,
                    announcement_date, wave, provider, discovered_at, seen_at)
               VALUES (%(eli)s, %(publisher)s, %(year)s, %(position)s, %(title)s,
                       %(act_type)s, %(status)s, %(change_date)s, %(announcement_date)s,
                       %(wave)s, %(provider)s, %(now)s, %(now)s)
               ON CONFLICT (eli) DO UPDATE SET
                   title = EXCLUDED.title, act_type = EXCLUDED.act_type,
                   status = EXCLUDED.status, change_date = EXCLUDED.change_date,
                   announcement_date = EXCLUDED.announcement_date,
                   wave = EXCLUDED.wave, provider = EXCLUDED.provider,
                   seen_at = EXCLUDED.seen_at
               RETURNING (xmax = 0) AS inserted""",
            {**entry, "wave": wave, "provider": provider, "now": now})
        return bool(cursor.fetchone()["inserted"])

    def catalog_entry(self, eli: str) -> Row | None:
        return self.conn.execute(
            "SELECT * FROM harvest_catalog WHERE eli = %s", (eli,)).fetchone()

    def catalog_entries(self, max_wave: int) -> list[Row]:
        """The acts some provider wants, up to a wave, in the order they should be fetched."""
        return self.conn.execute(
            "SELECT * FROM harvest_catalog WHERE wave IS NOT NULL AND wave <= %s "
            "ORDER BY wave, year DESC, position DESC", (max_wave,)).fetchall()

    def catalog_wave_counts(self) -> dict[int, int]:
        return {int(r["wave"]): int(r["n"]) for r in self.conn.execute(
            "SELECT wave, COUNT(*) AS n FROM harvest_catalog WHERE wave IS NOT NULL "
            "GROUP BY wave ORDER BY wave").fetchall()}

    def catalog_size(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) FROM harvest_catalog").fetchone()[0])

    # ------------------------------------------------------------------ queue

    def enqueue(self, eli: str, provider: str, kind: str, priority: int, *,
                source: str = "plan", next_try_at: str | None = None) -> None:
        """Put an act in the queue, or settle which of the two kinds of work it now needs.

        One row per act.  The planner is the authority on an act's kind and
        priority, except that what a person asked for keeps the priority they
        gave it until the work is done (`finish_queue_row` hands it back).
        `next_try_at` is where the act is first due; a row already there keeps
        its own - re-planning must not make every act due again.
        """
        now = _now()
        self.conn.execute(
            """INSERT INTO harvest_queue
                   (eli, provider, kind, priority, state, next_try_at, enqueued_at, source)
               VALUES (%s, %s, %s, %s, 'czeka', %s, %s, %s)
               ON CONFLICT (eli) DO UPDATE SET
                   provider = EXCLUDED.provider, kind = EXCLUDED.kind,
                   priority = CASE WHEN harvest_queue.source = 'osoba'
                                   THEN LEAST(harvest_queue.priority, EXCLUDED.priority)
                                   ELSE EXCLUDED.priority END""",
            (eli, provider, kind, priority, next_try_at or now, now, source))

    def request_now(self, eli: str, provider: str, kind: str) -> None:
        """A person asked for this act: priority 1, due at once, whatever it was waiting for."""
        now = _now()
        self.conn.execute(
            """INSERT INTO harvest_queue
                   (eli, provider, kind, priority, state, next_try_at, enqueued_at, source)
               VALUES (%s, %s, %s, 1, 'czeka', %s, %s, 'osoba')
               ON CONFLICT (eli) DO UPDATE SET
                   kind = EXCLUDED.kind, provider = EXCLUDED.provider,
                   priority = LEAST(harvest_queue.priority, 1), state = 'czeka',
                   attempts = 0, next_try_at = EXCLUDED.next_try_at, source = 'osoba'""",
            (eli, provider, kind, now, now))

    def queue_row(self, eli: str) -> Row | None:
        return self.conn.execute(
            "SELECT * FROM harvest_queue WHERE eli = %s", (eli,)).fetchone()

    def due_queue(self, now: str, limit: int) -> list[Row]:
        return self.conn.execute(
            "SELECT * FROM harvest_queue WHERE state = 'czeka' AND next_try_at <= %s "
            "ORDER BY priority, next_try_at, eli LIMIT %s", (now, limit)).fetchall()

    def queue_counts(self, now: str) -> dict[str, int]:
        row = self.conn.execute(
            """SELECT COUNT(*) AS total,
                      COUNT(*) FILTER (WHERE state = 'czeka' AND next_try_at <= %s) AS due,
                      COUNT(*) FILTER (WHERE state = 'czeka' AND next_try_at <= %s
                                         AND kind = 'pobierz') AS due_fetch,
                      COUNT(*) FILTER (WHERE state = 'czeka' AND next_try_at <= %s
                                         AND priority = 0) AS due_favorites,
                      COUNT(*) FILTER (WHERE state = 'wstrzymany') AS held,
                      COUNT(*) FILTER (WHERE kind = 'sprawdz') AS checking,
                      COUNT(*) FILTER (WHERE kind = 'pobierz') AS fetching,
                      MIN(next_try_at) FILTER (WHERE state = 'czeka'
                                                 AND next_try_at <= %s) AS oldest_due
                 FROM harvest_queue""", (now, now, now, now)).fetchone()
        return {key: row[key] for key in row.keys()}

    def finish_queue_row(self, eli: str, *, outcome: str, next_try_at: str,
                         kind: str, priority: int) -> None:
        """The work is done (or the source has nothing): back to the planner's hands."""
        self.conn.execute(
            """UPDATE harvest_queue SET state = 'czeka', attempts = 0, kind = %s,
                      priority = %s, next_try_at = %s, last_error = NULL,
                      last_done_at = %s, last_outcome = %s, source = 'plan'
                WHERE eli = %s""",
            (kind, priority, next_try_at, _now(), outcome, eli))

    def fail_queue_row(self, eli: str, error: str, next_try_at: str, give_up_after: int) -> str:
        """One more failure; the state the row is in now (`wstrzymany` after too many)."""
        row = self.conn.execute(
            """UPDATE harvest_queue SET attempts = attempts + 1, last_error = %s,
                      last_outcome = 'błąd', next_try_at = %s,
                      state = CASE WHEN attempts + 1 >= %s THEN 'wstrzymany' ELSE state END
                WHERE eli = %s RETURNING state""",
            (error[:1000], next_try_at, give_up_after, eli)).fetchone()
        return row["state"] if row else "czeka"

    def postpone_queue_row(self, eli: str, next_try_at: str) -> None:
        self.conn.execute(
            "UPDATE harvest_queue SET next_try_at = %s WHERE eli = %s", (next_try_at, eli))

    def resume_queue(self, eli: str | None = None) -> int:
        """Take wstrzymane rows back into the queue (one act, or all of them)."""
        sql = ("UPDATE harvest_queue SET state = 'czeka', attempts = 0, next_try_at = %s "
               "WHERE state = 'wstrzymany'")
        params: list[Any] = [_now()]
        if eli:
            sql += " AND eli = %s"
            params.append(eli)
        return self.conn.execute(sql, params).rowcount

    def queue_page(self, *, state: str | None = None, limit: int = 50) -> list[Row]:
        sql, params = "SELECT * FROM harvest_queue", []
        if state:
            sql += " WHERE state = %s"
            params.append(state)
        sql += " ORDER BY priority, next_try_at, eli LIMIT %s"
        params.append(limit)
        return self.conn.execute(sql, params).fetchall()

    def queue_outcome_counts(self) -> dict[str, int]:
        """How many acts last ended each way (`pobrano`, `bez zmian`, `błąd`...)."""
        return {r["outcome"]: int(r["n"]) for r in self.conn.execute(
            "SELECT COALESCE(last_outcome, 'jeszcze nie ruszano') AS outcome, COUNT(*) AS n "
            "FROM harvest_queue GROUP BY 1 ORDER BY n DESC").fetchall()}

    def queue_recent_done(self, limit: int = 30) -> list[Row]:
        """The acts worked on most recently, newest first: the log of the fetching."""
        return self.conn.execute(
            "SELECT eli, kind, last_outcome, last_done_at, last_error FROM harvest_queue "
            "WHERE last_done_at IS NOT NULL ORDER BY last_done_at DESC, eli LIMIT %s",
            (limit,)).fetchall()

    def queue_errors(self, limit: int | None = 20) -> list[Row]:
        """The acts whose last attempt failed, newest first (cleared when one succeeds).

        `None` for all of them - the full log page."""
        return self.conn.execute(
            "SELECT eli, kind, state, attempts, last_error, next_try_at FROM harvest_queue "
            "WHERE last_error IS NOT NULL ORDER BY next_try_at DESC, eli LIMIT %s",
            (limit,)).fetchall()

    def drop_queue_rows(self, elis: Iterable[str]) -> int:
        elis = list(elis)
        if not elis:
            return 0
        return self.conn.execute(
            "DELETE FROM harvest_queue WHERE eli = ANY(%s)", (elis,)).rowcount

    # ------------------------------------------------------------------ usage

    def add_usage(self, hour: str, requests: int, background: int, size: int,
                  throttled: int) -> None:
        self.conn.execute(
            """INSERT INTO harvest_usage (hour, requests, background_requests, bytes, throttled)
               VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT (hour) DO UPDATE SET
                   requests = harvest_usage.requests + EXCLUDED.requests,
                   background_requests = harvest_usage.background_requests
                                         + EXCLUDED.background_requests,
                   bytes = harvest_usage.bytes + EXCLUDED.bytes,
                   throttled = harvest_usage.throttled + EXCLUDED.throttled""",
            (hour, requests, background, size, throttled))

    def usage_since(self, first_hour: str) -> list[Row]:
        """The hourly rows from `first_hour` on, oldest first."""
        return self.conn.execute(
            "SELECT * FROM harvest_usage WHERE hour >= %s ORDER BY hour", (first_hour,)).fetchall()

    def queue_done_per_hour(self, first_hour: str) -> dict[str, int]:
        """Acts whose latest outcome fell in each UTC hour (`YYYY-MM-DDTHH`) from `first_hour` on.

        Only the latest outcome of an act is kept, so an act worked on twice
        counts in the later hour alone: this is what the queue holds, good for
        telling a quiet hour from a busy one, not a ledger.
        """
        rows = self.conn.execute(
            """SELECT substr(last_done_at, 1, 13) AS hour, COUNT(*) FROM harvest_queue
                WHERE last_done_at IS NOT NULL AND substr(last_done_at, 1, 13) >= %s
                GROUP BY 1""", (first_hour,)).fetchall()
        return {r[0]: int(r[1]) for r in rows}

    def usage_hour(self, hour: str) -> Row | None:
        return self.conn.execute(
            "SELECT * FROM harvest_usage WHERE hour = %s", (hour,)).fetchone()

    def forget_usage_before(self, hour: str) -> int:
        return self.conn.execute(
            "DELETE FROM harvest_usage WHERE hour < %s", (hour,)).rowcount

    # ------------------------------------------------------------------- runs

    def running_other_runs(self, job: str) -> int:
        """How many runs of other jobs are being worked on now (queued or running)."""
        return int(self.conn.execute(
            "SELECT COUNT(*) FROM import_runs WHERE status = 'running' "
            "AND COALESCE(job, '') <> %s", (job,)).fetchone()[0])
