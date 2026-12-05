"""The log of decisions: who decided what, when, and on which machine.

Part of `Database`; `db/__init__.py` says why it is a mixin.

The tables of verdicts (`diff_approvals`, `check_approvals`, `link_approvals`,
`diff_rejections`, `text_corrections`) hold the *current state* of what people
decided, and several of them overwrite a row when somebody changes their mind
and none says who it was.  `sync_events` is the other half: every decision a
person makes is also appended here, in the same transaction, and never changed.
It answers "who approved this and when, and did anyone take it back", and it is
what a later stage ships between computers (a change set is a slice of this
table), which is why it already carries a global id (`uid`), the machine it
happened on (`origin`) and a hybrid clock (`hlc`).

Addressed by the act's ELI and not its row id: row ids differ between
computers, the ELI does not, and an event must survive the act being deleted
and fetched again.  For the same reason this table has no foreign key and does
not travel in a package (`parcel.schema.LEFT_OUT`): an event belongs to the
history of decisions, not to the processed text.

The hybrid clock sorts like a timestamp and never goes backwards on one
machine, whatever its wall clock does: `YYYYMMDDHHMMSSmmm.cccc.<machine>`.
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Mapping

from polish_law_toolkit.db.conn import Conn

from .. import actor

#: Events recorded by the program itself, not by a person.
PROGRAM = "system:program"
#: What the history before the log existed is credited to.
HISTORIC = "import-historyczny"


def _wall() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S") + f"{int(time.time() * 1000) % 1000:03d}"


#: Which events are about the same decision.  An approval and its undoing, a
#: verdict and its removal, a correction and its withdrawal, are one chain: each
#: new event names the one before it (`supersedes`), and two events that name the
#: same parent are two people deciding the same thing apart - a conflict.
FAMILIES = {
    "diff.approve": "diff", "diff.unapprove": "diff", "diff.reject": "diff",
    "check.approve": "check", "check.unapprove": "check",
    "link.verdict": "link", "link.unresolve": "link",
    "correction.add": "correction", "correction.withdraw": "correction",
    "conflict.resolve": None,
}


#: What a module adds to the log for its own tables.  The core writes and applies
#: the kinds above; a part that has decisions of its own (a reviewer's settlements, say) registers its kinds here when it is imported, so that the change
#: set - which lives in another module - can neither miss them nor need to know them.
#: `APPLIERS[kind](db, act_id, event) -> (status, note)` makes the tables say what
#: the event decided; `SIGNATURES[kind](payload)` says what it says, so that the same
#: thing said in two places is not a conflict.
APPLIERS: dict[str, Any] = {}
SIGNATURES: dict[str, Any] = {}


def register(kind: str, family: str, *, apply, signature=None) -> None:
    FAMILIES[kind] = family
    APPLIERS[kind] = apply
    if signature is not None:
        SIGNATURES[kind] = signature


def family_kinds(kind: str) -> list[str]:
    family = FAMILIES.get(kind)
    return [k for k, f in FAMILIES.items() if f == family] if family else []


class EventQueries:
    conn: Conn

    def instance_id(self) -> str:
        row = self.conn.execute("SELECT instance_id FROM sync_instance WHERE id = 1").fetchone()
        if row is None:
            # A database emptied of its rows (a test, a restore of data only)
            # still needs a name for this machine; made when first asked.
            self.conn.execute(
                "INSERT INTO sync_instance (id, instance_id, created_at) VALUES (1, %s, %s) "
                "ON CONFLICT (id) DO NOTHING",
                (str(uuid.uuid4()), datetime.now(timezone.utc).isoformat(timespec="seconds")))
            row = self.conn.execute("SELECT instance_id FROM sync_instance WHERE id = 1").fetchone()
        return row[0]

    def _next_hlc(self) -> str:
        """A stamp later than every event this machine has written."""
        instance = self.instance_id()[:8]
        last = self.conn.execute(
            "SELECT hlc FROM sync_events WHERE origin = %s ORDER BY hlc DESC LIMIT 1",
            (self.instance_id(),)).fetchone()
        wall, counter = _wall(), 0
        if last is not None:
            last_wall, last_counter = last[0].split(".")[:2]
            if last_wall >= wall:
                wall, counter = last_wall, int(last_counter) + 1
        return f"{wall}.{counter:04d}.{instance}"

    def act_eli_of(self, act_id: int) -> str | None:
        row = self.conn.execute("SELECT eli FROM acts WHERE id = %s", (act_id,)).fetchone()
        return row[0] if row else None

    def head_event(self, act_eli: str | None, kind: str, key: str):
        """The newest event about this decision that is in force here, or `None`.

        Resolved and stale ones are history; a conflict is the head until
        somebody resolves it, so that nothing new is chained onto one side.
        """
        kinds = family_kinds(kind)
        if not kinds:
            return None
        return self.conn.execute(
            "SELECT * FROM sync_events WHERE act_eli IS NOT DISTINCT FROM %s AND key = %s "
            "AND kind = ANY(%s) AND status NOT IN ('stale', 'resolved') "
            "ORDER BY hlc DESC LIMIT 1", (act_eli, key, kinds)).fetchone()

    def live_events(self, act_eli: str | None, kind: str, key: str) -> list:
        """Every event about this decision still in play, newest first.

        `head_event` is the newest of them; this is the whole list, because a
        decision can stand here while a rival's conflict is open next to it, and
        what arrives next has to answer to both.
        """
        kinds = family_kinds(kind)
        if not kinds:
            return []
        return self.conn.execute(
            "SELECT * FROM sync_events WHERE act_eli IS NOT DISTINCT FROM %s AND key = %s "
            "AND kind = ANY(%s) AND status NOT IN ('stale', 'resolved') "
            "ORDER BY hlc DESC", (act_eli, key, kinds)).fetchall()

    def record_event(self, kind: str, act_id: int | None, key: str,
                     payload: Mapping[str, Any] | None = None, *, part: str = "core",
                     supersedes: str | None = None, evidence: Mapping[str, Any] | None = None,
                     by: str | None = None) -> str:
        """Append one decision to the log and return its `uid`.

        Written on the caller's connection and left for the caller to commit:
        the decision and its record stand or fall together.
        """
        uid = str(uuid.uuid4())
        origin = self.instance_id()
        eli = self.act_eli_of(act_id) if act_id is not None else None
        if supersedes is None:
            head = self.head_event(eli, kind, key)
            supersedes = head["uid"] if head else None
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.conn.execute(
            """INSERT INTO sync_events (uid, origin, hlc, actor, act_eli, part, kind, key,
                                        payload, supersedes, evidence, created_at, received_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (uid, origin, self._next_hlc(), by or actor.who(), eli, part, kind, key,
             json.dumps(dict(payload or {}), ensure_ascii=False, sort_keys=True), supersedes,
             json.dumps(dict(evidence), ensure_ascii=False) if evidence else None, stamp, stamp))
        return uid

    def events(self, *, act_eli: str | None = None, actor_name: str | None = None,
               kind: str | None = None, limit: int = 200, offset: int = 0) -> list:
        sql, args = "SELECT * FROM sync_events WHERE true", []
        for column, value in (("act_eli", act_eli), ("actor", actor_name), ("kind", kind)):
            if value:
                sql += f" AND {column} = %s"
                args.append(value)
        sql += " ORDER BY hlc DESC LIMIT %s OFFSET %s"
        return self.conn.execute(sql, (*args, limit, offset)).fetchall()


#: The decisions that exist when the log is created, written as events so that
#: the first change set already carries the whole history.  Run by revision
#: c0010 and, for tests, by hand over rows the test inserted.  Every statement
#: skips what is already in the log (`NOT EXISTS`), so running it twice adds
#: nothing.  The clock is the stored date padded the way `_wall` writes it.
_HLC = ("regexp_replace(left({ts}, 19), '[^0-9]', '', 'g') || '000.0000.' || "
        "left((SELECT instance_id FROM sync_instance WHERE id = 1), 8)")
_COMMON = ("INSERT INTO sync_events (uid, origin, hlc, actor, act_eli, part, kind, key, payload, "
           "created_at) SELECT gen_random_uuid()::text, (SELECT instance_id FROM sync_instance WHERE id = 1), ")
BACKFILL_SQL = [
    # The name of this machine, in case the database was emptied of rows.
    "INSERT INTO sync_instance (id, instance_id, created_at) VALUES (1, gen_random_uuid()::text, "
    "to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"+00:00\"')) ON CONFLICT (id) DO NOTHING",
    # Approvals the program ticked for itself carry a note saying so.
    _COMMON + _HLC.format(ts="t.approved_at") + """, CASE WHEN t.note = 'wyjaśnione przez program'
            THEN 'system:program' ELSE 'import-historyczny' END, a.eli, 'core', 'diff.approve',
            t.fingerprint, json_build_object('kind', t.kind, 'note', t.note)::text, t.approved_at
       FROM diff_approvals t JOIN acts a ON a.id = t.act_id
      WHERE NOT EXISTS (SELECT 1 FROM sync_events e WHERE e.kind = 'diff.approve'
                        AND e.act_eli = a.eli AND e.key = t.fingerprint)""",
    _COMMON + _HLC.format(ts="t.rejected_at") + """, 'import-historyczny', a.eli, 'core', 'diff.reject',
            t.fingerprint, json_build_object('kind', t.kind)::text, t.rejected_at
       FROM diff_rejections t JOIN acts a ON a.id = t.act_id
      WHERE NOT EXISTS (SELECT 1 FROM sync_events e WHERE e.kind = 'diff.reject'
                        AND e.act_eli = a.eli AND e.key = t.fingerprint)""",
    _COMMON + _HLC.format(ts="t.approved_at") + """, 'import-historyczny', a.eli, 'core', 'check.approve',
            t.fingerprint, json_build_object('name', t.name, 'note', t.note)::text, t.approved_at
       FROM check_approvals t JOIN acts a ON a.id = t.act_id
      WHERE NOT EXISTS (SELECT 1 FROM sync_events e WHERE e.kind = 'check.approve'
                        AND e.act_eli = a.eli AND e.key = t.fingerprint)""",
    _COMMON + _HLC.format(ts="t.approved_at") + """, 'import-historyczny', a.eli, 'core', 'link.verdict',
            t.fingerprint, json_build_object('verdict', t.verdict, 'note', t.note)::text, t.approved_at
       FROM link_approvals t JOIN acts a ON a.id = t.act_id
      WHERE NOT EXISTS (SELECT 1 FROM sync_events e WHERE e.kind = 'link.verdict'
                        AND e.act_eli = a.eli AND e.key = t.fingerprint)""",
    _COMMON + _HLC.format(ts="t.made_at") + """, COALESCE(NULLIF(t.author, ''), 'import-historyczny'),
            a.eli, 'core', 'correction.add',
            t.scope || '|' || t.scope_key || '|' || t.kind || '|' || t.anchor,
            json_build_object('scope', t.scope, 'scope_key', t.scope_key, 'kind', t.kind,
                              'anchor', t.anchor, 'guard', t.guard, 'slot', t.slot, 'value', t.value,
                              'parser_read', t.parser_read, 'parser_version', t.parser_version,
                              'citation', t.citation, 'note', t.note,
                              'withdrawn_at', t.withdrawn_at)::text, t.made_at
       FROM text_corrections t JOIN acts a ON a.id = t.act_id
      WHERE NOT EXISTS (SELECT 1 FROM sync_events e WHERE e.kind = 'correction.add'
                        AND e.act_eli = a.eli
                        AND e.key = t.scope || '|' || t.scope_key || '|' || t.kind || '|' || t.anchor
                        AND e.created_at = t.made_at)""",
]
