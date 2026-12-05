"""What the import *stored* of a text, in the shape the visual check compares.

Until now the check read nothing from the database: it set OCR against
`doc.lines`, which is what pdfplumber read, so a line the import then dropped,
filed as page furniture or left unattached was on both sides of the comparison.
This loads what is actually in `source_lines` and `units` - each line's text as
the PDF gave it, the role the parser gave it, where it sits on the page and
which unit it fed - so a gap between the page and the *database* can be seen.

`source_lines.text` is always the raw PDF text: a person's correction changes
the line's *reading* (which unit it opens, whether it is skipped), and the
corrected wording lives in the unit.  So a correction does not make the stored
text agree with the page; it makes a disagreement a decision rather than a
defect, and `corrected` is what lets the judgement say so.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field


@dataclass(slots=True)
class StoredLine:
    """One `source_lines` row."""

    ordinal: int
    page: int
    role: str
    text: str
    unit_id: int | None = None
    opened: list[int] = field(default_factory=list)
    #: `(x0, y0, x1, y1)` in PDF user space, origin bottom-left, or `None` for
    #: a text imported before the box was recorded.
    bbox: tuple[float, float, float, float] | None = None
    #: A person's decision touches this line or the unit it feeds.
    corrected: bool = False

    def box(self, page_height: float) -> tuple[float, float, float, float] | None:
        """`(x0, top, x1, bottom)` in top-down points, as the renderer's boxes are."""
        if self.bbox is None:
            return None
        x0, y0, x1, y1 = self.bbox
        return x0, page_height - y1, x1, page_height - y0


@dataclass(slots=True)
class StoredUnit:
    id: int
    unit_type: str
    number_raw: str | None
    citation: str | None


@dataclass(slots=True)
class StoredText:
    """Every line of one version, by page, and the units they fed."""

    lines_by_page: dict[int, list[StoredLine]] = field(default_factory=dict)
    units: dict[int, StoredUnit] = field(default_factory=dict)

    @property
    def lines(self) -> list[StoredLine]:
        return [ln for page in sorted(self.lines_by_page)
                for ln in self.lines_by_page[page]]

    def page_has_boxes(self, page: int) -> bool:
        """Whether the page can be judged against what is stored for it.

        All or nothing: a page with some lines unplaced would paint holes in
        the unread-ink layer exactly where it is looking.  A page with *no*
        stored line at all counts - in a text that has lines elsewhere - because
        that is what a page the import lost entirely looks like, and judging it
        is the point.  A text with no stored lines (a version imported before
        they were kept) has nothing to judge against.
        """
        return bool(self.lines_by_page) and all(
            ln.bbox is not None for ln in self.lines_by_page.get(page, ()))


def _opened(raw: str | None) -> list[int]:
    try:
        return [int(i) for i in json.loads(raw or "[]")]
    except (ValueError, TypeError):
        return []


def load_stored(db, text_id: int) -> StoredText:
    """The text as the import stored it: one query per table.

    Corrections come from the same `text_corrections` rows the parser replays,
    placed with the same `locate` on the stored lines, so "this line was
    corrected" means what it means to the import.  A unit-wording correction
    names no line, only the unit's citation, so it marks the units that carry
    that citation.
    """
    from ..corrections import locate, read_row

    text = db.get_text(text_id)
    out = StoredText()
    rows = db.get_source_lines(text_id)
    for row in rows:
        bbox = None
        if None not in (row["bbox_x0"], row["bbox_y0"], row["bbox_x1"], row["bbox_y1"]):
            bbox = (row["bbox_x0"], row["bbox_y0"], row["bbox_x1"], row["bbox_y1"])
        out.lines_by_page.setdefault(int(row["page"] or 0), []).append(StoredLine(
            ordinal=row["ordinal"], page=int(row["page"] or 0), role=row["role"],
            text=row["text"] or "", unit_id=row["unit_id"],
            opened=_opened(row["opened_ids"]), bbox=bbox))
    for row in db.conn.execute(
            "SELECT id, unit_type, number_raw, citation FROM units WHERE text_id = %s",
            (text_id,)):
        out.units[row["id"]] = StoredUnit(row["id"], row["unit_type"],
                                          row["number_raw"], row["citation"])

    if text is not None:
        scope_key = f"{text['text_type']}|{text['file_name']}"
        in_force = [read_row(r) for r in
                    db.corrections_in_force(text["act_id"], "text", scope_key)]
        if in_force:
            ordered = out.lines
            placement = locate(in_force, ordered)
            corrected_units: set[int] = set()
            for index in placement.by_index:
                line = ordered[index]
                line.corrected = True
                if line.unit_id is not None:
                    corrected_units.add(line.unit_id)
            cited = {c.citation for c in placement.wording if c.citation}
            corrected_units.update(
                u.id for u in out.units.values() if u.citation in cited)
            for line in ordered:
                if line.unit_id in corrected_units:
                    line.corrected = True
    return out
