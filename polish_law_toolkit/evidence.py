"""Why a check failed, in enough detail to settle it.

A check that reports "1 spadek numeracji, np. Art. 140 → Art. 14zo" has told
nobody anything: two labels cannot say whether the parser invented an article,
lost one, or - the usual answer in an act that quotes another - correctly read a
quoted article of the other act and then filed it as an article of this one.
Settling that needs the source lines, what the database made of them, and the
page they came from.

That is what these build.  They sat in `web/app.py`, which meant the
command line could not show what the review screen shows - and `cmd_verify`
grew a hundred lines of its own reading instead, which is the split this
module exists to close.  Nothing here renders anything: each returns plain
dictionaries, and the template decides what a card looks like.
"""

from __future__ import annotations

import json
from typing import Any, Sequence

from .db import Database
from .db.versions import named_key
from .corrections import anchor_of
from .diffing import load_opened, orphans
from .provenance import CHECKS_VERSION, UNKNOWN_VERSION
from .verify.content import _check_parser_freshness
from .verify.labels import ASSEMBLED_ON_READ
from .verify import (CHECK_HELP, CHECK_LABELS, Check, article_order_breaks,
                     verify_against_history, verify_corrections)

#: How many source lines of an article the numbering view prints before it
#: elides the middle.  `art. 140` of the act below runs twelve pages; what
#: settles a numbering break is its opening and its ending, not the eleven
#: pages between them.
NUMBERING_SOURCE_HEAD = 12
NUMBERING_SOURCE_TAIL = 8

#: How many PDF lines either side of the descending header the view shows, in
#: file order and with the unit each one fed.  This is the part that actually
#: explains a break: `Art. 14zo` falling after `Art. 140` reads as nonsense
#: until you see the two lines above it are a `Rozdział 1c` heading inside a
#: quoted change.
NUMBERING_WINDOW = 7

#: How many PDF lines either side of a provision the review card shows, in file
#: order.  Same idea as `NUMBERING_WINDOW` and for the same reason: what settles
#: a difference is usually a line the parser filed somewhere else, or nowhere,
#: and neither is visible in a view built out of one unit's own lines.
CONTEXT_WINDOW = 6

#: How long that window may run before its middle is elided.  A provision can
#: hold a page of text; the reader needs its opening and its ending, not the
#: forty lines between them.
CONTEXT_SPAN_LIMIT = 40


def unit_windows(lines: Sequence, units: dict, own: dict) -> dict[int, list[dict]]:
    """Per provision: the PDF lines it was built from, and what sits either side.

    `lines` is the sequence already read for the span around every provision
    asked about, `own` maps a unit id to the lines filed under it.  What comes
    back is what `_line_window` returns for a numbering break, one entry per
    line, in file order and across unit boundaries - so a line that reached the
    wrong unit, or no unit at all, is shown as what it is rather than dropped.

    `in_unit` rather than `here`: the review page keys its context by provision,
    and one provision carries many differences, so which *line* a card is about
    is the template's question, not this one's.
    """
    at = {line["ordinal"]: i for i, line in enumerate(lines)}

    def where(line, name):
        # Absent on a row that predates line positions; the card then finds
        # its line by the words instead (`web.rendering.target_ordinal`).
        try:
            return line[name]
        except (KeyError, IndexError):
            return None

    def shown(line) -> dict:
        return {
            "ordinal": line["ordinal"], "page": line["page"],
            "role": line["role"], "text": line["text"],
            "unit": units.get(line["unit_id"]),
            "in_unit": False, "gap": 0,
            "x0": where(line, "bbox_x0"), "y1": where(line, "bbox_y1"),
        }

    out: dict[int, list[dict]] = {}
    for unit_id, unit_lines in own.items():
        ordinals = [line["ordinal"] for line in unit_lines]
        if not ordinals:
            continue
        first, last = min(ordinals), max(ordinals)
        i = at.get(first)
        j = at.get(last)
        if i is None or j is None:
            continue
        window = [shown(line) for line in lines[max(0, i - CONTEXT_WINDOW): j + CONTEXT_WINDOW + 1]]
        mine = set(ordinals)
        for entry in window:
            entry["in_unit"] = entry["ordinal"] in mine
        half = CONTEXT_SPAN_LIMIT // 2
        out[unit_id] = [
            entry["line"] if entry["gap"] == 0 else {"gap": entry["gap"]}
            for entry in elide(window, half, half)
        ]
    return out


def numbering_evidence(db: Database, text_id: int) -> list[dict]:
    """Every article-numbering break, with the PDF behind it and the text it made.

    `article_order` reported "1 spadek numeracji, np. Art. 140 → Art. 14zo" and
    offered a `<details>` repeating exactly that string.  Two labels are not
    evidence: they cannot say whether the parser invented an article, lost one,
    or - the usual answer in an act that quotes another - correctly read a quoted
    article of the other act and then filed it as an article of this one.
    Settling that needs the source lines, what the database made of them, and
    the file itself opened at the header, which is what a card here carries.

    Built from one pass over `source_lines` rather than a query per article:
    the window around the header needs the whole sequence anyway.
    """
    # Imported here rather than at the top, for the same reason `orphan_lines`
    # defers `read_source_lines`: both live in the web layer, which must not be
    # pulled into the core by a module every act page loads.  Until now neither
    # was imported at all - unreachable while `breaks` is empty, which it is
    # for every act the suite exercises, and a NameError on the first act that
    # has a numbering break.
    from .web.paging import CONTEXT_UNIT_LIMIT
    from .web.rendering import nest

    rows = db.get_units(text_id)
    breaks = article_order_breaks(rows)
    if not breaks:
        return []

    units = {r["id"]: r for r in rows}
    children: dict[int | None, list] = {}
    for row in rows:
        children.setdefault(row["parent_id"], []).append(row)

    lines = db.get_source_lines(text_id)
    by_unit: dict[int | None, list] = {}
    # Which line carries an article's own marker.  A marker line is filed under
    # the *deepest* unit it opened (`Art. 14zo. § 1. ...` belongs to the §), so
    # the article's own lines never include its header - `opened_ids` is the
    # only column that says the header was there.
    opener: dict[int, Any] = {}
    for line in lines:
        by_unit.setdefault(line["unit_id"], []).append(line)
        for opened in json.loads(line["opened_ids"] or "[]"):
            opener.setdefault(opened, line)

    def side(unit) -> dict:
        subtree = _subtree_rows(unit, children)
        header = opener.get(unit["id"])
        own = sorted(
            (ln for row in subtree for ln in by_unit.get(row["id"], [])),
            key=lambda ln: ln["ordinal"],
        )
        if header is not None and not any(
                ln["ordinal"] == header["ordinal"] for ln in own):
            own.insert(0, header)
        tree = nest(subtree) if len(subtree) <= CONTEXT_UNIT_LIMIT else []
        return {
            "unit": unit,
            "header": header,
            "source": elide(own, NUMBERING_SOURCE_HEAD, NUMBERING_SOURCE_TAIL),
            "source_total": len(own),
            "node": tree[0] if tree else None,
            "too_big": len(subtree) if len(subtree) > CONTEXT_UNIT_LIMIT else 0,
            # Shaped like an `import_diffs` row, so `pdf_fragment` opens the
            # file at the header rather than merely on its page.  None when
            # the version was never read from a PDF: a derived version's units
            # carry the page numbers of the text it was built from, and
            # printing those beside "otwórz PDF" would offer a page of a file
            # that does not exist for this version.
            "pdf": {
                "page": (header["page"] if header is not None else None)
                        or unit["page_from"] or 1,
                "line_x0": header["bbox_x0"] if header is not None else None,
                "line_y1": header["bbox_y1"] if header is not None else None,
                "source_text": header["text"] if header is not None else unit["label"],
            } if lines else None,
        }

    cards = []
    for prev, nxt in breaks:
        header = opener.get(nxt["id"])
        cards.append({
            "label": f"{prev['label']} → {nxt['label']}",
            "prev": side(prev),
            "next": side(nxt),
            "window": _line_window(lines, units, header),
        })
    return cards


#: What `rows.citation` prints for a provision carrying no name at all.  It is
#: a dash on a screen, not a name to look anything up by.
NO_CITATION = "—"


def name_index(units) -> dict:
    """Every way one version's provisions can be named, as lookup tables.

    One map per kind of name rather than one map of all three: a provision's
    `label` can be another provision's `citation`, and a single map would let
    whichever came first in the tree answer for both.
    """
    index: dict[str, Any] = {
        "by_id": {}, "by_path": {}, "by_node": {},
        "by_name": {"citation": {}, "label": {}, "path": {}},
    }
    for unit in units:
        index["by_id"][unit["id"]] = unit
        if unit["path"]:
            index["by_path"].setdefault(unit["path"], unit)
        if unit["node_id"] is not None:
            index["by_node"].setdefault(unit["node_id"], unit)
        for field in ("citation", "label", "path"):
            key = named_key(unit[field] or "")
            if key:
                index["by_name"][field].setdefault(key, unit)
    return index


def resolve_unit(index: dict, *, node_id: int | None = None, path: str = "",
                 citation: str = "") -> tuple[Any, str]:
    """One provision in one version, and which of the three answers found it.

    In that order, because they are three different strengths of claim.  A
    node is the same provision, recorded as such when the versions were
    reconciled.  A path is where a provision sits, which is right until
    something above it is renumbered.  A name matched at render time is a
    guess, and a view must be able to say so rather than present it as a
    recorded fact.
    """
    if node_id is not None:
        unit = index["by_node"].get(node_id)
        if unit is not None:
            return unit, "node"
    if path:
        unit = index["by_path"].get(path)
        if unit is not None:
            return unit, "row"
    named = str(citation or "")
    key = named_key(named) if named and named != NO_CITATION else ""
    if key:
        by_name = index["by_name"]
        for field in ("citation", "label", "path"):
            unit = by_name[field].get(key)
            if unit is not None:
                return unit, "citation"
    return None, ""


def header_lines(lines) -> dict[int, Any]:
    """The line carrying each provision's own marker, by unit id.

    A marker line is filed under the *deepest* unit it opened, so a
    provision's own lines need not include its header; `opened_ids` is the only
    column that says the header was there.
    """
    first_line: dict[int, Any] = {}
    for line in lines:
        for opened in json.loads(line["opened_ids"] or "[]"):
            first_line.setdefault(opened, line)
        first_line.setdefault(line["unit_id"], line)
    return first_line


def pdf_of(unit, header, have_lines: bool) -> dict | None:
    """Where to open the file at a provision, shaped like an `import_diffs` row.

    So `pdf_fragment` opens it *at the passage* rather than merely on its page.
    None where the version was never read from a PDF, and where the provision
    could not be found at all.
    """
    if unit is None or not have_lines:
        return None
    return {
        "page": (header["page"] if header is not None else None)
                or unit["page_from"] or 1,
        "line_x0": header["bbox_x0"] if header is not None else None,
        "line_y1": header["bbox_y1"] if header is not None else None,
        "source_text": header["text"] if header is not None else unit["label"],
    }


def _subtree_rows(unit, children: dict) -> list:
    """A unit and everything under it, in `seq` order, from rows already read."""
    out, stack = [], [unit]
    while stack:
        row = stack.pop()
        out.append(row)
        stack.extend(reversed(children.get(row["id"], [])))
    out.sort(key=lambda r: r["seq"])
    return out


def elide(lines: Sequence, head: int, tail: int) -> list[dict]:
    """The head and tail of a line sequence, with what was dropped named.

    Named rather than silently cut: "(pominięto 419 wierszy)" is the difference
    between an excerpt and a text that looks complete and is not.
    """
    def shown(line) -> dict:
        return {"line": line, "gap": 0}

    if len(lines) <= head + tail + 1:
        return [shown(line) for line in lines]
    return (
        [shown(line) for line in lines[:head]]
        + [{"line": None, "gap": len(lines) - head - tail}]
        + [shown(line) for line in lines[-tail:]]
    )


def _line_window(lines: Sequence, units: dict, header) -> list[dict]:
    """The PDF lines either side of a header, each with the unit it fed.

    The one view that shows a break as the file shows it: in reading order,
    across unit boundaries, so what the parser did at that point is visible
    rather than inferred from two labels.
    """
    if header is None:
        return []
    position = {line["ordinal"]: i for i, line in enumerate(lines)}
    i = position.get(header["ordinal"])
    if i is None:
        return []
    window = lines[max(0, i - NUMBERING_WINDOW): i + NUMBERING_WINDOW + 1]
    return [
        {
            "ordinal": line["ordinal"], "page": line["page"],
            "role": line["role"], "text": line["text"],
            "unit": units.get(line["unit_id"]),
            "here": line["ordinal"] == header["ordinal"],
        }
        for line in window
    ]


#: How many lines either side of a stray one the editor shows when no provision
#: frames it.  A line that reached no unit has no article to be read inside, so
#: its neighbourhood is all the context there is.
STRAY_WINDOW = 12


#: How many PDF lines the editor frames around the open line before it widens
#: no further.  `art. 15` of the act below runs to four thousand lines, and a
#: table that long is one nobody finds their line in - while the provision next
#: door, which is where a misfiled line usually belongs, is always inside the
#: smallest unit holding a hundred and fifty.
FRAME_LINES = 150


def editing_window(db: Database, text_id: int, *, unit_id: int | None = None,
                   ordinal: int | None = None, whole_article: bool = False) -> dict:
    """The PDF lines around one line, in file order, ready to be corrected.

    The frame is the largest unit above the line that still holds no more than
    `FRAME_LINES` lines.  Not the line's own unit: a correction is often a line
    that belongs to the provision next door, and a view built out of one unit's
    own lines cannot show a line that is currently filed somewhere else.  Not
    the article either, unless asked (`whole_article`): an article can run to
    thousands of lines, and it used to be what every visit opened.

    Where the frame comes from, in order of what was given:

    * a provision (`unit_id`) - the one a card or the reading view named;
    * a line alone (`ordinal`) - the unit that line fed, or the one its
      indentation named, or failing both the one its neighbours fed.  That last
      is how a line that reached nothing at all still opens in a frame that
      shows where it could have gone.  Only with none of those is the result
      a bare window either side of the line, which is what `/kontrola?kind=
      orphan` used to be limited to - and "wiersze poza jednostkami" is then
      the truth rather than, as it was for every visit from the queue, a
      caption over a line that sat inside `lit. a`.

    Each line carries the unit it fed, the units its markers opened, and the
    unit its indentation named before the parser took it back, because those
    three are exactly what a correction can disagree with.  It also carries
    those citations *relative to the frame* - "pkt 2 lit. a", not "art. 15 ust.
    1za pkt 2 lit. a" - since a column of full citations wraps into a tower
    that pushes the text itself off the side of the table.
    """
    from .web.rendering import nest

    units = {r["id"]: r for r in db.get_units(text_id)}
    # The frame is built around the line where there is one - it is more
    # specific than whatever provision the link named, which may be a whole
    # article - and around the named provision where there is not.
    near = _unit_near(db, text_id, units, ordinal) if ordinal is not None else None
    anchor = units.get(near) or units.get(unit_id)
    unit = units.get(unit_id) or anchor
    article = _article_of(units, anchor["id"]) if anchor is not None else None

    frame, frame_ordinals = None, []
    if article is not None:
        if whole_article or ordinal is None:
            frame, frame_ordinals = article, _ordinals_under(db, article)
        else:
            frame, frame_ordinals = _frame_around(db, units, anchor, article)
    if frame is not None:
        # Asked of the lines' own index rather than read whole and filtered:
        # a long act holds tens of thousands of them, and this runs on every
        # press in the editor.
        low = min(frame_ordinals, default=ordinal or 0)
        high = max(frame_ordinals, default=ordinal or 0)
        if ordinal is not None:
            low, high = min(low, ordinal), max(high, ordinal)
        span = (low - CONTEXT_WINDOW, high + CONTEXT_WINDOW)
    else:
        at = ordinal or 0
        span = (at - STRAY_WINDOW, at + STRAY_WINDOW)

    prefix = (frame["citation"] or "") if frame is not None else ""

    def short(row) -> str:
        cited = (row["citation"] or row["label"] or "") if row is not None else ""
        if prefix and cited.startswith(prefix + " "):
            return cited[len(prefix) + 1:]
        return cited

    rows = db.get_source_lines_in_spans(text_id, [span])
    lines = []
    for row in rows:
        opened = [units[i] for i in load_opened(row["opened_ids"]) if i in units]
        fed = units.get(row["unit_id"])
        intended = units.get(row["intended_unit_id"])
        lines.append({
            "ordinal": row["ordinal"], "page": row["page"], "role": row["role"],
            "kind": row["kind"], "text": row["text"], "unit": fed,
            "short": short(fed),
            # What a correction on this line would be keyed by, so the table can
            # show which lines already carry one without hashing in the template.
            "anchor": anchor_of(row["text"]),
            "opened": opened,
            "opened_short": [short(u) for u in opened],
            # The one step a "Zaczyna" box takes - "lit. a", never the whole
            # citation, which `marker_named` turns down.
            "opened_marker": _step_of(opened[-1]) if opened else None,
            "intended": intended,
            "intended_short": short(intended),
            "suggest": None if opened else suggested_marker(row["text"]),
            "here": ordinal is not None and row["ordinal"] == ordinal,
        })
    subtree = db.get_subtree(frame["id"]) if frame is not None else []
    # Where each provision begins among these lines, so the tree beside the
    # table can link a provision to its own rows.
    first_line: dict[int, int] = {}
    for w in lines:
        if w["unit"] is not None:
            first_line.setdefault(w["unit"]["id"], w["ordinal"])
    return {
        "first_line": first_line,
        "article": article, "frame": frame, "unit": unit, "lines": lines,
        "subtree": nest(subtree),
        # Whether a wider view exists to be offered: a frame that is already
        # the article has nothing above it worth a link.
        "narrowed": frame is not None and article is not None
                    and frame["id"] != article["id"],
        # What "Należy do" can be answered with: every provision in the frame,
        # in the form `node_named` reads back.  A datalist, not a select -
        # the box still takes anything typed.
        "citations": [u["citation"] for u in subtree if u["citation"]],
    }


def suggested_marker(text: str | None) -> str | None:
    """The unit a line looks as if it opens, as the editor's box would take it.

    Offered on a line the parser did not open anything on, because that is
    the commonest thing a reviewer comes to the editor to say: "b)" starts
    `lit. b`, and the parser read it as more of `lit. a`.  The printed forms a
    marker hides behind are stripped first - an opening square bracket, which
    the Kancelaria sets before a provision losing force, and quotation marks -
    because those are exactly why the parser missed it.

    A suggestion and nothing more: it prefills a box the reviewer still
    presses, and it is phrased as the question it answers.
    """
    from .parsing.markers import citation_fragment, match_marker

    cleaned = (text or "").lstrip(" [„\"»«*")
    if not cleaned:
        return None
    marker = match_marker(cleaned, allow_section=True, allow_letter=True)
    if marker is None or not marker.number:
        return None
    return citation_fragment(marker.unit_type, marker.number)


def _step_of(unit) -> str:
    from .parsing.markers import citation_fragment

    return citation_fragment(unit["unit_type"], unit["number"] or "")


def _unit_near(db: Database, text_id: int, units: dict, ordinal: int) -> int | None:
    """The unit a line belongs with: its own, its intended, or its neighbours'."""
    rows = db.get_source_lines_in_spans(
        text_id, [(ordinal - STRAY_WINDOW, ordinal + STRAY_WINDOW)])
    by_ordinal = {r["ordinal"]: r for r in rows}
    line = by_ordinal.get(ordinal)
    if line is not None:
        for key in ("unit_id", "intended_unit_id"):
            if line[key] in units:
                return line[key]
    # Nearest first, the line before winning a tie: a stray line most often
    # belongs to what it follows.
    for distance in range(1, STRAY_WINDOW + 1):
        for at in (ordinal - distance, ordinal + distance):
            row = by_ordinal.get(at)
            if row is not None and row["unit_id"] in units:
                return row["unit_id"]
    return None


def _ordinals_under(db: Database, unit) -> list[int]:
    wanted = [u["id"] for u in db.get_subtree(unit["id"])]
    return [r["ordinal"] for r in db.get_source_lines_for_units(wanted)]


def _frame_around(db: Database, units: dict, unit, article):
    """The largest unit from `unit` up to `article` holding ≤ FRAME_LINES lines.

    Climbed from the bottom and stopped at the first that is too long, so the
    thousand-line article is counted only when everything under it fits.
    """
    frame, ordinals = unit, _ordinals_under(db, unit)
    current = unit
    while current["id"] != article["id"] and current["parent_id"] in units:
        parent = units[current["parent_id"]]
        wider = _ordinals_under(db, parent)
        if len(wider) > FRAME_LINES:
            break
        frame, ordinals, current = parent, wider, parent
    return frame, ordinals


def _article_of(units: dict, unit_id: int):
    """The article a provision sits in, or the outermost unit that holds it.

    An annex and a preamble have no article over them, so the walk stops at
    whatever the top of their chain is rather than coming back empty - the
    editor has to be openable on every provision, not only on the ones inside
    an `Art.`
    """
    unit = units.get(unit_id)
    outermost = unit
    while unit is not None:
        if unit["unit_type"] == "article":
            return unit
        outermost = unit
        unit = units.get(unit["parent_id"]) if unit["parent_id"] else None
    return outermost


def orphan_lines(db: Database, text_id: int) -> list[dict]:
    """The PDF lines that reached no unit, with what sits either side of them.

    `orphan_lines` reports how many there are; this is what they were.  Each
    carries its page and its box on that page, so the card can open the stored
    file scrolled to the line - the same evidence a difference gets, from the
    same `pdf_fragment`, which only ever needed a row shaped like this one.

    The neighbours are the point of the panel rather than decoration: a stray
    line is judged by what it should have joined, and that is whatever units
    the lines immediately before and after it fed.
    """
    # Imported here rather than at the top: `graph` pulls in langgraph, and
    # this module is loaded by every act page.  Without the import at all -
    # which is how this stood - `/kontrola?kind=orphan` raised `NameError`
    # for every act, on the one view that shows which lines were left out.
    from .graph import read_source_lines

    rows = list(db.get_source_lines(text_id))
    units = {r["id"]: r for r in db.get_units(text_id)}
    by_ordinal = {r["ordinal"]: r for r in rows}
    stray = orphans(
        read_source_lines(db, text_id),
        {int(f["number"]): f["text"] for f in db.get_footnotes(text_id)},
        {i: m["text"] for i, m in enumerate(db.get_margin_notes(text_id), start=1)})
    out = []
    for line in stray:
        before = after = None
        for step in range(1, 8):
            row = by_ordinal.get(line.ordinal - step)
            if before is None and row is not None and row["unit_id"]:
                before = units.get(row["unit_id"])
            row = by_ordinal.get(line.ordinal + step)
            if after is None and row is not None and row["unit_id"]:
                after = units.get(row["unit_id"])
        out.append({
            "ordinal": line.ordinal, "page": line.page, "text": line.text,
            "role": line.role, "kind": line.kind,
            # Shaped like an `import_diffs` row, so `pdf_fragment` and
            # `search_phrase` work on it unchanged.
            "line_x0": line.x0, "line_y0": line.y0,
            "line_x1": line.x1, "line_y1": line.y1,
            "source_text": line.text,
            "before": before, "after": after,
            "klasa": _stray_class(line),
        })
    # Neighbouring strays are one run with one cause (K3.2): the first line of a
    # run carries its size and page span, the others only point at it.
    start = 0
    while start < len(out):
        end = start
        while (end + 1 < len(out) and out[end + 1]["klasa"] == out[start]["klasa"]
               and out[end + 1]["ordinal"] - out[end]["ordinal"] <= 2):
            end += 1
        out[start]["ciag"] = {"count": end - start + 1, "from": out[start]["page"], "to": out[end]["page"]}
        start = end + 1
    return out


def _stray_class(line) -> str:
    """The sort of defect a line that reached no unit stands for (K3.2)."""
    if line.role == "footnote":
        return ("wiersz przypisu, którego tekstu nie ma w przypisie" if line.note_number is not None
                else "ciąg małego pisma bez numeru przypisu — prawdopodobnie tabela lub załącznik")
    if line.role == "margin":
        return ("wiersz noty, której tekstu nie ma w zapisanej nocie" if line.note_number is not None
                else "nota marginesowa niezłożona")
    if line.role == "preamble":
        return "preambuła za krótka"
    return "wiersz poza przepisami"


#: Checks that are not rows of `import_checks` by design, so their absence
#: there says nothing: the one assembled on read, and the one that only a
#: derived version has.  The modules' own, assembled the same way, are in
#: `labels.ASSEMBLED_ON_READ`.
_NEVER_STORED = frozenset({"visual", "derive_freshness"})


def checks_with_items(db: Database, act_id: int, text_id: int) -> list[dict]:
    """This version's checks, with `items` parsed from its stored JSON.

    `chain` and `identity` are recomputed here rather than trusted from the
    stored row.  Both depend on `expected_predecessor`, which reads the
    dated versions *as they stand now* - and they move: a version imported
    when it was the act's only text passes `chain` at that moment and stays
    marked passing forever after, even once a later import gives it a true
    predecessor it was never reconciled against.  That is exactly the kind of
    silent history corruption `chain` exists to catch, so showing the stored
    verdict here would be showing the one place this check cannot afford to
    be stale.  Every other check needs the PDF this version was read from and
    stays expensive to redo, so only these are recomputed on every view (`parser_freshness` too).

    A check a module assembles (`Module.soft_checks`) is assembled here for a
    different reason: it is not in
    `import_checks` at all.  `replace_checks` rewrites that table wholesale, so
    a row there would vanish the first time anybody re-ran verification, and a
    failing row in it is counted by `outstanding_checks` - which drives three
    badges a model's opinion may not move.  It lives in `text_audits` and is
    rendered from there, carrying `Check.soft`.
    """
    rows = {
        row["name"]: {**dict(row), "soft": False,
                      "items": json.loads(row["items"]) if row["items"] else []}
        for row in db.get_checks(text_id)
    }
    # What a module assembles on read (`Module.soft_checks`), for the reason
    # given above.
    from . import modules

    soft = [check for assemble in modules.loaded("soft_checks")
            if (check := assemble(db, text_id)) is not None]
    # Soft too, and from a table of its own for the same reason.  Imported
    # here: `visual.check` imports `verify`, as this module does, but nothing
    # in `visual` should be loaded by a caller that only wants the audit.
    from .visual.check import visual_check
    visual = visual_check(db, text_id)
    text = db.get_text(text_id)
    # A reading's freshness is a fact about the program as it is *now*, so it is
    # recomputed like `chain`: the stored verdict was true on the day of import.
    freshness = ([_check_parser_freshness(text["parser_version"])]
                 if text["source_format"] != "derived" else [])
    for check in [*verify_against_history(db, act_id, text_id), *freshness,
                  *verify_corrections(db, act_id, db.get_text(text_id)),
                  *soft,
                  *([visual] if visual else [])]:
        stored = rows.get(check.name, {})
        rows[check.name] = {
            **stored, "name": check.name, "label": check.label,
            "passed": check.passed, "applicable": check.applicable,
            "value": check.value, "detail": check.detail, "soft": check.soft,
            # The recomputed check's own items win.  These checks used to carry
            # none - `identity` and `chain` say everything in `detail` - so
            # reading them off the stored row was free; `articles_lost` names
            # the missing articles, and taking the stored list beside a
            # freshly computed fingerprint would show one finding while
            # vouching for another.
            "items": check.items or stored.get("items") or [],
            "ordinal": stored.get("ordinal", len(rows) + 1),
            # Recomputed, so its fingerprint has to be recomputed with it -
            # otherwise a verdict recorded against the stored row would go on
            # covering a finding that has since changed.
            "fingerprint": check.fingerprint,
        }
    # A check the current registry has and this text was never asked (Z6).  It
    # used to be absent, which reads exactly like a check that passed: 83 of
    # the 106 consolidated texts have no `blank_page` and the page did not say.
    if text["source_format"] != "derived":
        recorded_with = text["checks_version"] or UNKNOWN_VERSION
        for name, label in CHECK_LABELS.items():
            if name in rows or name in _NEVER_STORED or name in ASSEMBLED_ON_READ:
                continue
            rows[name] = {
                "name": name, "label": label, "passed": False, "applicable": False,
                "not_run": True, "value": None, "soft": False, "items": [],
                "detail": (f"nie uruchomiono — tekst sprawdzono wersją kontroli "
                           f"{recorded_with}, a ta kontrola doszła później (bieżąca "
                           f"{CHECKS_VERSION})" if recorded_with != CHECKS_VERSION else
                           "nie uruchomiono — nie ma jej wyniku przy ostatnim sprawdzeniu "
                           "tekstu; sprawdź tekst ponownie"),
                "ordinal": 1000 + len(rows), "fingerprint": None,
            }
    # What a person already looked into.  A failing check that has been
    # examined is a different state from one nobody has opened, and until
    # there was somewhere to say so the page could only ever show the first.
    verdicts = db.approved_checks(act_id)
    out = []
    for row in sorted(rows.values(), key=lambda r: r.get("ordinal") or 0):
        # Computed here when the stored column is null, which it is for every
        # act verified before the column existed.  The fingerprint is a pure
        # function of the finding, so deriving it on read and storing it on
        # write agree by construction - and without this the whole facility
        # would be invisible until somebody re-ran verification over an act.
        fingerprint = row.get("fingerprint") or Check(
            name=row["name"], label=row["label"], passed=bool(row["passed"]),
            detail=row["detail"] or "", value=row["value"],
            items=list(row["items"] or []),
        ).fingerprint
        row = {**row, "fingerprint": fingerprint}
        verdict = verdicts.get(fingerprint)
        out.append({
            **row,
            # Today's caption rather than the one stored with the row, so a
            # check renamed in `CHECK_LABELS` reads the same on an act verified
            # last year as on one verified this morning.
            "label": CHECK_LABELS.get(row["name"], row["label"]),
            "approved_at": verdict["approved_at"] if verdict else None,
            "approval_note": verdict["note"] if verdict else None,
            "help": CHECK_HELP.get(row["name"], ""),
        })
    return out
