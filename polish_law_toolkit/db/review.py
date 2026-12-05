"""Checking an import: differences, checks and approvals.

Part of `Database`; `db/__init__.py` says why it is a mixin.
"""

from __future__ import annotations

from polish_law_toolkit.db._row import Row
from polish_law_toolkit.db.conn import Conn

import json
from typing import Any, Sequence

from .. import PARSER_VERSION
from ..provenance import CHECKS_VERSION
from ..rows import now as _now


class ReviewQueries:
    conn: Conn

    # ----------------------------------------------------------- differences

    def replace_diffs(self, act_id: int, text_id: int, differences: Sequence) -> None:
        self.conn.execute("DELETE FROM import_diffs WHERE text_id = %s", (text_id,))
        self.conn.executemany(
            """INSERT INTO import_diffs
               (act_id, text_id, ordinal, unit_id, page, kind, source_text,
                stored_text, fingerprint, line_x0, line_y0, line_x1, line_y1,
                related_unit_id)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            [
                (act_id, text_id, i, d.unit_id, d.page, d.kind, d.source_text,
                 d.stored_text, d.fingerprint,
                 d.line_x0, d.line_y0, d.line_x1, d.line_y1, d.related_unit_id)
                for i, d in enumerate(differences, start=1)
            ],
        )
        self._approve_explained(act_id, differences)

    #: The note an approval the program gave itself carries, so the review
    #: page can say who ticked it.
    EXPLAINED_NOTE = "wyjaśnione przez program"

    def _approve_explained(self, act_id: int, differences: Sequence) -> None:
        """Tick what the program explains itself, unless a person unticked it.

        `diffing.EXPLAINED_BY_DEFAULT` names them: the reviewer sees them, in
        a group of their own, already approved - so the review opens on what
        needs a person, and nothing is hidden from it.  An existing approval,
        a person's or an earlier one of these, is left as it stands.
        """
        from ..diffing import EXPLAINED_BY_DEFAULT

        explained = {d.fingerprint: d.kind for d in differences
                     if d.kind in EXPLAINED_BY_DEFAULT}
        if not explained:
            return
        rejected = self.rejected_fingerprints(act_id)
        now = _now()
        self.conn.executemany(
            """INSERT INTO diff_approvals (act_id, fingerprint, kind, approved_at, note)
               VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT(act_id, fingerprint) DO NOTHING""",
            [(act_id, fp, kind, now, self.EXPLAINED_NOTE)
             for fp, kind in explained.items() if fp not in rejected],
        )

    def rejected_fingerprints(self, act_id: int) -> set[str]:
        """The program's own explanations a person has unticked."""
        return {
            row[0] for row in self.conn.execute(
                "SELECT fingerprint FROM diff_rejections WHERE act_id = %s", (act_id,))
        }

    def get_diffs(self, text_id: int, kind: str | None = None) -> list[Row]:
        """Differences with their approval joined in."""
        sql = """SELECT d.*, u.citation, u.label AS unit_label, u.path,
                        ru.citation AS related_citation, ru.label AS related_label,
                        ru.path AS related_path,
                        a.approved_at, a.note,
                        rj.fingerprint IS NOT NULL AS rejected
                 FROM import_diffs d
                 LEFT JOIN units u ON u.id = d.unit_id
                 LEFT JOIN units ru ON ru.id = d.related_unit_id
                 LEFT JOIN diff_approvals a
                        ON a.act_id = d.act_id AND a.fingerprint = d.fingerprint
                 LEFT JOIN diff_rejections rj
                        ON rj.act_id = d.act_id AND rj.fingerprint = d.fingerprint
                 WHERE d.text_id = %s"""
        params: list[Any] = [text_id]
        if kind:
            # A check's name reaches every kind it is a verdict on: asked for
            # `reattached`, the review shows every correction the parser made,
            # not only the lines it moved - see `diffing.CHECK_KINDS`.
            from ..diffing import CHECK_KINDS
            kinds = sorted(CHECK_KINDS.get(kind, {kind}))
            sql += f" AND d.kind IN ({', '.join(['%s'] * len(kinds))})"
            params.extend(kinds)
        sql += " ORDER BY d.ordinal"
        return self.conn.execute(sql, params).fetchall()

    def diffs_on_pages(self, text_id: int, kinds: Sequence[str]) -> list[Row]:
        """The differences of these kinds, with the page each falls on.

        What `visual.vote` sets OCR's findings against.  Not approval-aware on
        purpose: a person who accepted a difference has said it is acceptable,
        not that the second reader did not see it.
        """
        marks = ", ".join(["%s"] * len(kinds))
        return self.conn.execute(
            f"SELECT id, page, kind, unit_id, source_text, stored_text "
            f"FROM import_diffs WHERE text_id = %s AND kind IN ({marks})",
            [text_id, *kinds]).fetchall()

    def diff_verdicts(self, text_id: int) -> list[Row]:
        """Each difference's kind, who if anybody approved it, and whether a
        person unticked the program's own explanation of it.

        All `/kontrola`'s three tabs need to be counted - who said what is the
        tab, see `web.routes.review.TABS` - and nothing more, so the inventory
        of every tekst ujednolicony can count them without joining in the
        provisions `get_diffs` carries for the cards.
        """
        return self.conn.execute(
            """SELECT d.kind, a.approved_at, a.note,
                      rj.fingerprint IS NOT NULL AS rejected
                 FROM import_diffs d
                 LEFT JOIN diff_approvals a
                        ON a.act_id = d.act_id AND a.fingerprint = d.fingerprint
                 LEFT JOIN diff_rejections rj
                        ON rj.act_id = d.act_id AND rj.fingerprint = d.fingerprint
                WHERE d.text_id = %s""",
            (text_id,),
        ).fetchall()

    def diff_summary(self, text_id: int) -> list[Row]:
        """How many differences of each kind, and how many still unapproved."""
        return self.conn.execute(
            """SELECT d.kind,
                      COUNT(*) AS total,
                      SUM(CASE WHEN a.id IS NULL THEN 1 ELSE 0 END) AS pending
                 FROM import_diffs d
                 LEFT JOIN diff_approvals a
                        ON a.act_id = d.act_id AND a.fingerprint = d.fingerprint
                WHERE d.text_id = %s
                GROUP BY d.kind
                ORDER BY pending DESC, total DESC""",
            (text_id,),
        ).fetchall()

    def units_needing_attention(self, text_id: int) -> dict[int, int]:
        """Unit id -> number of unapproved differences on it."""
        rows = self.conn.execute(
            """SELECT d.unit_id, COUNT(*) AS pending
                 FROM import_diffs d
                 LEFT JOIN diff_approvals a
                        ON a.act_id = d.act_id AND a.fingerprint = d.fingerprint
                WHERE d.text_id = %s AND a.id IS NULL AND d.unit_id IS NOT NULL
                GROUP BY d.unit_id""",
            (text_id,),
        ).fetchall()
        return {r["unit_id"]: r["pending"] for r in rows}

    def diff_occurrences(self, act_id: int) -> dict[str, int]:
        """How many differences share each fingerprint, across the whole act.

        A fingerprint is `sha256(kind + source_text + stored_text)` - content,
        not position - and that is deliberate: it is what lets a judgement
        survive a re-import, and what makes "the same hyphenation, judged
        once" true.  But it also means one click can settle several rows, in
        several versions, and the page was not saying so.  Approving is not
        the place to discover how far an approval reaches.
        """
        rows = self.conn.execute(
            """SELECT d.fingerprint, COUNT(*) AS n
                 FROM import_diffs d
                 JOIN act_texts t ON t.id = d.text_id
                WHERE t.act_id = %s AND t.kind IS DISTINCT FROM 'unified_archive'
             GROUP BY d.fingerprint
               HAVING COUNT(*) > 1""",
            (act_id,),
        ).fetchall()
        return {r["fingerprint"]: int(r["n"]) for r in rows}

    def approved_fingerprints(self, act_id: int) -> set[str]:
        """Which findings this act's reviewer has already signed off.

        Keyed on the fingerprint rather than on a row id, so an approval given
        once outlives the re-import that renumbers every difference.
        """
        return {
            row["fingerprint"]
            for row in self.conn.execute(
                "SELECT fingerprint FROM diff_approvals WHERE act_id = %s", (act_id,)
            )
        }

    def approve_diffs(self, act_id: int, fingerprints: Sequence[str],
                      kind: str | None = None, note: str | None = None) -> int:
        """Record that these differences have been looked at and accepted."""
        now = _now()
        self.conn.executemany(
            """INSERT INTO diff_approvals (act_id, fingerprint, kind, approved_at, note)
               VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT(act_id, fingerprint) DO UPDATE SET
                   approved_at = excluded.approved_at, note = excluded.note""",
            [(act_id, fp, kind, now, note) for fp in fingerprints],
        )
        # Ticking one again takes the person's objection back with it.
        self.conn.executemany(
            "DELETE FROM diff_rejections WHERE act_id = %s AND fingerprint = %s",
            [(act_id, fp) for fp in fingerprints],
        )
        for fp in fingerprints:
            self.record_event("diff.approve", act_id, fp, {"kind": kind, "note": note})
        self._refresh_diff_checks(act_id)
        self.conn.commit()
        return len(fingerprints)

    def approve_kind(self, act_id: int, text_id: int, kind: str,
                     note: str | None = None) -> int:
        # The same reach `get_diffs` has: a check's name covers every kind it
        # is a verdict on, so "zatwierdź wszystkie" under "Poprawki parsera"
        # settles what that view listed, not only the lines it moved.
        from ..diffing import CHECK_KINDS
        kinds = sorted(CHECK_KINDS.get(kind, {kind}))
        rows = self.conn.execute(
            f"SELECT DISTINCT fingerprint FROM import_diffs WHERE text_id = %s "
            f"AND kind IN ({', '.join(['%s'] * len(kinds))})",
            (text_id, *kinds),
        ).fetchall()
        return self.approve_diffs(act_id, [r["fingerprint"] for r in rows], kind, note)

    def unapprove_diff(self, act_id: int, fingerprint: str) -> None:
        from ..diffing import EXPLAINED_BY_DEFAULT

        self.conn.execute(
            "DELETE FROM diff_approvals WHERE act_id = %s AND fingerprint = %s",
            (act_id, fingerprint),
        )
        # An explanation of the program's own, unticked: remembered, or the
        # next verification would tick it again (`_approve_explained`).
        row = self.conn.execute(
            "SELECT kind FROM import_diffs WHERE act_id = %s AND fingerprint = %s LIMIT 1",
            (act_id, fingerprint),
        ).fetchone()
        if row is not None and row[0] in EXPLAINED_BY_DEFAULT:
            self.conn.execute(
                """INSERT INTO diff_rejections (act_id, fingerprint, kind, rejected_at)
                   VALUES (%s, %s, %s, %s)
                   ON CONFLICT(act_id, fingerprint) DO NOTHING""",
                (act_id, fingerprint, row[0], _now()),
            )
            # Told to the log as a rejection, not a bare undoing: on another
            # computer the next verification would otherwise approve it again.
            self.record_event("diff.reject", act_id, fingerprint, {"kind": row[0]})
        else:
            self.record_event("diff.unapprove", act_id, fingerprint)
        self._refresh_diff_checks(act_id)
        self.conn.commit()

    def _refresh_diff_checks(self, act_id: int) -> None:
        """Rewrite every check that is a verdict on differences, for this act.

        Some checks say nothing except how many differences of one kind are
        still unsettled - `unit_match`, `reattached`, and the structural ones
        - and each of them is settled from the interface, by the very buttons
        `/kontrola` puts under its own drilldown.  They were
        written only at verification, so approving the last difference left
        the report reading "3 do przeglądu" beside a table reading that every
        one of them was approved, and the version went on carrying an
        outstanding finding that had in fact been settled.

        Rewritten here rather than recomputed on the review page, because the
        stored row is what `outstanding_checks`, the reading view's badge, the
        version cards and every module's pages all read: recomputing in one view would
        have left the same stale answer everywhere else.

        Every text of the act, not just the one the button was rendered on: an
        approval is keyed on the difference's content, so one click settles the
        identical finding wherever else in the act it occurs.  Only rows that
        are `applicable` are touched - a derived version records the checks
        that need a PDF as unanswerable, and an approval must not turn one of
        those into an answer.
        """
        from ..verify import checks_from_diffs

        text_ids = [
            row[0] for row in self.conn.execute(
                "SELECT DISTINCT text_id FROM import_diffs WHERE act_id = %s",
                (act_id,),
            )
        ]
        for text_id in text_ids:
            units = self.conn.execute(
                "SELECT COUNT(*) FROM units WHERE text_id = %s", (text_id,)
            ).fetchone()[0]
            for check in checks_from_diffs(self.get_diffs(text_id), units):
                self.conn.execute(
                    """UPDATE import_checks
                          SET passed = %s, value = %s, detail = %s, fingerprint = %s
                        WHERE text_id = %s AND name = %s AND applicable = 1""",
                    (1 if check.passed else 0, check.value, check.detail,
                     check.fingerprint, text_id, check.name),
                )

    # ----------------------------------------------------------- verification

    def replace_checks(self, act_id: int, text_id: int, report) -> None:
        """Store a verification report, replacing any earlier one.

        Stamps two versions, because a verdict rests on two pieces of code.
        `checks_version` is what asked the questions; `checked_parser_version`
        is the parser the answers were read under.  Neither is
        `parser_version`, which stays whatever it was at import - that is what
        tells a report run under today's checks against yesterday's provenance
        apart from one that is current through and through.
        """
        self.conn.execute("DELETE FROM import_checks WHERE text_id = %s", (text_id,))
        self.conn.executemany(
            """INSERT INTO import_checks
               (act_id, text_id, ordinal, name, label, passed, applicable, value,
                detail, items, fingerprint)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            [
                (act_id, text_id, i, c.name, c.label, 1 if c.passed else 0,
                 1 if getattr(c, "applicable", True) else 0, c.value, c.detail,
                 json.dumps(c.items) if getattr(c, "items", None) else None,
                 getattr(c, "fingerprint", None))
                for i, c in enumerate(report.checks, start=1)
            ],
        )
        self.conn.execute(
            "UPDATE act_texts SET checked_parser_version = %s, checks_version = %s "
            "WHERE id = %s",
            (PARSER_VERSION, CHECKS_VERSION, text_id),
        )

    def get_checks(self, text_id: int) -> list[Row]:
        return self.conn.execute(
            "SELECT * FROM import_checks WHERE text_id = %s ORDER BY ordinal", (text_id,)
        ).fetchall()

    # ------------------------------------------------------------- checks

    def outstanding_checks(self, text_id: int, *, without: Sequence[str] = ()) -> int:
        """Findings on one version that failed and nobody has settled.

        `without` leaves out the named checks: the summary's own badge does not
        count the ones settled by approving differences, because the differences
        tab counts those, and a total over both would count them twice.

        Approvals are subtracted here for the same reason `/przeglad`
        subtracts them: a check somebody looked into and marked *zbadane* is
        answered, and counting it again would make the verdict change nothing
        a reader can see.  Nothing is withheld on the strength of this number
        - the version is readable either way; it is what the reading view
        marks it with.
        """
        return int(self.conn.execute(
            """SELECT COUNT(*)
                 FROM import_checks c
                 LEFT JOIN check_approvals a
                        ON a.act_id = c.act_id AND a.fingerprint = c.fingerprint
                WHERE c.text_id = %s AND c.applicable = 1 AND c.passed = 0
                  AND a.id IS NULL AND c.name <> ALL(%s)""",
            (text_id, list(without)),
        ).fetchone()[0])

    def approved_checks(self, act_id: int) -> dict[str, Row]:
        """Every check verdict on this act, by fingerprint."""
        return {
            row["fingerprint"]: row
            for row in self.conn.execute(
                "SELECT * FROM check_approvals WHERE act_id = %s", (act_id,)
            )
        }

    def approve_check(self, act_id: int, fingerprint: str, name: str | None = None,
                      note: str | None = None) -> None:
        """Record that a person has looked into one check's finding."""
        self.conn.execute(
            """INSERT INTO check_approvals (act_id, fingerprint, name, approved_at, note)
               VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT(act_id, fingerprint) DO UPDATE SET
                   name = excluded.name, approved_at = excluded.approved_at,
                   note = excluded.note""",
            (act_id, fingerprint, name, _now(), note),
        )
        self.record_event("check.approve", act_id, fingerprint, {"name": name, "note": note})
        self.conn.commit()

    def _approve_checks(self, act_id: int,
                        items: Sequence[tuple[str, str]],
                        note: str | None = None) -> int:
        """One verdict over many findings, in one transaction.

        The same upsert `approve_check` makes, and the per-finding `name` is
        kept - a verdict has to say which kind of thing it settled.  What is not
        kept is the commit per row: forty-four findings of a class settled by
        one button were forty-four fsyncs against a gigabyte-sized write-ahead
        log, which is most of the wait between pressing it and the page coming
        back.  One commit also makes the button atomic, which it reads as.
        """
        if not items:
            return 0
        now = _now()
        self.conn.executemany(
            """INSERT INTO check_approvals (act_id, fingerprint, name, approved_at, note)
               VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT(act_id, fingerprint) DO UPDATE SET
                   name = excluded.name, approved_at = excluded.approved_at,
                   note = excluded.note""",
            [(act_id, fingerprint, name, now, note) for fingerprint, name in items],
        )
        for fingerprint, name in items:
            self.record_event("check.approve", act_id, fingerprint, {"name": name, "note": note})
        self.conn.commit()
        return len(items)

    def unapprove_check(self, act_id: int, fingerprint: str) -> None:
        self.conn.execute(
            "DELETE FROM check_approvals WHERE act_id = %s AND fingerprint = %s",
            (act_id, fingerprint),
        )
        self.record_event("check.unapprove", act_id, fingerprint)
        self.conn.commit()

    def review_by_version(self, act_id: int) -> list[Row]:
        """Outstanding review work, version by version.

        The two version-scoped queues - differences against the PDF, and
        provision identity - are counted for whichever version is being read,
        which is right for the page you are on and useless for the question
        "where is there still work?".  With fourteen published texts and a
        hundred and forty-eight versions built from them, that question could
        only be answered by clicking through dates one at a time.
        """
        return self.conn.execute(
            """SELECT t.id, t.kind, t.valid_from, t.text_type_label, t.incomplete,
                      t.incomplete_note,
                      (SELECT COUNT(*) FROM import_diffs d
                        LEFT JOIN diff_approvals ap
                               ON ap.act_id = d.act_id AND ap.fingerprint = d.fingerprint
                        WHERE d.text_id = t.id AND ap.id IS NULL) AS diffs_pending,
                      (SELECT COUNT(*) FROM import_checks c
                        LEFT JOIN check_approvals ca
                               ON ca.act_id = t.act_id AND ca.fingerprint = c.fingerprint
                        WHERE c.text_id = t.id AND c.applicable = 1
                              AND c.passed = 0 AND ca.id IS NULL) AS checks_failed,
                      (SELECT COUNT(*) FROM import_checks c WHERE c.text_id = t.id)
                        AS checks_total,
                      (SELECT COUNT(*) FROM version_links l
                        LEFT JOIN link_approvals la
                               ON la.act_id = l.act_id AND la.fingerprint = l.fingerprint
                        WHERE l.text_id = t.id AND l.later_unit_id IS NOT NULL
                              AND l.confident = 0 AND la.id IS NULL) AS links_pending
                 FROM act_texts t
                WHERE t.act_id = %s AND t.valid_from IS NOT NULL
             ORDER BY t.valid_from NULLS FIRST""",
            (act_id,),
        ).fetchall()
