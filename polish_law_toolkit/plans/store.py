"""The repetitions a person asked for, as rows of `schedule_plans`.

Part of `Database` (`db/__init__.py` says why it is a mixin).  One row per plan
at most: "repeat this one, in this rhythm, in this window".  The row holds the
request and the last start; the work itself stays with the module that owns it.
"""

from __future__ import annotations

from polish_law_toolkit.db._row import Row
from polish_law_toolkit.db.conn import Conn

from ..rows import now as _now


class PlanQueries:
    conn: Conn

    def repeats(self) -> list[Row]:
        return self.conn.execute("SELECT * FROM schedule_plans ORDER BY id").fetchall()

    def repeat_of(self, plan_key: str) -> Row | None:
        return self.conn.execute(
            "SELECT * FROM schedule_plans WHERE plan_key = %s", (plan_key,)).fetchone()

    def save_repeat(self, plan_key: str, rhythm: str, time_window: str, enabled: bool = True) -> None:
        """Create the repetition of a plan, or change its rhythm and window.

        A changed rhythm counts from now: `created_at` moves and the last start
        is forgotten, so "co 6 godzin" typed at noon is not due at 12:01
        because the last start was yesterday.  The same rhythm saved again -
        the form sent to change only the window of hours - keeps both: the
        start that was due in a minute stays due in a minute, and the page
        still says when the plan last ran.
        """
        with self.conn:
            self.conn.execute(
                "INSERT INTO schedule_plans (plan_key, enabled, rhythm, time_window, created_at) "
                "VALUES (%s, %s, %s, %s, %s) "
                "ON CONFLICT (plan_key) DO UPDATE SET enabled = EXCLUDED.enabled, "
                "time_window = EXCLUDED.time_window, "
                "created_at = CASE WHEN schedule_plans.rhythm = EXCLUDED.rhythm "
                "THEN schedule_plans.created_at ELSE EXCLUDED.created_at END, "
                "last_started_at = CASE WHEN schedule_plans.rhythm = EXCLUDED.rhythm "
                "THEN schedule_plans.last_started_at ELSE NULL END, "
                "rhythm = EXCLUDED.rhythm",
                (plan_key, int(enabled), rhythm, time_window, _now()))

    def set_repeat_enabled(self, plan_key: str, enabled: bool) -> None:
        with self.conn:
            if enabled:
                # Switched back on, it counts from now rather than from the last start.
                self.conn.execute(
                    "UPDATE schedule_plans SET enabled = 1, created_at = %s, "
                    "last_started_at = NULL WHERE plan_key = %s", (_now(), plan_key))
            else:
                self.conn.execute(
                    "UPDATE schedule_plans SET enabled = 0 WHERE plan_key = %s", (plan_key,))

    def delete_repeat(self, plan_key: str) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM schedule_plans WHERE plan_key = %s", (plan_key,))

    def repeat_started(self, plan_key: str, run_id: int) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE schedule_plans SET last_started_at = %s, last_run_id = %s, last_note = '' "
                "WHERE plan_key = %s", (_now(), run_id, plan_key))

    def repeat_not_started(self, plan_key: str, note: str, *, seen: str | None = None) -> None:
        """Keep why a due repetition did not start.

        `seen` is the last start as the caller read it.  Every server on the
        database looks at the repetitions, and the one that lost the claim to
        another must not write "previous run still going" over the start that
        other one has just recorded - so the note is written only while the
        last start is still the one that was read.
        """
        with self.conn:
            self.conn.execute(
                "UPDATE schedule_plans SET last_note = %s WHERE plan_key = %s "
                "AND last_started_at IS NOT DISTINCT FROM %s", (note, plan_key, seen))
