"""The editorial-unit tree an act is decomposed into."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .markers import (
    CONTENT_LEVEL,
    UNIT_LABELS,
    citation_fragment,
    number_sort_key,
    slug_fragment,
)


@dataclass(slots=True)
class Unit:
    """One editorial unit (jednostka redakcyjna).

    Polish drafting distinguishes the text a unit carries *before* its
    enumeration (``intro_text`` - "wprowadzenie do wyliczenia") from the text
    that follows it (``outro_text`` - "część wspólna"), because the latter
    applies to every item of the enumeration.  A unit without children carries
    its content in ``text`` instead.
    """

    unit_type: str
    number: str = ""
    number_raw: str = ""
    heading: str | None = None
    text: str | None = None
    intro_text: str | None = None
    outro_text: str | None = None
    children: list["Unit"] = field(default_factory=list)

    ordinal: int = 0
    depth: int = 0
    citation: str = ""
    path: str = ""
    page_from: int = 0
    page_to: int = 0
    footnote_refs: list[int] = field(default_factory=list)

    #: Which provision this is, stable across every version of the act.  Set
    #: when a version is stored, not while it is parsed - a tree read from a
    #: PDF has no idea what it is a version *of*.
    node_id: int | None = None

    #: Whether a person corrected the parser's reading of this unit - set by
    #: `corrections.apply_wording`, carried into `units.corrected`, and drawn
    #: in the reading view as its own mark.  A provision somebody put their
    #: hand to is not the same artefact as one nobody has touched, and a reader
    #: is owed the difference.
    corrected: bool = False

    #: in_force | repealed | removed.  `repealed` is the act's own word, and
    #: `(uchylony)` is then the text; `removed` is ours, for a provision that
    #: stopped being printed - the node stays so a reader can see it was there.
    status: str = "in_force"

    #: Which printed wording of the provision this is, as Kancelaria Sejmu marks
    #: it: ``traci_moc`` for what stands in "[ ]" (in force today, about to be
    #: replaced), ``wejdzie_w_zycie`` for what stands in "< >" (not yet in
    #: force), empty for a provision printed plainly.  Set for every unit a
    #: bracket spans, not only the one it opens in front of.  The two wordings
    #: of one provision are sibling units with the same number; the second is
    #: told apart by this and by `path` (see `finalise`).
    bracket: str = ""

    #: Fraction/stacked formulas this unit's own text contains, one entry per
    #: formula: ``{"kind": "fraction"|"equation_fraction"|"stacked"|"legend", ...}``,
    #: where ``text`` is the exact linear rendering the formula was collapsed to
    #: - see `polish_law_toolkit.pdf.blocks`.  The web view uses it to typeset the formula
    #: piecewise; every other consumer (FTS, diffing, exports) only ever sees
    #: the linear text and does not need to know this exists.
    blocks: list[dict] = field(default_factory=list)

    # Working state used while the tree is being built; not persisted.  Each
    # entry pairs a line's text with whether it fell inside a "„…”" span quoting
    # new legislative wording - see `text.quote_span_step` - which is kept on
    # its own lines rather than reflowed, the way `_build_annexes` keeps a
    # Załącznik's lines untouched.
    content_level: int = 0
    _intro_lines: list[tuple[str, bool]] = field(default_factory=list, repr=False)
    _outro_lines: list[tuple[str, bool]] = field(default_factory=list, repr=False)
    #: The entries of a formula's legend ("Z – ...", "K – ..."), collected while the
    #: lines are read; `builder._legend_block` turns them into a `blocks` entry.
    _legend: list[str] = field(default_factory=list, repr=False)

    @property
    def label(self) -> str:
        """Human label for the unit on its own, e.g. ``Art. 24a`` or ``pkt 3``."""
        if self.unit_type == "annex":
            return f"Załącznik nr {self.number}" if self.number else "Załącznik"
        if self.unit_type == "preamble":
            return "Preambuła"
        name, _ = UNIT_LABELS.get(self.unit_type, (self.unit_type, ""))
        if self.unit_type in ("tiret", "double_tiret"):
            return f"{name} {self.ordinal}"
        if self.unit_type == "article":
            return f"Art. {self.number}"
        if self.unit_type == "paragraph":
            return f"§ {self.number}"
        if not self.number:
            return name.capitalize()
        return f"{name.capitalize()} {self.number}"

    @property
    def sort_key(self) -> str:
        return number_sort_key(self.unit_type, self.number_raw or self.number)

    def own_text(self) -> str:
        """Everything the unit says itself, excluding its children."""
        return " ".join(p for p in (self.intro_text, self.text, self.outro_text) if p)

    def full_text(self) -> str:
        """The unit and everything nested under it, in reading order."""
        parts: list[str] = []
        if self.heading:
            parts.append(self.heading)
        if self.intro_text:
            parts.append(self.intro_text)
        if self.text:
            parts.append(self.text)
        for child in self.children:
            parts.append(f"{child.label_inline()} {child.full_text()}".strip())
        if self.outro_text:
            parts.append(self.outro_text)
        return "\n".join(p for p in parts if p)

    def label_inline(self) -> str:
        """How the unit's marker is printed inside running text."""
        if self.unit_type == "article":
            return f"Art. {self.number}."
        if self.unit_type == "paragraph":
            return f"§ {self.number}."
        if self.unit_type == "section":
            return f"{self.number}."
        if self.unit_type in ("point", "letter"):
            return f"{self.number})"
        if self.unit_type == "tiret":
            return "–"
        if self.unit_type == "double_tiret":
            return "– –"
        if self.unit_type == "interlude":
            # Printed with no marker of its own: it reads on from the item above.
            return ""
        return self.label

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()

    @property
    def is_basic(self) -> bool:
        """True for the units an act is actually cited by (article and below)."""
        return self.unit_type in CONTENT_LEVEL

    def finalise(
        self,
        parent_citation: str = "",
        parent_path: str = "",
        depth: int = 0,
        parent_is_basic: bool = False,
        taken: set[str] | None = None,
        basic_taken: set[str] | None = None,
    ) -> None:
        """Assign depth, citation and path to this subtree.

        A citation restarts at the article: provisions are cited as
        ``art. 4¹ § 1 pkt 2``, never with the chapter chain in front of them.
        The systematisation units keep a chain of their own.

        A path has to be unique, because it is how a provision is addressed -
        in a URL, and when one version is matched against another.  Numbering
        alone does not guarantee that: an act may print two sets of annexes at
        once, the ones in force and the ones taking effect at a later date, so
        that `Załącznik nr 1` appears twice and means two different things.
        Where that happens the later one's path is suffixed, and both keep the
        heading the act gave them.

        Two sets, because the two kinds of unit share their names differently.
        A systematisation unit's path carries its chain, so it need only be
        unique among its siblings (`taken`).  A basic unit's path restarts at
        the article - `art_1`, whichever chapter it sits in - so an act whose
        numbering restarts, or two annexes each opening with `§ 1`, would
        collide across parents that never see each other's children.
        `basic_taken` is one set for the whole tree, handed down unchanged.
        """
        self.depth = depth
        frag = citation_fragment(self.unit_type, self.number, self.ordinal)
        slug = slug_fragment(self.unit_type, self.number, self.ordinal)
        inherit = parent_is_basic or not self.is_basic
        self.citation = f"{parent_citation} {frag}".strip() if (inherit and parent_citation) else frag
        self.path = f"{parent_path}/{slug}" if (inherit and parent_path) else slug
        if basic_taken is None:
            basic_taken = set()
        claimed = basic_taken if self.is_basic else taken
        if claimed is not None:
            base, repeat = self.path, 2
            if self.bracket == "wejdzie_w_zycie" and self.path in claimed:
                # The second wording of a provision shares its number with the
                # first, so its address says which wording it is rather than
                # which repeat: "art_1/ust_1~nowe", never "art_1/ust_1~2",
                # which reads as the superscript 1².
                self.path = base = f"{base}~nowe"
            # A repeat is told by "~2", never "-2": "art_1-2" is how the
            # superscript 1² is addressed, so the two could not be told apart
            # (K14.4).  Addresses stored before this carry "-2"; `get_unit_by_path`
            # still answers them (D-4).
            while self.path in claimed:
                self.path = f"{base}~{repeat}"
                repeat += 1
            claimed.add(self.path)
        pages = [self.page_from] if self.page_from else []
        among_children: set[str] = set()
        for i, child in enumerate(self.children, start=1):
            child.ordinal = i
            child.finalise(self.citation, self.path, depth + 1, self.is_basic,
                           among_children, basic_taken)
            if child.page_to:
                pages.append(child.page_to)
        if pages:
            self.page_to = max([self.page_to, *pages])


@dataclass(slots=True)
class LineAssignment:
    """What the parser did with one line of the PDF.

    Kept so that every line can be traced to the unit it produced - which is what
    makes it possible to diff the database against the PDF one provision at a
    time, and to notice a line that reached no unit at all.
    """

    line_index: int             # position in PdfDocument.lines
    role: str                   # see ROLES below
    unit: "Unit | None" = None  # the unit it fed, when it fed one
    opened: list["Unit"] = field(default_factory=list)  # units whose marker it carries
    # For a `reattached` line: the unit its indentation first named, before the
    # parser took it back.  Kept so the review page can show both readings, not
    # just the one that won.
    reattached_from: "Unit | None" = None
    # For a `footnote`/`margin` line: which note it belongs to.  A line of that
    # role with no number is a note the assembler could not place - see
    # `polish_law_toolkit.pdf.layout._assemble_footnotes` / `_collect_margin_notes`.
    note_number: int | None = None
    # For a `swallowed` line: why the numbering guard turned its marker down.
    refused_because: str = ""


#: Why a line ends up where it does.  Only `orphan` means text went nowhere.
ROLES = (
    "heading",        # opened a systematisation unit; carries its number
    "heading_title",  # the title line under such a heading
    "title_block",    # the act's own title - metadata, deliberately not a unit
    "marker",         # opened one or more units; the rest is that unit's text
    "text",           # a continuation line, or a common part
    "reattached",     # a continuation the parser took back off a wrong unit
    "swallowed",      # opened a marker the numbering guard turned down
    "preamble",       # prose before the first unit
    "annex",          # inside an annex, kept verbatim
    "annex_header",   # the "Załączniki do ustawy ..." caption over the annexes
    "blank",          # nothing on it
    "orphan",         # reached no unit and nothing explains it
    "footnote",       # a footnote's own line, outside the unit tree
    "margin",         # a margin annotation's own line, outside the unit tree
    "running_head",   # a page header or footer
    "front_matter",   # the notice preceding the act, kept but not a unit
    "skipped",        # a person said it is not the act's text (`line_skip`)
    "signature",      # "Prezydent Rzeczypospolitej Polskiej: A. Duda" - `SIGNATURE_RE`
)


@dataclass(slots=True)
class ParseResult:
    root: Unit
    warnings: list[str] = field(default_factory=list)
    stats: dict = field(default_factory=dict)
    assignments: list[LineAssignment] = field(default_factory=list)

    #: Corrections this parse could not carry out, each with the reason, so the
    #: `correct` node can record that they lapsed instead of leaving somebody's
    #: work quietly not applying.  Empty on every parse with nothing to replay.
    lapsed: list[tuple[Any, str]] = field(default_factory=list)

    def units(self) -> list[Unit]:
        return [u for u in self.root.walk() if u is not self.root]
