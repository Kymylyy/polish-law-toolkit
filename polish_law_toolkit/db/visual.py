"""What the visual check (BETA) saw, page by page.

Part of `Database`; `db/__init__.py` says why it is a mixin.

Shaped after `audits.py`: a table of its own because `replace_checks` empties
`import_checks` on every verification and `outstanding_checks` counts what is
left in it.  Unlike an audit, a run here is one atomic measurement - cheap to
repeat, nothing to resume - so a new run replaces the old rows rather than
sitting beside them.
"""

from __future__ import annotations

from polish_law_toolkit.db.conn import Conn

import json
import zlib
from typing import Any, Mapping

from ..rows import now as _now

#: The columns that hold JSON, stored as text and parsed again on the way out.
_JSON_FIELDS = ("blobs", "ocr_missing", "ocr_extra", "numbers_missing")

#: Findings are a list and the character statistics a mapping, so an empty
#: value differs between the two.  Parsed with these as the default of a row
#: written before the columns existed.
_JSON_OBJECTS = {"findings": [], "chars": {}}

#: `ocr_status` of a page whose reading was left to a `wizualna` job.
PENDING = "w_kolejce"


class VisualQueries:
    conn: Conn

    def replace_page_visual(self, text_id: int, run_id: str, version: str,
                            pages: list[Mapping[str, Any]]) -> None:
        """Store one run's pages, discarding what an earlier run stored.

        Deleted first rather than upserted page by page: a re-run over a PDF
        with fewer analysable pages must not leave the old run's extra pages
        behind to be read as this run's.
        """
        self.conn.execute("DELETE FROM page_visual WHERE text_id = %s", (text_id,))
        self.merge_page_visual(text_id, run_id, version, pages)

    def merge_page_visual(self, text_id: int, run_id: str, version: str,
                          pages: list[Mapping[str, Any]]) -> None:
        """Store these pages over any earlier row for the same pages.

        For a person re-checking a few pages by hand: the rest of the version's
        pages keep what they had.
        """
        def as_json(page: Mapping[str, Any], name: str) -> str:
            return json.dumps(page.get(name) or [], ensure_ascii=False)

        for page in pages:
            self.conn.execute(
                """INSERT INTO page_visual
                   (text_id, run_id, page, ink_ratio, blobs_json, ocr_status,
                    ocr_missing_json, ocr_extra_json, numbers_missing_json,
                    visual_version, created_at,
                    findings_json, chars_json, ocr_method)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (text_id, page) DO UPDATE SET
                       run_id = excluded.run_id, ink_ratio = excluded.ink_ratio,
                       blobs_json = excluded.blobs_json,
                       ocr_status = excluded.ocr_status,
                       ocr_missing_json = excluded.ocr_missing_json,
                       ocr_extra_json = excluded.ocr_extra_json,
                       numbers_missing_json = excluded.numbers_missing_json,
                       visual_version = excluded.visual_version,
                       created_at = excluded.created_at,
                       findings_json = excluded.findings_json,
                       chars_json = excluded.chars_json,
                       ocr_method = excluded.ocr_method""",
                (text_id, run_id, int(page["page"]), float(page["ink_ratio"]),
                 as_json(page, "blobs"), page.get("ocr_status") or "pominieto",
                 as_json(page, "ocr_missing"), as_json(page, "ocr_extra"),
                 as_json(page, "numbers_missing"), version, _now(),
                 as_json(page, "findings"),
                 json.dumps(page.get("chars") or {}, ensure_ascii=False),
                 page.get("ocr_method")))

    def get_page_visual(self, text_id: int) -> list[dict[str, Any]]:
        """Every stored page of this version, in page order, JSON parsed."""
        out = []
        for row in self.conn.execute(
                "SELECT * FROM page_visual WHERE text_id = %s ORDER BY page",
                (text_id,)):
            item = dict(row)
            for name in _JSON_FIELDS:
                raw = item.pop(f"{name}_json", None)
                item[name] = json.loads(raw) if raw else []
            for name, empty in _JSON_OBJECTS.items():
                raw = item.pop(f"{name}_json", None)
                item[name] = json.loads(raw) if raw else type(empty)()
            out.append(item)
        return out

    def has_page_visual(self, text_id: int) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM page_visual WHERE text_id = %s LIMIT 1",
            (text_id,)).fetchone() is not None

    def visual_summary(self, act_id: int) -> list[dict[str, Any]]:
        """What was looked at, per stored version of an act that has a PDF.

        One row per `act_texts` row that is not derived and has a file, whether
        or not a page of it was ever looked at: the panel has to say "nothing
        yet" for those, and a join that dropped them could not.  The versions
        are a *set* and not one value because `merge_page_visual` stamps only
        the pages of a partial run, so a text can carry two readers' work.
        """
        rows = self.conn.execute(
            "SELECT t.id AS text_id, t.file_name, t.text_type, t.kind, "
            "       t.text_type_label, t.valid_from, t.page_count, "
            "       COUNT(v.id) AS pages, "
            "       string_agg(DISTINCT v.visual_version, ',') AS versions, "
            "       MIN(v.created_at) AS first_at, MAX(v.created_at) AS last_at, "
            "       COUNT(*) FILTER (WHERE v.ocr_status = 'ok') AS ocr_ok, "
            "       COUNT(*) FILTER (WHERE v.ocr_status = 'w_kolejce') AS ocr_pending "
            "FROM act_texts t LEFT JOIN page_visual v ON v.text_id = t.id "
            "WHERE t.act_id = %s AND t.file_name IS NOT NULL AND t.file_name != '' "
            "  AND t.source_format != 'derived' "
            "  AND t.kind IS DISTINCT FROM 'unified_archive' "
            "GROUP BY t.id ORDER BY t.is_primary DESC, t.text_type",
            (act_id,)).fetchall()
        return [{**dict(row),
                 "versions": sorted(filter(None, (row["versions"] or "").split(",")))}
                for row in rows]

    # ------------------------------------------------------- reading queue

    def pending_ocr_pages(self, text_id: int) -> list[int]:
        """The pages of this version whose reading is still to be done."""
        return [row[0] for row in self.conn.execute(
            "SELECT page FROM page_visual WHERE text_id = %s AND ocr_status = %s "
            "ORDER BY page", (text_id, PENDING))]

    def acts_with_pending_ocr(self) -> list[int]:
        """Every act that holds a page waiting to be read, lowest id first.

        What the library-wide backlog job walks: the pages are found by their
        status rather than remembered anywhere, so a server restarted with the
        queue half done loses nothing.
        """
        return [row[0] for row in self.conn.execute(
            "SELECT DISTINCT t.act_id FROM page_visual v "
            "JOIN act_texts t ON t.id = v.text_id "
            "WHERE v.ocr_status = %s ORDER BY t.act_id", (PENDING,))]

    def settle_pending_ocr(self, text_id: int, status: str) -> int:
        """Give up on the pages still waiting, saying why (`blad`, `niedostepny`).

        For a file that is no longer there to be read: left as it was, the
        check would say "queued" about work nobody can ever do.
        """
        cur = self.conn.execute(
            "UPDATE page_visual SET ocr_status = %s "
            "WHERE text_id = %s AND ocr_status = %s", (status, text_id, PENDING))
        return cur.rowcount

    def visual_run_waiting(self, act_id: int) -> bool:
        """Is a `wizualna` job queued or running that will read this act's pages?

        Either the act's own, or the library-wide backlog run (`target`
        `wizualna:zalegle`, which belongs to no act).  What tells "queued" from
        "queued, but nothing is going to do it" - the state a restarted server
        leaves behind.
        """
        return self.conn.execute(
            "SELECT 1 FROM import_runs WHERE status = 'running' "
            "AND job = 'wizualna' AND (act_id = %s OR target = 'wizualna:zalegle') "
            "LIMIT 1", (act_id,)).fetchone() is not None

    # ------------------------------------------------------------ OCR cache

    def get_page_ocr(self, sha256: str, page: int, dpi: int,
                     engine: str) -> list[list[Any]] | None:
        """Words Tesseract read from this page of this file, or `None`."""
        row = self.conn.execute(
            "SELECT words FROM page_ocr "
            "WHERE sha256 = %s AND page = %s AND dpi = %s AND engine = %s",
            (sha256, page, dpi, engine)).fetchone()
        if row is None:
            return None
        return json.loads(zlib.decompress(row[0]))

    def put_page_ocr(self, sha256: str, page: int, dpi: int, engine: str,
                     words: list[list[Any]]) -> None:
        blob = zlib.compress(
            json.dumps(words, ensure_ascii=False,
                       separators=(",", ":")).encode("utf-8"))
        self.conn.execute(
            "INSERT INTO page_ocr "
            "(sha256, page, dpi, engine, words, created_at) "
            "VALUES (%s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (sha256, page, dpi, engine) DO UPDATE SET "
            "words = excluded.words, created_at = excluded.created_at",
            (sha256, page, dpi, engine, blob, _now()))
