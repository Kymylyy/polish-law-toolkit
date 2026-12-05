"""Turning stored rows into what a template can print.

These are registered as Jinja globals, so a template calls them by name.  They
are here rather than inside `create_app` because none of them needs a request,
a database or a setting: given a row, each returns markup.

`nest` is the interesting one - it turns the flat rows of the `units` table
back into the tree every template walks.
"""

from __future__ import annotations

from polish_law_toolkit.db._row import Row

import json
from difflib import SequenceMatcher
from dataclasses import dataclass, field
from markupsafe import Markup, escape
from urllib.parse import quote
from typing import Any, Iterable

from ..db import Database
from ..db.read import SNIPPET_CLOSE, SNIPPET_OPEN
from ..diffing import STRUCTURAL, direction_of
from ..evidence import CONTEXT_WINDOW, unit_windows
from ..provenance import UNKNOWN_VERSION
from ..text import day_before
from ..words import content, cut_points, plural  # re-exported: a Jinja global

from .formulas import formula_latex, shown_text
from .paging import CONTEXT_UNIT_LIMIT


@dataclass
class Node:
    """A unit plus its children, as the templates want it."""

    row: Row
    children: list["Node"] = field(default_factory=list)

    def __getitem__(self, key: str) -> Any:
        return self.row[key]


def nest(rows: Iterable[Row]) -> list[Node]:
    """Rebuild the tree from rows ordered by ``seq``."""
    nodes: dict[int, Node] = {}
    roots: list[Node] = []
    for row in rows:
        node = Node(row)
        nodes[row["id"]] = node
        parent = nodes.get(row["parent_id"])
        (parent.children if parent else roots).append(node)
    return roots


#: How much of the page to show above the line, in points, so the passage is not
#: jammed against the top edge of the viewer.
PDF_HEADROOM = 90


def eksport(request) -> bool:
    """Whether this page is being written to a file rather than served.

    Read off the query rather than passed down, because it was passed down by
    two route handlers out of fourteen - `text_view` and `review_view`, the
    two the export originally rendered - and every other template that asked
    `export_mode` got an undefined name, which Jinja reads as false.  So the
    status strip's four-second poll shipped on sixteen hundred pages of the
    module's export, where there is no server to poll and never will be, while
    three docstrings said the export carries no JavaScript.
    """
    params = getattr(request, "query_params", {})
    return bool(params.get("export"))


def tryb_ocen(request) -> str:
    """Whether a verdict can be recorded on this page, and how.

    "serwer" is the running application - a form posts and the server answers;
    "brak" is the single-text export (`GET /export.zip`), which carries no
    JavaScript at all and so can honestly offer no buttons.  A module that
    writes pages to a file of its own with forms that are recorded some other
    way names a third state by replacing this global (`Module.jinja_globals`).

    Read off the query rather than passed down through every route, because
    the routes that render verdict forms are several modules and only two of
    them ever knew about the export.
    """
    params = getattr(request, "query_params", {})
    return "brak" if params.get("export") else "serwer"


def pdf_fragment(diff) -> str:
    """The `#...` part of a link that opens the source PDF at this difference.

    `page=` is honoured by every PDF viewer.  `zoom=scale,left,top` scrolls to
    the passage and is honoured by Chrome, Edge and pdf.js.  `search=` is honoured
    by pdf.js and Acrobat but ignored by Chrome, so it is a bonus rather than the
    mechanism - the card also prints the phrase, so Ctrl+F always works.
    """
    page = diff["page"] or 1
    parts = [f"page={page}"]
    top, left = diff["line_y1"], diff["line_x0"]
    if top is not None and left is not None:
        parts.append(f"zoom=140,{max(0, int(left) - 30)},{int(top) + PDF_HEADROOM}")
    phrase = search_phrase(diff["source_text"])
    if phrase:
        parts.append("search=" + quote(phrase))
    return "#" + "&".join(parts)


def _column(row, name: str):
    """One column of a row that may predate it."""
    try:
        return row[name]
    except (KeyError, IndexError):
        return None


def search_phrase(source_text: str | None, words: int = 6) -> str:
    """A few words of the fragment, for the viewer's find box."""
    tokens = [t for t in (source_text or "").split() if any(c.isalnum() for c in t)]
    return " ".join(tokens[:words])


def line_hit(line_text: str | None, source_text: str | None) -> bool:
    """Is this the PDF line the difference is about?

    A structural finding quotes a whole line verbatim, so equality settles it -
    but only once the spacing a PDF strews through a line is normalised.  A
    textual one quotes a fragment of a line ("gospodar- ki"), hence the second
    test.
    """
    if not line_text or not source_text:
        return False
    line, wanted = " ".join(line_text.split()), " ".join(source_text.split())
    return line == wanted or (len(wanted) > 3 and wanted in line)


def mark_target(diff, unit) -> str:
    """The passage to mark inside the provision, as the database holds it.

    Marked only where it appears verbatim (`_marked`), so a kind whose finding
    cannot be pointed at a stretch of stored text simply marks nothing.
    """
    kind = diff["kind"]
    if direction_of(kind) == "pdf_has":
        # What the program left out is not in the provision, by definition;
        # the card says where it would have stood instead of marking a wording
        # that is not there.
        return ""
    if kind == "unit_ending":
        # The finding *is* the ending, and it quotes exactly this much of it.
        text = (unit["text"] or "").strip() if unit is not None else ""
        return text[-40:]
    if kind in STRUCTURAL:
        return diff["source_text"] or ""
    # A textual kind: `stored_text` is the wording the database holds, which is
    # the wording standing in front of the reader.
    return diff["stored_text"] or ""


def frame_of(diff) -> str:
    """The box of the difference's line as `ramka=` carries it, or "" when the
    act was read before line positions were kept."""
    box = [_column(diff, name) for name in ("line_x0", "line_y0", "line_x1", "line_y1")]
    if any(v is None for v in box):
        return ""
    return ",".join(f"{v:.1f}" for v in box)


def target_ordinal(diff, window) -> int | None:
    """The one line of the window a difference is about.

    By position on the page where both sides know it: the difference carries
    the box of its line, and so does every line of the window, so the match is
    exact and a heading repeated on twenty pages marks only the page in
    question.  By words otherwise (an act read before positions were kept), and
    then the first line that says it - a short line like "Art. 5" would
    otherwise light every row that happens to contain it.
    """
    rows = [w for w in (window or ()) if isinstance(w, dict) and "ordinal" in w]
    wanted_x, wanted_y = _column(diff, "line_x0"), _column(diff, "line_y1")
    if wanted_x is not None and wanted_y is not None:
        for w in rows:
            if (w.get("y1") is not None and w.get("x0") is not None
                    and w["page"] == diff["page"]
                    and abs(w["y1"] - wanted_y) < .6 and abs(w["x0"] - wanted_x) < .6):
                return w["ordinal"]
    for w in rows:
        if line_hit(w["text"], diff["source_text"]):
            return w["ordinal"]
    return None


def gap_neighbours(window, target: int | None) -> tuple[dict | None, dict | None]:
    """The nearest lines that reached a provision before and after the target.

    For a passage the program left out, these are the two places it would have
    stood between - which is all "poprzedni / następny" can usefully mean for
    it.  `None` where the window ends before a provision does.
    """
    rows = [w for w in (window or ()) if isinstance(w, dict) and "ordinal" in w]
    if target is None:
        return None, None
    before = next((w for w in reversed(rows) if w["ordinal"] < target and w["unit"]), None)
    after = next((w for w in rows if w["ordinal"] > target and w["unit"]), None)
    return before, after


_SAYS_LIMIT = 400


def _shorten(text: str, limit: int = _SAYS_LIMIT) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def _sentence(text: str) -> str:
    text = (text or "").strip()
    return text[:1].upper() + text[1:] + ("" if text.endswith((".", "!", "?", "”")) else ".")


def diagnosis(diff, direction: str, structural: bool) -> Markup:
    """What is wrong, in the reader's words, with the direction named.

    "Which side has it" is the first thing a reviewer wants and the last thing
    the two raw texts give them, so each class of finding says it in full
    sentences, quoting the passage on the side that holds it.  A wording
    difference is the exception: there the words themselves are the answer,
    marked by `word_diff` under a legend.
    """
    source, stored = diff["source_text"] or "", diff["stored_text"] or ""
    page = diff["page"]
    parts: list[Markup] = []

    def quoted(text: str) -> Markup:
        return Markup("<em>„") + escape(_shorten(text)) + Markup("”</em>")

    if direction == "changed" and not structural:
        parts.append(Markup(
            "W PDF-ie i w programie stoi ten sam fragment, ale zapisany nieco inaczej. "
            "<del>Przekreślone na czerwono</del> to brzmienie z PDF-u, "
            "<ins>zielone</ins> to brzmienie zapisane w programie: ")
            + word_diff(source, stored))
    elif direction == "pdf_has":
        if source:
            parts.append(Markup("W PDF-ie na s. %s stoi: " % escape(page)) + quoted(source) + Markup("."))
        parts.append(escape(_sentence(stored)) if structural and stored
                     else Markup("W programie tego tekstu nie ma."))
    elif direction == "program_has":
        if stored:
            parts.append(Markup("W programie stoi: ") + quoted(stored) + Markup("."))
        if source:
            parts.append(Markup("W PDF-ie (s. %s) w tym miejscu stoi: " % escape(page)) + quoted(source) + Markup("."))
        else:
            parts.append(Markup("W PDF-ie na s. %s w tym miejscu tego nie ma." % escape(page)))
    else:
        if source:
            parts.append(Markup("W PDF-ie na s. %s: " % escape(page)) + quoted(source) + Markup("."))
        if stored:
            parts.append(escape(_sentence(stored)))
    return Markup("").join(Markup("<span>") + p + Markup("</span> ") for p in parts)


def _diff_context(db: Database, diffs, units: dict, text_id: int) -> dict:
    """For each provision with a difference: its whole text, and its neighbours.

    A difference is rarely judgeable on its own - you need the provision it sits
    in, and often the ones on either side, to say whether the database is right.

    The PDF side of that is a window of source lines in *file* order, not the
    lines of the provision's own subtree.  The difference between the two is the
    whole point: `art. 150` of the CIT reads as truncated because the `Oddział 2`
    heading above it was dropped and its title glued on, and a view assembled
    from units cannot show a line that reached no unit.
    """
    by_seq = sorted(units.values(), key=lambda r: r["seq"])
    position = {row["id"]: i for i, row in enumerate(by_seq)}
    # `related_unit_id` (set on a `reattached` finding) names the unit the line's
    # indentation first pointed to - a reviewer needs its context too, to weigh
    # the repair against the reading it replaced.
    unit_ids = sorted({
        uid
        for d in diffs
        for uid in (d["unit_id"], d["related_unit_id"])
        if uid is not None
    })

    lines: dict[int, list] = {}
    for row in db.get_source_lines_for_units(unit_ids):
        lines.setdefault(row["unit_id"], []).append(row)

    # One ranged query for every card on the page, rather than one per unit.
    # A provision's lines can be non-contiguous - a running head or a footnote
    # falls between them - so the span is min to max and `unit_windows` elides
    # the middle when that turns out to be long.
    spans = [
        (min(row["ordinal"] for row in rows) - CONTEXT_WINDOW,
         max(row["ordinal"] for row in rows) + CONTEXT_WINDOW)
        for rows in lines.values() if rows
    ]
    windows = unit_windows(
        db.get_source_lines_in_spans(text_id, spans), units, lines)

    # A single unit's own lines are rarely enough to judge a difference - a
    # punkt torn out of its enumeration reads as an isolated sentence.  The
    # parent that holds it (the ustęp, or the unit itself when it has none) is
    # what the text page renders as one piece, so that is shown here too.
    container_ids = sorted({
        (units[uid]["parent_id"] or uid) if units.get(uid) else uid
        for uid in unit_ids
    })
    containers: dict[int, dict] = {}
    for container_id in container_ids:
        subtree = db.get_subtree(container_id)
        # A containing provision is context, and context has a size past which
        # it stops being context.  `art. 16 ust. 1` of the CIT holds a few
        # thousand units, so rendering it whole - twice, once as source lines
        # and once as a tree - put megabytes behind a single closed
        # `<details>`, on every card that happened to sit inside it.  Past the
        # cap the difference's own unit is shown instead, which is what the
        # two columns above it already say and is at least readable.
        if len(subtree) > CONTEXT_UNIT_LIMIT:
            containers[container_id] = {
                "node": None, "too_big": len(subtree),
                "outline": _outline(subtree, container_id)}
            continue
        tree = nest(subtree)
        containers[container_id] = {
            "node": tree[0] if tree else None, "too_big": 0,
        }

    context: dict[int, dict] = {}
    for unit_id in unit_ids:
        i = position.get(unit_id)
        unit = units.get(unit_id)
        container_id = (unit["parent_id"] or unit_id) if unit else unit_id
        context[unit_id] = {
            "unit": unit,
            "window": windows.get(unit_id, []),
            "before": by_seq[i - 1] if i is not None and i > 0 else None,
            "after": by_seq[i + 1] if i is not None and i + 1 < len(by_seq) else None,
            "container": containers.get(container_id),
        }
        outline = (context[unit_id]["container"] or {}).get("outline")
        if outline:
            context[unit_id]["here_child"] = outline["parent_of"].get(unit_id)
    return context


#: How many direct children of an oversized provision `_outline` lists.
OUTLINE_LIMIT = 40


def _outline(subtree: list, container_id: int) -> dict:
    """A provision too big to render, as a table of contents of its direct children.

    The reviewer of a difference needs to know *where* in the big provision it
    sits and what is around it, not all 251 parts; "otwórz go osobno" answered
    neither without leaving the card.  Each child carries how many parts it holds,
    and `parent_of` maps every unit to the child of the container it lies under,
    so the card can mark the one the difference is in.
    """
    root = next(r for r in subtree if r["id"] == container_id)
    parent_of: dict[int, int] = {}
    size: dict[int, int] = {}
    for row in subtree:
        if row["id"] == container_id:
            continue
        top = (row["id"] if row["parent_id"] == container_id
               else parent_of.get(row["parent_id"]))
        parent_of[row["id"]] = top
        size[top] = size.get(top, 0) + 1
    children = [{"row": r, "parts": size.get(r["id"], 1) - 1}
                for r in subtree if r["parent_id"] == container_id]
    return {"root": root, "children": children[:OUTLINE_LIMIT],
            "more": max(len(children) - OUTLINE_LIMIT, 0), "parent_of": parent_of}


def visual_cards(db: Database, text_id: int, findings: list[dict],
                 role_labels: dict[str, str] | None = None) -> list[dict]:
    """Each visual finding as a card: what the database holds around it.

    The same evidence a difference card shows (`_diff_context`): the file's
    lines around the one the finding is about, each with the provision it
    reached, and that provision as it stands in the database.  A finding said
    "„3” (92%)" and "13 — 13) ubezpieczycielu…" before, which was not enough to
    tell whether the OCR or the import was wrong.

    `d` is the finding shaped as a difference for `_diff_evidence.cols`: the
    stored line is its `source_text`, so `line_hit` marks that line.  `where`
    says what became of the line - in a provision, set aside (with its role),
    in no provision, or no stored line at all (text the OCR saw outside every
    stored line).
    """
    from ..corrections import OUTSIDE_THE_TEXT

    units = {row["id"]: row for row in db.get_units(text_id)}
    ordinals = sorted({f["ordinal"] for f in findings if f.get("ordinal") is not None})
    around = db.get_source_lines_in_spans(
        text_id, [(o - CONTEXT_WINDOW, o + CONTEXT_WINDOW) for o in ordinals]) if ordinals else []
    by_ordinal = {row["ordinal"]: row for row in around}

    shaped = []
    for f in findings:
        line = by_ordinal.get(f.get("ordinal"))
        unit_id = line["unit_id"] if line is not None else f.get("unit_id")
        d = {"kind": f["kind"], "unit_id": unit_id, "related_unit_id": None,
             "page": f["page"], "source_text": line["text"] if line is not None else "",
             "stored_text": ""}
        role = (role_labels or {}).get(line["role"], line["role"]) if line is not None else ""
        if line is None:
            where = {"state": "outside"}
            d["stored_text"] = "(import nie zapisał w tym miejscu żadnego wiersza)"
        elif line["role"] in OUTSIDE_THE_TEXT:
            where = {"state": "set_aside", "role": role}
            d["stored_text"] = f"(wiersz pominięty przy imporcie — {role}; nie ma go w żadnym przepisie)"
        elif unit_id is None:
            where = {"state": "orphan", "role": role}
            d["stored_text"] = "(wiersz nie trafił do żadnego przepisu)"
        else:
            where = {"state": "unit"}
        shaped.append((f, d, line, where))

    context = _diff_context(db, [d for _f, d, _l, _w in shaped if d["unit_id"] is not None],
                            units, text_id)
    cards = []
    for f, d, line, where in shaped:
        unit = units.get(d["unit_id"])
        if d["unit_id"] is not None and d["unit_id"] in context:
            ctx = context[d["unit_id"]]
        else:
            # No provision to hang the window on: the lines either side of the
            # finding's own, in file order, each with where it went.
            window = []
            if line is not None:
                window = [{"ordinal": row["ordinal"], "page": row["page"],
                           "role": row["role"], "text": row["text"],
                           "unit": units.get(row["unit_id"]),
                           "in_unit": row["ordinal"] == line["ordinal"], "gap": 0}
                          for row in around
                          if abs(row["ordinal"] - line["ordinal"]) <= CONTEXT_WINDOW]
            ctx = {"unit": None, "window": window, "before": None, "after": None,
                   "container": None}
        cards.append({"f": f, "d": d, "ctx": ctx, "where": where,
                      "citation": unit["citation"] if unit else None,
                      "path": unit["path"] if unit else None})
    return cards


#: Both of these now live in `polish_law_toolkit.text`, because the model-reading code
#: needs them and must not import a module full of FastAPI routes to get at two
#: pure functions.  The old names stay so nothing else in this file moves.
_day_before = day_before


_wording = content


def word_diff(before: str, after: str) -> Markup:
    """Two wordings as one passage, with what went and what came marked.

    Whole-block comparison is enough when the two sides are unrelated, which is
    how the import review uses it.  Here they are the same provision a moment
    apart, and a reviewer needs to see *which words moved* - often two words in
    a long sentence.

    Rendered as slices of the original text rather than re-joined tokens, so
    spacing and punctuation survive; `cut_points` exists for exactly this.
    """
    left_words, left_cuts = cut_points(before or "")
    right_words, right_cuts = cut_points(after or "")
    # Compared case-insensitively so a capitalisation change still lines up
    # rather than reporting the whole sentence as replaced.
    matcher = SequenceMatcher(
        None, [w.lower() for w in left_words], [w.lower() for w in right_words],
        autojunk=False,
    )
    out: list[str] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        old = (before or "")[left_cuts[i1]:left_cuts[i2]] if i2 > i1 else ""
        new = (after or "")[right_cuts[j1]:right_cuts[j2]] if j2 > j1 else ""
        if tag == "equal":
            out.append(escape(new or old))
            continue
        if old:
            out.append(f"<del>{escape(old)}</del>")
        if new:
            out.append(f"<ins>{escape(new)}</ins>")
    return Markup("".join(out))


def _marked(text: str, highlight: str | None) -> Markup:
    """One stretch of a provision's text, with the passage under review marked.

    Verbatim or not at all, for the same reason a fraction block is: a fragment
    that no longer appears as recorded most likely belongs to a wording since
    changed, and guessing where it went would mark the wrong words.
    """
    if not highlight:
        return escape(text)
    idx = text.find(highlight)
    if idx == -1:
        return escape(text)
    return (escape(text[:idx]) + Markup("<mark>") + escape(highlight)
            + Markup("</mark>") + escape(text[idx + len(highlight):]))


def render_unit_text(text: str | None, blocks_json: str | None,
                     highlight: str | None = None) -> Markup:
    """A unit's own text, with any fraction formula it contains typeset.

    `text` stays a single linear string everywhere else (FTS, diffing, the
    exported plain-text views) - `blocks_json` (the unit's `blocks` column,
    JSON) is consulted only here, to swap the exact linear rendering of a
    fraction for a two-line one, as the PDF prints it.  A block whose recorded
    text no longer appears verbatim - most likely a later change that
    reworded the provision - is left as plain text rather than guessed at.
    """
    if not text:
        return Markup("")
    blocks = json.loads(blocks_json) if blocks_json else []
    matches: list[tuple[int, dict, str, str]] = []
    for block in blocks:
        if not block.get("text"):
            continue
        made = formula_latex(block)
        if made is None:
            continue
        idx = text.find(block["text"])
        if idx != -1:
            matches.append((idx, block, *made))
    matches.sort(key=lambda m: m[0])

    out: list[Markup] = []
    pos = 0
    for idx, block, latex, closing in matches:
        if idx < pos:
            continue  # a later formula overlapping one already placed
        out.append(_marked(text[pos:idx], highlight))
        out.append(_formula_span(block, latex, closing))
        pos = idx + len(block["text"])
    out.append(_marked(text[pos:], highlight))
    return Markup("").join(out)


def _formula_span(block: dict, latex: str, closing: str) -> Markup:
    """One formula as the element `/static/formulas.js` hands to KaTeX.

    The element's own content is what a page without the script shows - the
    static export carries none, and neither does a browser that blocked it: a
    fraction as the CSS numerator-over-rule it always was, a stacked formula as
    its linear text.  The sentence's closing punctuation stays outside, as it
    does in the editor export (`formulas.py`).
    """
    shown = shown_text(block, closing)
    if block["kind"] == "fraction":
        numerator, denominator, tail = block["parts"]
        inner = (Markup('<span class="frac"><span class="frac-num">%s</span>'
                        '<span class="frac-den">%s</span></span>%s')
                 % (numerator.rstrip(" .,;:"), denominator.rstrip(" .,;:"),
                    tail.rstrip(" .,;:")))
    else:
        inner = escape(shown)
    return (Markup('<span class="tex" data-latex="%s">') % latex + inner
            + Markup("</span>") + escape(closing))


def _field(node: Any, name: str) -> Any:
    """One unit's field, whether `node` is a `Row`/`Node` (subscript
    only) or a `redline.Unit`/`RenderNode` (attribute only) - the same two
    shapes Jinja's own `.` already papers over via `environment.getattr`."""
    try:
        return node[name]
    except TypeError:
        return getattr(node, name)


def unit_marker(node: Any) -> str:
    """The label printed before a unit: "Art. 4.", "§ 2.", "3)", "–", ...

    One function rather than three copies - `_units.html` and `_redline.html`
    each carried their own macro, and `export.py` its own Python function,
    and they had already drifted: only `_units.html`'s knew `annex` prints
    its own `label` rather than falling through to the same thing by
    accident.  Takes both shapes a unit comes in - a `Row`/`Node`
    (subscript) or a `redline.Unit`/`RenderNode` (attribute).
    """
    unit_type = _field(node, "unit_type")
    if unit_type == "article":
        return f"Art. {_field(node, 'number')}."
    if unit_type == "paragraph":
        return f"§ {_field(node, 'number')}."
    if unit_type == "section":
        return f"{_field(node, 'number')}."
    if unit_type in ("point", "letter"):
        return f"{_field(node, 'number')})"
    if unit_type == "tiret":
        return "–"
    if unit_type == "double_tiret":
        return "– –"
    if unit_type == "interlude":
        return ""
    return _field(node, "label")


def field_diff(unit, mark, field_name: str, current: str | None) -> Markup:
    """One field of a provision in `_redline.html`: plain, or a tracked change.

    Wrapped in `<del>`/`<ins>` only for the field a `redline.Mark` actually
    records a change on - every other field renders exactly as
    `render_unit_text` would, so it looks the same in the "przed", "zmiany"
    and "po" views; only the CSS on the container tells those apart, by
    hiding `del` or `ins` (see `.view-przed`/`.view-po` in `base.html`).
    """
    blocks_json = json.dumps(unit.blocks) if getattr(unit, "blocks", None) else None
    change = next((c for c in mark.changes if c.field == field_name), None) if mark else None
    if change is None:
        return render_unit_text(current, blocks_json)
    return word_diff(change.before, change.after)


def check_value(value) -> str:
    """`import_checks.value` as a person reads it.

    Stored as a REAL for every check, which is right for `coverage` (a ratio)
    and misleading for the fifteen that count things: rendered naively, 13 046
    unaccounted lines print as `1.305e+04`.  Counts come back as counts.
    """
    if value is None:
        return ""
    number = float(value)
    if number.is_integer() and abs(number) >= 1:
        return f"{int(number):,}".replace(",", " ")
    return f"{number:.4g}"


def script_version(recorded: str | None, current: str | None = None) -> Markup:
    """Which script produced something, including when that is not known.

    Three cases, and they must not look alike.  A stamp equal to today's is a
    number and nothing more.  An older stamp is a number with today's beside
    it, because "0.9.0" alone tells a reader nothing unless they happen to know
    what is current.  **No stamp at all is a sentence, not a number**: it means
    the artefact was written before its stage recorded anything, and a reader
    must not be able to mistake that for "fine" or for "old".

    This is the whole reason the filter exists.  The templates used to write
    `{% if text.parser_version %}...{% endif %}` and `or '—'`, which hid the
    unknown case and dressed it as "nothing to report" - two different ways of
    answering a question by not answering it.
    """
    if not recorded:
        return Markup(
            '<span class="muted" title="Ten wynik powstał, zanim program zaczął '
            'zapisywać swoją wersję — nie wiadomo, czy jest aktualny.">'
            '{}</span>').format(UNKNOWN_VERSION)
    if current is None or recorded == current:
        return Markup('<span class="mono">{}</span>').format(recorded)
    return Markup(
        '<span class="mono uwaga" title="Program zmienił się od tego zapisu.">'
        '{}</span> <span class="muted">(bieżąca {})</span>'
    ).format(recorded, current)


def snippet_html(raw: str | None) -> Markup:
    """A search snippet as safe HTML: the text escaped, the hits in `<mark>`.

    `Database.search` marks hits with control characters because the text
    around them is raw unit text; escaping the whole string and only then
    turning the markers into tags is what keeps a provision that quotes
    `<script>` from becoming one.
    """
    text = str(escape(raw or ""))
    return Markup(text.replace(SNIPPET_OPEN, "<mark>").replace(SNIPPET_CLOSE, "</mark>"))
