"""Hand-written PDF lines, and the tree builder run over them.

The layout stage is what turns characters on a page into `PdfLine`s; most of
the suite does not want to go through a PDF to test what happens next.  `line`
builds one line as the layout stage would have emitted it, and `build` runs
just the tree builder over a list of them.

`conftest` re-exports everything here, so `from conftest import build, line`
keeps meaning what it always did.
"""

from __future__ import annotations

from pathlib import Path

from polish_law_toolkit.parsing.builder import TreeBuilder
from polish_law_toolkit.pdf.layout import PdfLine

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"

#: Indentation columns used by every Kancelaria Sejmu consolidated text.
LADDER = [71.0, 97.0, 120.0, 145.0]


def line(x0: float, text: str, *, page: int = 1, centered: bool = False,
         refs: tuple[int, ...] = (), ordinal: int = 0) -> PdfLine:
    """Build one body line as the layout stage would emit it."""
    return PdfLine(
        page=page, top=100.0, x0=x0, x1=x0 + 400, size=12.0, bold=False,
        text=text, kind="body", centered=centered, footnote_refs=refs,
        ordinal=ordinal,
    )


def numbered(lines: list[PdfLine]) -> list[PdfLine]:
    """Number hand-written lines the way `extract_document` numbers real ones.

    A line's ordinal is its place in the file, and things keyed to it - an
    instruction's chain of enclosing lines, the rows of `amendment_lines` -
    need it to be distinct.  Built by hand every line is line zero.
    """
    for position, ln in enumerate(lines):
        ln.ordinal = position
    return lines


def build(lines: list[PdfLine], ladder: list[float] | None = None, fixes=None):
    """Run just the tree builder over hand-written lines."""
    return built(lines, ladder, fixes)[0]


def built(lines: list[PdfLine], ladder: list[float] | None = None, fixes=None):
    """The tree *and* what became of each line, as `graph.persist` needs both.

    `build` throws the assignments away, which is right for the two dozen tests
    that only look at the shape of the tree - but provenance is what makes a
    difference, an orphan line or a correction possible at all, so anything
    exercising those needs the pair.

    Lines are fed with their index, the way `build_tree` feeds them, so a
    correction resolved onto a line index lands on the line it names - and with
    the line after, which `build_tree` also hands over: a dash opening a line
    is judged by what follows it.
    """
    builder = TreeBuilder(ladder or LADDER, fixes=fixes)
    for index, ln in enumerate(lines):
        builder.feed(ln, index, lines[index + 1] if index + 1 < len(lines) else None)
    root = builder.finish()
    for i, child in enumerate(root.children, start=1):
        child.ordinal = i
        child.finalise()
    return root, builder


def find(root, citation: str):
    return next((u for u in root.walk() if u.citation == citation), None)
