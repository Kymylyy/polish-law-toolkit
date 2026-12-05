"""Reading an act back out, for the interface and the command line.

Part of `Database`; `db/__init__.py` says why it is a mixin.
"""

from __future__ import annotations

from polish_law_toolkit.db._row import Row
from polish_law_toolkit.db.conn import Conn

import json
from datetime import datetime, timezone
from typing import Any, Sequence

from ._shared import _prepare_fts_query, _query

#: What `search` wraps a hit in inside a snippet.  Not `<mark>`: the text
#: being quoted is raw unit text and may hold `<`, `>` and `&` of its own, so
#: the markers have to be something no unit text holds for the caller to tell
#: them from it before escaping (`web.rendering.snippet_html`).
SNIPPET_OPEN = "\x01"
SNIPPET_CLOSE = "\x02"


class ReadQueries:
    conn: Conn

    #: The core's part of the act summary, read from `queries/act_summary.sql`
    #: at import time.  Not a statement on its own - see `_act_summary_sql`.
    _ACT_SUMMARY_CORE = _query("act_summary")

    @classmethod
    def _act_summary_sql(cls) -> str:
        """The act summary as one statement: the core's columns, then every
        module's (`Module.summary_columns`), then `FROM acts a`.

        Composed on every call rather than once, because which modules are
        here can change under a running test suite (`modules.reset`), and the
        cost is a few string joins against a query that runs a hundred
        subselects.  A consumer of a column a module adds reads it with
        `rows.get`, which is `None` when that module is not here.
        """
        from .. import modules

        parts = [cls._ACT_SUMMARY_CORE.rstrip()]
        parts += [columns.strip() for columns in modules.loaded("summary_columns")]
        return ",\n".join(parts) + "\n FROM acts a"

    def list_acts(self, query: str | None = None) -> list[Row]:
        sql = self._act_summary_sql()
        params: list[Any] = []
        if query:
            # The query is text to find, not a pattern: a typed "100%" or
            # "art_1" must match literally rather than as wildcards.
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            sql += (" WHERE a.title ILIKE %s ESCAPE '\\' OR a.display_address ILIKE %s ESCAPE '\\'"
                    " OR a.eli ILIKE %s ESCAPE '\\'")
            params += [f"%{escaped}%"] * 3
        sql += " ORDER BY a.year DESC, a.position DESC"
        return self.conn.execute(sql, params).fetchall()

    def act_summary(self, act_id: int) -> Row | None:
        """One act, with every figure `list_acts` computes for the front page."""
        return self.conn.execute(
            self._act_summary_sql() + " WHERE a.id = %s", (act_id,)).fetchone()

    def get_act(self, eli: str) -> Row | None:
        return self.conn.execute("SELECT * FROM acts WHERE eli = %s", (eli,)).fetchone()

    def get_act_by_id(self, act_id: int) -> Row | None:
        return self.conn.execute("SELECT * FROM acts WHERE id = %s", (act_id,)).fetchone()

    def get_texts(self, act_id: int) -> list[Row]:
        from .. import modules

        return self.conn.execute(
            "SELECT * FROM act_texts t WHERE act_id = %s "
            "AND kind IS DISTINCT FROM 'unified_archive'" + modules.hidden_texts("t")
            + " ORDER BY is_primary DESC, text_type",
            (act_id,),
        ).fetchall()

    def get_text(self, text_id: int) -> Row | None:
        return self.conn.execute(
            "SELECT * FROM act_texts WHERE id = %s", (text_id,)
        ).fetchone()

    def primary_text(self, act_id: int) -> Row | None:
        rows = self.get_texts(act_id)
        return rows[0] if rows else None

    def place_version(
        self,
        text_id: int,
        *,
        kind: str,
        valid_from: str | None,
        incomplete: bool = False,
        incomplete_note: str | None = None,
        **recorded: Any,
    ) -> None:
        """Put a stored rendition among the act's dated versions.

        `kind` says what it is (`kinds`); a text held with no date - one the
        source gives no date, which would be inventing a legal fact to guess -
        is `kinds.UNDATED_KIND`: stored, tied to where it came from and
        reachable, with no position in time.  `dated_versions` skips it on its
        kind, so nothing downstream has to know.

        `recorded` is whatever a module keeps beside the placement, by column
        (`Module.placement_columns`): the columns of every module present are
        written, null where not given, and a name no module declared is an
        error rather than a column quietly never written.
        """
        from .. import modules

        columns = modules.placement_columns()
        unknown = set(recorded) - set(columns)
        if unknown:
            raise TypeError(f"place_version got columns no module declares: {sorted(unknown)}")
        extra = "".join(f", {column} = %s" for column in columns)
        self.conn.execute(
            f"""UPDATE act_texts
                  SET kind = %s, valid_from = %s,
                      incomplete = %s, incomplete_note = %s{extra}
                WHERE id = %s""",
            (kind, valid_from, 1 if incomplete else 0, incomplete_note,
             *(recorded.get(column) for column in columns), text_id),
        )

    def unplace_version(self, text_id: int) -> None:
        """Take a rendition out of the act's dated versions, leaving it stored
        as an ordinary rendition.

        The mirror of `place_version`, for the one case placement has to be
        undone: an import that reads several renditions of the act's first
        text can place only one of them at the head of its versions, so the
        ones it passes over are parked here.  A choice between equals, not a
        rejection - nothing is unplaced for failing a check.  What was already
        computed - the units, the checks, the node identities reconciled
        while it briefly *was* placed - is left as it stands, so a reader can
        still open the parked rendition on `/kontrola` and see how it compared.
        """
        from .. import modules

        extra = "".join(f", {column} = NULL" for column in modules.placement_columns())
        self.conn.execute(
            f"""UPDATE act_texts
                  SET kind = NULL, valid_from = NULL, valid_to = NULL,
                      incomplete = 0, incomplete_note = NULL{extra}
                WHERE id = %s""",
            (text_id,),
        )

    def mark_incomplete(self, text_id: int, note: str) -> None:
        """Say a stored text is only part of what was published.

        `place_version` carries the same two columns for anything on the
        dated versions.  A plain rendition - `text_type='O'`, say - has no placement
        to carry them, and still has to be able to say it is partial rather
        than pass for whole.
        """
        self.conn.execute(
            "UPDATE act_texts SET incomplete = 1, incomplete_note = %s WHERE id = %s",
            (note, text_id),
        )

    def mark_in_force(self, act_id: int, today: str | None = None) -> int | None:
        """Make the version in force today the one the act opens at.

        `is_primary` used to mean "the last one imported", which is not a fact
        about the act at all: import the 1993 consolidated text last and the
        viewer would open at 1993.  It is set from the dates instead.
        """
        today = today or datetime.now(timezone.utc).date().isoformat()
        # A derived version outranks a base text of the same day, in the order
        # `dated.dated_versions` puts them: it is that text with the day's
        # change applied, whichever of the two happened to be written first.
        row = self.conn.execute(
            """SELECT id FROM act_texts
                WHERE act_id = %s AND valid_from IS NOT NULL AND valid_from <= %s
                ORDER BY valid_from DESC, COALESCE(kind = 'derived', false) DESC,
                         id DESC LIMIT 1""",
            (act_id, today),
        ).fetchone()
        if row is None:
            return None
        self.conn.execute(
            "UPDATE act_texts SET is_primary = CASE WHEN id = %s THEN 1 ELSE 0 END "
            "WHERE act_id = %s",
            (row["id"], act_id),
        )
        return int(row["id"])

    def get_units(self, text_id: int) -> list[Row]:
        return self.conn.execute(
            "SELECT * FROM units WHERE text_id = %s ORDER BY seq", (text_id,)
        ).fetchall()

    def get_unit_by_path(self, text_id: int, path: str) -> Row | None:
        row = self.conn.execute(
            "SELECT * FROM units WHERE text_id = %s AND path = %s", (text_id, path)
        ).fetchone()
        if row is None:
            # An address stored before repeats were marked "~2" (K14.4, D-4) is
            # still good, as is the new one against an old text: the other form of
            # the same repeat is tried before giving up.
            import re

            other = (re.sub(r"~(\d+)$", lambda m: "-" + m.group(1), path) if "~" in path
                     else re.sub(r"-(\d+)$", lambda m: "~" + m.group(1), path))
            if other != path:
                row = self.conn.execute(
                    "SELECT * FROM units WHERE text_id = %s AND path = %s", (text_id, other)
                ).fetchone()
        return row

    def get_subtree(self, unit_id: int) -> list[Row]:
        return self.conn.execute(
            """WITH RECURSIVE sub(id) AS (
                   SELECT id FROM units WHERE id = %s
                   UNION ALL
                   SELECT u.id FROM units u JOIN sub ON u.parent_id = sub.id
               )
               SELECT u.* FROM units u JOIN sub ON u.id = sub.id ORDER BY u.seq""",
            (unit_id,),
        ).fetchall()

    def siblings_of(self, text_id: int, unit_type: str) -> list[Row]:
        """Every unit of one kind in a version, in reading order.

        What "previous" and "next" mean on a provision's own page: the article
        before this article, not the paragraph before this article.  Flat and
        across the whole text rather than within a parent, because that is how
        a reader walks an act - `art. 16` follows `art. 15` whatever chapters
        they sit in.
        """
        return self.conn.execute(
            "SELECT id, path, label, seq FROM units "
            "WHERE text_id = %s AND unit_type = %s ORDER BY seq",
            (text_id, unit_type),
        ).fetchall()

    def get_ancestors(self, unit_id: int) -> list[Row]:
        return self.conn.execute(
            """WITH RECURSIVE up(id) AS (
                   SELECT parent_id FROM units WHERE id = %s
                   UNION ALL
                   SELECT u.parent_id FROM units u JOIN up ON u.id = up.id
               )
               SELECT u.* FROM units u JOIN up ON u.id = up.id ORDER BY u.depth""",
            (unit_id,),
        ).fetchall()

    def get_footnotes(self, text_id: int) -> list[Row]:
        return self.conn.execute(
            "SELECT * FROM footnotes WHERE text_id = %s ORDER BY number", (text_id,)
        ).fetchall()

    def get_margin_notes(self, text_id: int) -> list[Row]:
        """The notes of a text, each with `beside` and `following`: ids of the units whose lines
        stand next to it, and of those below it on its page.

        Where a note stands is where the Kancelaria means it, so a note that names no
        provision the program can find still reaches the bracket printed beside it
        (`margin.notes_by_citation`).  Only lines of the same page and a shared stretch of
        height count, and the units come in reading order.
        """
        return self.conn.execute(
            """SELECT m.*, ARRAY(
                   SELECT b.unit_id
                   FROM source_lines ml
                   JOIN source_lines b ON b.text_id = ml.text_id AND b.page = ml.page
                        AND b.unit_id IS NOT NULL AND b.kind <> 'margin'
                        AND b.bbox_y0 < ml.bbox_y1 - 1 AND b.bbox_y1 > ml.bbox_y0 + 1
                   WHERE ml.text_id = m.text_id AND ml.kind = 'margin'
                         AND ml.note_number = m.ordinal
                   GROUP BY b.unit_id ORDER BY MIN(b.ordinal)) AS beside,
               ARRAY(
                   SELECT b.unit_id
                   FROM source_lines b
                   WHERE b.text_id = m.text_id AND b.unit_id IS NOT NULL AND b.kind <> 'margin'
                         AND EXISTS (SELECT 1 FROM source_lines ml
                                     WHERE ml.text_id = m.text_id AND ml.kind = 'margin'
                                           AND ml.note_number = m.ordinal AND ml.page = b.page
                                           AND ml.bbox_y1 >= b.bbox_y1 - 1)
                   GROUP BY b.unit_id ORDER BY MIN(b.ordinal)) AS following
               FROM margin_notes m WHERE m.text_id = %s ORDER BY m.ordinal""",
            (text_id,),
        ).fetchall()

    def get_references(self, act_id: int) -> list[Row]:
        return self.conn.execute(
            "SELECT * FROM act_references WHERE act_id = %s ORDER BY relation, target",
            (act_id,),
        ).fetchall()

    #: The text a unit is searched and highlighted by, and the vector built from
    #: it.  One definition each, because an index over an expression serves only
    #: a query that spells the expression the same way - `sejm_units_tsv` is
    #: what the GIN index in `migrations/0001_poczatkowy.sql` is built on.
    _UNIT_BODY = ("concat_ws(' ', {alias}.heading, {alias}.intro_text, {alias}.text, "
                  "{alias}.outro_text, {alias}.label, {alias}.citation)")
    _UNIT_VECTOR = ("sejm_units_tsv({alias}.heading, {alias}.intro_text, {alias}.text, "
                    "{alias}.outro_text, {alias}.label, {alias}.citation)")

    def search(
        self,
        query: str,
        act_id: int | None = None,
        limit: int = 60,
        *,
        text_id: int | None = None,
        every_version: bool = False,
    ) -> list[Row]:
        """Full-text search over unit texts.

        Scoped to **one version per act** unless asked otherwise.  An act with
        fourteen consolidated texts holds fourteen copies of every provision
        that never changed, so searching across all of them would return each
        hit fourteen times and bury the ones that differ.  The default is the
        version in force, which is what `is_primary` now means.
        """
        tsquery = _prepare_fts_query(query)
        if not tsquery:
            return []
        # The hits are found and cut to `limit` first, on the index; only then
        # is the snippet made, because `ts_headline` re-reads the whole text
        # and is the expensive part - it should run for the page, not for every
        # provision in the act that happens to match.
        from .. import modules

        # Not the texts of a module switched off (docs/plan-modularyzacji.md,
        # §5.4) - nothing at all when every module is on.
        filters = " AND t0.kind IS DISTINCT FROM 'unified_archive'" + modules.hidden_texts("t0")
        params = [tsquery]
        if text_id is not None:
            filters += " AND h.text_id = %s"
            params.append(text_id)
        elif not every_version:
            filters += " AND t0.is_primary = 1"
        if act_id is not None:
            filters += " AND h.act_id = %s"
            params.append(act_id)
        sql = f"""SELECT u.*, a.display_address, a.title AS act_title, a.eli,
                         t.valid_from, t.text_type_label,
                         ts_headline('sejm', {self._UNIT_BODY.format(alias="u")},
                                     to_tsquery('sejm', %s),
                                     'StartSel={SNIPPET_OPEN}, StopSel={SNIPPET_CLOSE}, '
                                     'MaxWords=24, MinWords=10, ShortWord=1') AS snippet
                  FROM (SELECT h.id,
                               ts_rank({self._UNIT_VECTOR.format(alias="h")}, q.query) AS rank
                          FROM units h
                          JOIN act_texts t0 ON t0.id = h.text_id,
                               LATERAL (SELECT to_tsquery('sejm', %s) AS query) q
                         WHERE {self._UNIT_VECTOR.format(alias="h")} @@ q.query{filters}
                         ORDER BY rank DESC, h.id
                         LIMIT %s) hit
                  JOIN units     u ON u.id = hit.id
                  JOIN acts      a ON a.id = u.act_id
                  JOIN act_texts t ON t.id = u.text_id
                 ORDER BY hit.rank DESC, u.id"""
        return self.conn.execute(sql, [tsquery, *params, limit]).fetchall()

    def recent_runs(self, limit: int = 20) -> list[Row]:
        return self.conn.execute(
            "SELECT * FROM import_runs ORDER BY id DESC LIMIT %s", (limit,)
        ).fetchall()

    #: How a finished run says one artefact could not be had, where the run
    #: was fetching that artefact alone and so has no stage list of its own.
    #: The value is the `full_import.stage_names()` name, which is also what
    #: the cards of the state page key by.  The modules add the sentences of
    #: their own stages (`FAILURE_KEYS` of their vocabulary).
    _FAILURE_KEYS = {
        "tekst ujednolicony - nie odczytano": "ujednolicony",
    }

    def failed_stages(self, act_id: int, limit: int = 50) -> dict[str, dict]:
        """The most recent failure of each artefact this act is built from.

        An import that fails writes its reasons onto its run and then, as far
        as the rest of the interface is concerned, disappears: the act page
        reads `act_summary`, which counts what is *held*, so a stage that
        downloaded three PDFs and rejected all of them looks exactly like one
        nobody has ever asked for - "nie pobrano", with no way to the report
        that says why.  This is what lets a card say the attempt was made and
        point at it.

        Keyed by `full_import.stage_names()` name.  A staged run says which stage
        failed itself; a run fetching one artefact says so through
        `_FAILURE_KEYS`.  Newest first, and only the newest verdict per stage
        is kept - whether the failure still stands is a question about what is
        held, which the caller already knows.

        `"przerwane"` is collected beside `"error"` and marked `torn`, because
        the two are not the same claim.  A failure says an artefact could not
        be had; torn says a job was killed partway through rebuilding one that
        *is* there - so "is anything held" cannot be allowed to hide it.  See
        `jobs.aftermath._mark_torn` and `web.cards.material._with_failures`.
        """
        found: dict[str, dict] = {}
        rows = self.conn.execute(
            """SELECT id, finished_at, error, stats_json FROM import_runs
                WHERE act_id = %s AND status <> 'running'
                ORDER BY id DESC LIMIT %s""",
            (act_id, limit),
        ).fetchall()
        for row in rows:
            try:
                stats = json.loads(row["stats_json"] or "{}")
            except ValueError:
                continue
            if not isinstance(stats, dict):
                continue
            seen: list[tuple[str, str, list, bool]] = []
            for stage in stats.get("etapy") or []:
                if not isinstance(stage, dict):
                    continue
                state = stage.get("stan")
                if state in ("error", "przerwane"):
                    reasons = [
                        str(v) for value in (stage.get("liczby") or {}).values()
                        if isinstance(value, list) for v in value
                    ]
                    seen.append((str(stage.get("nazwa")), stage.get("nota") or "",
                                 reasons, state == "przerwane"))
            from .. import modules

            for key, stage_name in {**self._FAILURE_KEYS,
                                    **modules.vocabulary_dict("FAILURE_KEYS")}.items():
                if stats.get(key):
                    seen.append((stage_name, str(stats[key]),
                                 [str(v) for v in stats.get("odrzucone wydania") or []],
                                 False))
            for stage_name, note, reasons, torn in seen:
                found.setdefault(stage_name, {
                    "run_id": row["id"], "at": row["finished_at"],
                    "note": note or (row["error"] or ""), "reasons": reasons,
                    "torn": torn,
                })
        return found

    def stats(self) -> dict:
        def scalar(sql: str) -> int:
            return int(self.conn.execute(sql).fetchone()[0])

        return {
            "acts": scalar("SELECT COUNT(*) FROM acts"),
            "texts": scalar("SELECT COUNT(*) FROM act_texts"),
            "units": scalar("SELECT COUNT(*) FROM units"),
            "footnotes": scalar("SELECT COUNT(*) FROM footnotes"),
        }

    def count_units(self, text_ids: Sequence[int]) -> dict[int, int]:
        """How many units each version has.

        A page of versions wants 167 numbers and used to get them by loading
        every unit of every version - 355 088 rows to produce 167 counts.
        """
        if not text_ids:
            return {}
        marks = ",".join(["%s"] * len(text_ids))
        rows = self.conn.execute(
            f"""SELECT text_id, COUNT(*) AS units FROM units
                 WHERE text_id IN ({marks}) GROUP BY text_id""",
            list(text_ids),
        ).fetchall()
        counts = {r["text_id"]: r["units"] for r in rows}
        return {text_id: counts.get(text_id, 0) for text_id in text_ids}
