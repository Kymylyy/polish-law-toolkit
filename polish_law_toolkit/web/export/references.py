"""The tree of reference targets a `plain.html` declares, read back from the file.

`plain.html` is the common input of two processes that build a law from it (one of
them a skill), and both have to agree on which units another document may refer to.
The file says so itself: the structure is nested `<ul><li>`, and an `<li>` whose
`data-name` is not empty is a unit that becomes a fragment of the law, named by that
value, and is a node of the tree a reference is picked from.  An `<li>` with no
`data-name`, or with an empty one, is the same thing: still part of the text, never a
target.  So which levels of the structure can be referred to is a choice made in the
file, and it can differ from one jurisdiction to the next without either process
knowing anything about the act.

This is the reading of that rule, kept beside the writer (`single.render_plain_html`)
so the two cannot drift: a named unit inside unnamed ones hangs from its nearest named
ancestor, or sits at the top of the tree when it has none.  A fragment's text is the
whole of its `<li>`, the units below it included, named or not - leaving a unit
unnamed takes it out of the tree, never out of the law.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser

from ...text import to_superscript


@dataclass
class Fragment:
    """A unit that can be referred to: its `data-name`, its words, the named units under it."""

    name: str
    text: str = ""
    children: list["Fragment"] = field(default_factory=list)


@dataclass
class ReferenceTree:
    """What a `plain.html` declares: the named units as a tree and the whole text of the law."""

    roots: list[Fragment]
    text: str

    def outline(self) -> list[str]:
        """The tree as the picker shows it, one `[ ] name` a line, four spaces a level."""
        lines: list[str] = []

        def walk(nodes: list[Fragment], depth: int) -> None:
            for node in nodes:
                lines.append(f"{'    ' * depth}[ ] {node.name}")
                walk(node.children, depth + 1)

        walk(self.roots, 0)
        return lines


class _Reader(HTMLParser):
    """One pass over the file: a stack of open `<li>`s, each with the fragment it opened, if any."""

    #: Elements that never close; an `<li>` count must not wait for them.
    _VOID = {"br", "img", "hr", "meta", "input", "link", "wbr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.roots: list[Fragment] = []
        self.open: list[Fragment | None] = []   # one entry per open <li>
        self.words: list[list[str]] = []        # the words gathered for each open fragment
        self.body: list[str] = []
        self.in_body = False
        self.raised = 0                          # how many `<sup>` are open

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self.in_body = True
        if tag == "sup":
            self.raised += 1
        if tag in ("br", "p", "li", "ul"):
            self._text(" ")
        if tag != "li":
            return
        name = (dict(attrs).get("data-name") or "").strip()
        if not name:
            self.open.append(None)
            return
        fragment = Fragment(name)
        parent = next((f for f in reversed(self.open) if f is not None), None)
        (parent.children if parent else self.roots).append(fragment)
        self.open.append(fragment)
        self.words.append([])

    def handle_endtag(self, tag):
        if tag == "sup":
            self.raised = max(0, self.raised - 1)
        if tag in ("p", "li", "ul"):
            self._text(" ")
        if tag != "li" or not self.open:
            return
        fragment = self.open.pop()
        if fragment is not None:
            fragment.text = _squeeze("".join(self.words.pop()))

    def handle_data(self, data):
        # The writer sets an index as `<sup>` over plain characters
        # (`text.superscripts_as_sup`); the words of a fragment keep it as the
        # Unicode superscript it was, because "art. 505" and "art. 505¹" are two
        # articles and "505" + "1" read through the tag is a third number.
        if self.raised:
            data = to_superscript(data) or data
        self._text(data)

    def _text(self, data: str) -> None:
        if not self.in_body:
            return
        self.body.append(data)
        for words in self.words:
            words.append(data)


def _squeeze(text: str) -> str:
    return " ".join(text.split())


def read_references(html: str) -> ReferenceTree:
    """The reference tree and the whole text of a `plain.html` (or any `ul > li` file).

    A file with no `<body>` (a bare list, as a test or another tool writes it) is read
    whole.
    """
    reader = _Reader()
    reader.in_body = "<body" not in html.lower()
    reader.feed(html)
    reader.close()
    return ReferenceTree(reader.roots, _squeeze("".join(reader.body)))
