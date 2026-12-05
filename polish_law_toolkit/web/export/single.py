"""A static, offline copy of one act's text and its kontrola pages.

The live app is plain server-rendered HTML with one inline
stylesheet (see `base.html`), so reproducing two of its pages as files that
open straight from disk is mostly a matter of rendering them through the real
routes - via `TestClient`, so this can never drift from what the server shows
- and rewriting the handful of links that point back at the server into
relative paths.

Deliberately narrow: only "Tekst" and "Kontrola" are exported, since those two
together are what answers "does the unified text match its source PDF" - the
question an offline reviewer is handed this for.  "Kontrola" is the page the
app shows - the summary - and the views its links lead to (the differences by
filter, the quotations, the omitted lines, a PDF page, the OCR) are files in
`kontrola/`, found by following those links through the same routes
(`_export_kontrola_pages`).  The other tabs belong to modules and need
pages this does not render; `nav(...,
export_mode=True)` already leaves them out of the bar.

The result opens from disk with no server and no network: every link is a
relative path to a file that exists, a query becomes part of a file's name,
and a link that has nowhere to go loses its address (`_without_server_links`).

Alongside those two comes `plain.html`: the same act text with none of the
above's markup or navigation, just the unit tree as nested `<ul><li>` - for
taking the act somewhere that only wants a list, not a webpage.  Its formulas are
the Tiptap Mathematics extension's inline nodes (`formulas.py`).
"""

from __future__ import annotations

import hashlib
import re
import shutil
from collections import deque
from html import escape, unescape
from pathlib import Path
from urllib.parse import parse_qsl

from fastapi.testclient import TestClient

from ...config import Settings
from ...eli_client import EliClient, TextRendition
from ...ids import parse_act_id
from ...text import canonical_superscripts, superscript_indices, superscripts_as_sup
from ..app import create_app
from ..navigation import viewing
from ..rendering import nest, unit_marker
from ..formulas import export_formulas_in, plain_math_letters
from ...db import Database


#: The kontrola's own pages, the ones its links lead to.  Each is a file of its
#: own in `kontrola/`; `/kontrola` itself is `kontrola.html` beside `index.html`.
#: `strona/N` ends in a digit and never in `/`, so `/strona/3/obraz.png` (a
#: picture, not a page) and `/pominiete/pdf` are not taken for pages.
_PAGE_ROUTES = r"(?P<path>kontrola|roznice|cytaty|pominiete|wizualna|strona/\d+)"

#: The query parameters that say *which text*, not which view of it: the same
#: for every page of one export, so they are neither part of a file's name nor
#: taken from the link - the export sets them itself.
_TEXT_PARAMS = ("na", "wydanie", "export")

#: `/roznice` ignores paging in an export and writes one file per filter.
_DIFFERENCES_PAGING = ("strona", "na_stronie")

#: Filters that are not followed: `jednostka` is one provision's own list (a ⚠
#: beside it, one file per flagged provision - dozens of near-copies of the
#: filter they narrow), and `na_stronie` is a page-size picker whose answer is
#: the same list in one 4 MB file.  Their links lose their address.
_NOT_FOLLOWED = ("jednostka", "na_stronie")

#: A runaway guard, not a limit anybody should meet: every link of a page that
#: is a filter produces a file, and a card per provision could link one each.
_MAX_KONTROLA_PAGES = 600

#: A transparent stand-in for a picture that could not be written, so a page
#: never points at a server route (or a file that is not there) in its place.
_NO_IMAGE = "data:,"


def _page_regex(base: str, *, tail: str = "") -> re.Pattern:
    return re.compile(
        re.escape(base) + "/" + _PAGE_ROUTES + r"(?![\w/.-])(?P<query>\?[^\"'#]*)?" + tail)


def _page_key(path: str, raw_query: str) -> tuple[str, tuple[tuple[str, str], ...]]:
    """Which page a link asks for, as something that is the same for two links
    to the same page: the route and the query that matters, sorted.

    `/kontrola` with a filter in the query is `/roznice` - the server sends it
    there (`review_view`) - so it is read as such here.
    """
    query = dict(parse_qsl(unescape(raw_query.lstrip("?")), keep_blank_values=False))
    from ..routes.review import LIST_PARAMS

    if path == "kontrola" and any(p in query for p in LIST_PARAMS):
        path = "roznice"
    items = {k: v for k, v in query.items() if k not in _TEXT_PARAMS}
    if path == "roznice":
        items = {k: v for k, v in items.items() if k not in _DIFFERENCES_PAGING}
    elif path != "wizualna":
        items = {}
    return path, tuple(sorted(items.items()))


def _local_name(path: str, items: tuple[tuple[str, str], ...]) -> str:
    """The file a page is written to, from what makes it that page.

    The same page gets the same name every time (`roznice.html`,
    `roznice--kind-poprawki.html`, `strona-12.html`) because a `file://` page
    has no server to tell `?kind=a` from `?kind=b`: the query has to be part of
    the name.  A name past what a file system likes keeps a hash of itself.
    """
    parts = [path.replace("/", "-")] + [f"{key}-{value}" for key, value in items]
    name = "--".join(re.sub(r"[^A-Za-z0-9._-]+", "_", part) for part in parts)
    if len(name) > 120:
        name = name[:100] + "-" + hashlib.sha1(name.encode()).hexdigest()[:8]
    return name + ".html"


#: The source PDF with a box on every line the import set aside, beside `act.pdf`.
MARKED_PDF = "act-pominiete.pdf"


def _jpeg_regex(base: str):
    return re.compile(re.escape(base) + r"/strona/(?P<number>\d+)/obraz\.jpg(?P<query>\?[^\"'#]*)?")


def _jpeg_key(m) -> tuple:
    """`("jpg", page, query)`: what one JPEG shows, as the page links to it."""
    return ("jpg", int(m.group("number")), unescape(m.group("query") or ""))


def _jpeg_name(key: tuple) -> str:
    """The file a JPEG is written to: the same picture is one file, however many
    cards link to it."""
    digest = hashlib.sha1(f"{key[1]}{key[2]}".encode()).hexdigest()[:12]
    return f"strona-{key[1]}-{digest}.jpg"


def _rewrite_links(html: str, base: str, depth: int = 0,
                   pages: dict | None = None, images: set | None = None) -> str:
    """Point the server routes this export uses at local files.

    The export carries no JavaScript, and a small, known set of URL shapes, so plain
    string/regex substitution is enough - a DOM parser would be ceremony for
    a handful of rules.

    `depth` is how far below the directory of `index.html` the page being
    written lives: 0 for the files beside it, 1 for `kontrola/`.  `pages` maps
    each page of the kontrola (`_page_key`) to its file name in `kontrola/`,
    and `images` holds the page numbers whose picture was written there.  A
    link to a page that was not written is left alone here and loses its
    address below, so no page of the export points at a route of the server.
    """
    escaped = re.escape(base)
    up = "../" * depth
    inside = "" if depth else "kontrola/"
    pages = pages or {}
    images = images or set()

    # A diff card's "otwórz przepis" - send it to that provision's anchor in
    # the unified text rather than dropping the link, since jumping straight
    # to the flagged provision is exactly what a reviewer wants next.
    html = re.sub(escaped + r"/unit/([^\"'?#]+)[^\"'#]*", up + r"index.html#\1", html)

    # A page's picture was written next to the pages (`_write_images`); one
    # that could not be is an empty image rather than a route of the server.
    def picture(m) -> str:
        number = int(m.group(1))
        return f"{inside}obrazy/strona-{number}.png" if number in images else _NO_IMAGE

    html = re.sub(escaped + r"/strona/(\d+)/obraz\.png(?:\?[^\"'#]*)?", picture, html)

    # The JPEGs of a card - a strip of the page and the whole page, each with
    # its frame burned in - are files of their own, named by what they show.
    def jpeg(m) -> str:
        key = _jpeg_key(m)
        return f"{inside}obrazy/{_jpeg_name(key)}" if key in images else _NO_IMAGE

    html = _jpeg_regex(base).sub(jpeg, html)

    # The other pages of the kontrola: the summary is `kontrola.html`, and
    # each view it leads to - one per filter, for the differences - a file in
    # `kontrola/`.  The fragment (`#...`) is not part of the match and stays.
    def page(m) -> str:
        path, items = _page_key(m.group("path"), m.group("query") or "")
        if path == "kontrola":
            return up + "kontrola.html"
        name = pages.get((path, items))
        return m.group(0) if name is None else inside + name

    html = _page_regex(base).sub(page, html)

    # The PDF with a box on every omitted line is a file of its own next to the
    # plain one (`export_act` writes both).  Pointing this at `act.pdf` left the
    # boxes out of every exported file: the reviewer opened the plain PDF and
    # saw no sign of which lines the import had set aside.
    html = re.sub(escaped + r"/pominiete/pdf[^\"'#]*", up + MARKED_PDF, html)

    # Keep the `#page=&zoom=&search=` fragment that opens the PDF at the right
    # spot; drop the `?na=...` query, which means nothing for a single local
    # file.
    html = re.sub(escaped + r"/pdf[^\"'#]*", up + "act.pdf", html)

    # The bare act URL - the brand link back to "Tekst" and the "wróć do stanu
    # obecnego" link - with or without a query.  Any query, not `?na=` alone:
    # a page exported at a `?wydanie=` carries that in its links too, and the
    # narrower pattern left it dangling on the end of `index.html`.
    html = re.sub(escaped + r"(?:\?[^\"'#]*)?(?=[\"'#])", up + "index.html", html)

    return _without_server_links(html)


def _without_marked_pdf_links(html: str) -> str:
    """Turn every link to the marked PDF into its own words plus „brak PDF”.

    The words stay (a table row's link is the pattern it names) so the page
    still reads; only the address goes, because the file was not written.
    """
    anchor = re.compile(
        r"<a\b[^>]*?\shref=\"(?:\.\./)?" + re.escape(MARKED_PDF) + r"[^\"]*\"[^>]*>(.*?)</a>",
        re.DOTALL)
    return anchor.sub(
        r'<span class="muted" title="Brak zapisanego pliku PDF tego aktu">\1 (brak PDF)</span>', html)


def _without_server_links(html: str) -> str:
    """Take the address off every link that still points at the server.

    A file opened from disk has no server: `/objasnienia`, `/stan`, `/poprawka`
    and a filter of the differences that was not written would open nothing.
    The same goes for the address the text was fetched from: it is printed as
    the link's own text, so it is still there to read.
    The words stay, with their `title=`, as a `<span>`; a tab of the kontrola's
    second row is dropped altogether instead, because a tab for a page that
    does not exist is worse than none.
    """
    anchor = re.compile(r"<a\b([^>]*?)\shref=\"(?:/|https?:)[^\"]*\"([^>]*)>(.*?)</a>",
                        re.DOTALL)

    def drop_tabs(m) -> str:
        return anchor.sub("", m.group(0))

    html = re.sub(r"<div class=\"bar sub\">.*?</nav>", drop_tabs, html, flags=re.DOTALL)
    return anchor.sub(r"<span\1\2>\3</span>", html)


def _export_kontrola_pages(client: TestClient, base: str, params: dict, out_dir: Path,
                           summary_html: str) -> tuple[dict, set[int]]:
    """Write every view the kontrola's summary leads to into `out_dir/kontrola/`.

    A walk over the links: from each page rendered - the summary first - the
    ones that point at a page of the kontrola are fetched through the same
    routes, with `export=1`, and what they link to in turn after them.  What was
    visited is kept, so a cycle (every page links back to the summary and to its
    neighbours) ends the walk.  A link that does not answer - the page of a PDF
    this machine does not hold - is left out, and `_rewrite_links` drops its
    address.

    Returns what `_rewrite_links` needs to point at the result: the files by
    page, and the page numbers whose picture was written.
    """
    pattern = _page_regex(base)

    def linked(html: str):
        for m in pattern.finditer(html):
            path, items = _page_key(m.group("path"), m.group("query") or "")
            if path != "kontrola" and not any(k in _NOT_FOLLOWED for k, _v in items):
                yield path, items

    rendered: dict[tuple, str] = {}
    names: dict[tuple, str] = {}
    missing: set[tuple] = set()
    queue = deque(dict.fromkeys(linked(summary_html)))
    while queue and len(rendered) < _MAX_KONTROLA_PAGES:
        key = queue.popleft()
        if key in rendered or key in missing:
            continue
        path, items = key
        response = client.get(f"{base}/{path}", params={**dict(items), **params})
        if response.status_code != 200:
            missing.add(key)
            continue
        rendered[key] = response.text
        names[key] = _local_name(path, items)
        queue.extend(k for k in linked(response.text) if k not in rendered)

    numbers = sorted({int(m.group(1)) for html in [summary_html, *rendered.values()]
                      for m in re.finditer(re.escape(base) + r"/strona/(\d+)/obraz\.png", html)})
    written = _write_images(client, base, params, out_dir, numbers)
    written |= _write_jpegs(client, base, params, out_dir,
                            [summary_html, *rendered.values()])

    target = out_dir / "kontrola"
    target.mkdir(parents=True, exist_ok=True)
    for key, html in rendered.items():
        (target / names[key]).write_text(
            _rewrite_links(html, base, depth=1, pages=names, images=written),
            encoding="utf-8")
    return names, written


def _write_jpegs(client: TestClient, base: str, params: dict, out_dir: Path,
                 pages: list[str]) -> set[tuple]:
    """The JPEGs the cards link to - a strip of the page and the whole page,
    framed - as files in `kontrola/obrazy/`.

    One file per distinct picture, however many cards link to it.  A page the
    machine can no longer render (the PDF is gone from the cache) is left out,
    and its links become empty images (`_rewrite_links`).
    """

    keys = {_jpeg_key(m) for html in pages for m in _jpeg_regex(base).finditer(html)}
    written: set[tuple] = set()
    for key in sorted(keys):
        _, number, query = key
        wanted = {**dict(parse_qsl(query.lstrip("?"))), **params}
        response = client.get(f"{base}/strona/{number}/obraz.jpg", params=wanted)
        if response.status_code != 200:
            continue
        folder = out_dir / "kontrola" / "obrazy"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / _jpeg_name(key)).write_bytes(response.content)
        written.add(key)
    return written


def _write_images(client: TestClient, base: str, params: dict, out_dir: Path,
                  numbers: list[int]) -> set[int]:
    """The pictures of the PDF's pages the kontrola's pages show, as files.

    Files in `kontrola/obrazy/` rather than `data:` addresses because a card
    shows its page's picture as a crop, and a page of cards would carry the same
    PNG once per card.  Which of them could be rendered is returned: the route
    answers 404 when this machine no longer holds the PDF.
    """
    written: set[int] = set()
    for number in numbers:
        response = client.get(f"{base}/strona/{number}/obraz.png", params=params)
        if response.status_code != 200:
            continue
        folder = out_dir / "kontrola" / "obrazy"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"strona-{number}.png").write_bytes(response.content)
        written.add(number)
    return written


def _flat(roots) -> list:
    out, stack = [], list(reversed(roots))
    while stack:
        node = stack.pop()
        out.append(node)
        stack.extend(reversed(node.children))
    return out


def _get(node, name):
    """A field of a unit that a hand-built test node may not have."""
    try:
        return node[name]
    except (KeyError, IndexError):
        return None


def _plain_part(value: str, start: int, end: int, formulas: list) -> str:
    """`value[start:end]` escaped, with every formula that lies wholly inside it typeset.

    A formula that straddles the edge of a marked stretch stays the linear text it
    is in `value`: cutting a formula in two would leave neither half readable.
    """
    pieces, at = [], start
    for f_start, f_end, html in formulas:
        if f_start >= at and f_end <= end:
            pieces.append(escape(value[at:f_start]))
            pieces.append(html)
            at = f_end
    pieces.append(escape(value[at:end]))
    return "".join(pieces)


def _with_tables(value: str, bracket: str, words: bool, blocks, track: bool = False) -> str:
    """An annex's text with the rows the table reader made (`parsing.tables`) drawn as `<table>`.

    A row is a line with a tab in it (or one that begins with a cell that spans - see
    `parsing.tables.span_prefix`), a table the rows that follow one another; every
    other line is marked and written as it always was, the lines joined with the
    newline they were.  The table is what the editor's Table extension reads -
    `<table><tbody><tr><td>` - and a cell is marked like any stretch of the text, so
    a bracketed wording in a cell keeps its strike-through or bold.  The cells are
    marked one by one: a bracket opened in one cell and closed in the next stays
    printed as it is, without a style.  A cell with paragraphs in it (`PARAGRAPH`, a
    list in a cell) is one `<p>` per paragraph.

    `track` says the text is an annex, whose wording is bracketed across its lines:
    `[` opens the wording that goes (struck through), `<` the one that comes (bold), and
    the bracket closes on the line that ends with it.  A table is marked with the style
    its first line stood in; the brackets of a table's own cells are not changes of style.
    """
    from ...parsing.tables import PARAGRAPH, is_row, split_span

    lines = value.split("\n")
    if not track and not any(is_row(line) for line in lines):
        return _marked(value, bracket, words, blocks)
    out: list[str] = []
    plain: list[str] = []
    rows: list[str] = []
    style = [bracket]

    def mode_of(line: str) -> str:
        if track:
            if line.startswith("["):
                style[0] = "traci_moc"
            elif line.startswith("<"):
                style[0] = "wejdzie_w_zycie"
        return style[0]

    def close_on(line: str) -> None:
        if track and (line.endswith("]") or line.endswith(">")):
            style[0] = bracket

    def flush_plain() -> None:
        # With `track` each line was marked on its own, as its style came to it; without
        # it the stretch of lines is marked together, as it always was.
        if plain:
            text = "\n".join(plain)
            out.append(text if track else _marked(text, bracket, words, None))
            plain.clear()

    def flush_rows() -> None:
        if rows:
            out.append("<table><tbody>" + "".join(rows) + "</tbody></table>")
            rows.clear()

    for line in lines:
        if is_row(line):
            flush_plain()
            cells = []
            for cell in line.split("\t"):
                rowspan, colspan, cell = split_span(cell)
                if PARAGRAPH in cell:
                    body = "".join(f"<p>{_marked(part, style[0], words, None)}</p>"
                                   for part in cell.split(PARAGRAPH))
                else:
                    body = _marked(cell, style[0], words, None)
                span = (f' rowspan="{rowspan}"' if rowspan > 1 else "") + \
                       (f' colspan="{colspan}"' if colspan > 1 else "")
                cells.append(f"<td{span}>{body}</td>")
            rows.append(f"<tr>{''.join(cells)}</tr>")
        else:
            flush_rows()
            mode = mode_of(line)
            plain.append(_marked(line, mode, words, None) if track else line)
            close_on(line)
    flush_plain()
    flush_rows()
    return "".join(out)


def _marked(value: str, bracket: str, words: bool = True, blocks=None) -> str:
    """A stretch of a provision with its change marked in the few styles the editor knows.

    The words keep their brackets as the act prints them - `[old]` and `<new>` - so the
    file reads the same with every style stripped; on top of that the old wording is
    struck through and the new one bold.  Words in brackets inside a sentence are marked
    one by one, and a provision that is bracketed as a whole is marked as a whole.

    `blocks` is the unit's `blocks` column: a formula it records is written as the
    node the editor's Mathematics extension reads (`formulas.py`), inside whatever
    mark the stretch around it carries.
    """
    from ...margin import inline_spans

    formulas = export_formulas_in(value, blocks)
    # A formula is not a change: "[(P − Po) − (K − Am − Kfd)] × 30 %" has the brackets
    # of a struck-through stretch, and is not one.
    spans = [span for span in inline_spans(value) if not any(
        span[0] < end and start < span[1] for start, end, _html in formulas)] if words else []
    if spans:
        pieces, at = [], 0
        for start, end, status, _inner in spans:
            pieces.append(_plain_part(value, at, start, formulas))
            tag = "s" if status == "traci_moc" else "strong"
            pieces.append(f"<{tag}>{_plain_part(value, start, end, formulas)}</{tag}>")
            at = end
        pieces.append(_plain_part(value, at, len(value), formulas))
        return "".join(pieces)
    whole = _plain_part(value, 0, len(value), formulas)
    if bracket == "traci_moc":
        return f"<s>{whole}</s>"
    if bracket == "wejdzie_w_zycie":
        return f"<strong>{whole}</strong>"
    return whole


#: What an article that only changes other acts says in its opening words: "w ustawie …
#: wprowadza się następujące zmiany", "otrzymuje brzmienie", "dodaje się".
_CHANGING = re.compile(r"wprowadza\s+si[eę]|zmienia\s+si[eę]|otrzymuje\s+brzmienie|dodaje\s+si[eę]|skre[sś]la\s+si[eę]",
                       re.I)


def _is_changing(node) -> bool:
    return node["unit_type"] == "article" and bool(
        _CHANGING.search(" ".join(filter(None, (node["intro_text"], node["text"])))))


def _lines(node, depth: int, out: list, marker: bool = True) -> None:
    """The unit and everything under it as one line each, indented by depth.

    Without `marker` the unit's own number is left out (the units under it keep
    theirs): the wording that will replace a provision stands right after that
    provision, whose number already says which one it is.
    """
    indent = "\u00a0" * 4 * depth
    if node["unit_type"] == "interlude":
        out.append(f"{indent}{escape(node['text'] or '')}")
        return
    bracket = _get(node, "bracket") or ""
    line = [escape(unit_marker(node))] if marker else []
    if node["heading"]:
        line.append(f"<strong>{escape(node['heading'])}</strong>")
    for value in (node["intro_text"], node["text"]):
        if value:
            line.append(_marked(value, bracket, blocks=_get(node, "blocks")))
    out.append(indent + " ".join(line))
    for child in node.children:
        _lines(child, depth + 1, out)
    if node["outro_text"]:
        out.append(indent + _marked(node["outro_text"], bracket,
                                    blocks=_get(node, "blocks")))


#: The units that are never named.  A wrzutka is words between two units, not a unit
#: anybody refers to; a tiret (and a double one) has no number, so it is referred to
#: through the point or paragraph it belongs to and stays the words of that one.
_NEVER_NAMED = ("interlude", "tiret", "double_tiret")


def unit_name(node) -> str:
    """The name a unit carries in `data-name`: one step of the way a reader cites it.

    An outside script builds a search tree from the nested `<ul><li>` and offers each
    name as a filter, so a name has to say what kind of unit it is: not "1." or "2)",
    which tell a ustęp from a punkt only by their punctuation, but "ust. 1", "pkt 2",
    "lit. a", "§ 3", "art. 5" - the steps of a citation as the act prints one
    (`parsing.markers.citation_fragment`, the same steps the `citation` column joins).
    The tree gives the rest: "pkt 2" hangs under "ust. 1" under "art. 5".

    A unit above the article (część, księga, tytuł, dział, rozdział, oddział) and an
    annex are named by their label as printed, "Dział I", "Rozdział 3": neither the
    title nor the provisions the unit holds are part of the name, since the tree under
    it already lists those and a name that repeats them changes whenever an article is
    added.  An empty string is a unit that is not named: a tiret, a wrzutka, or a
    provision with no number to cite it by.
    """
    from ...parsing.markers import CONTENT_LEVEL, citation_fragment

    unit_type = node["unit_type"]
    if unit_type in _NEVER_NAMED:
        return ""
    if unit_type in CONTENT_LEVEL:
        return citation_fragment(unit_type, node["number"]) if node["number"] else ""
    return (unit_marker(node) or "").strip()


def _name_attribute(node, named) -> str:
    """` data-name="…"` for a unit that is named, nothing for one that is not.

    `named` is the set of `unit_type`s that get a name, or `None` for every unit that
    has one.  A unit with no name is written with no attribute rather than with an
    empty one: the reader treats both alike, and the shorter file is the plainer one.
    """
    if named is not None and node["unit_type"] not in named:
        return ""
    name = canonical_superscripts(unit_name(node))
    return f' data-name="{escape(name, quote=True)}"' if name else ""


def _render_changing_article(node, named=None) -> str:
    """An article of changes as one paragraph, a unit to a line.

    Points and letters of such an article are not a list anybody would make of
    them: they are the steps of one change, with quoted wording that has points
    and letters of its own.  Nested lists would set each of those as an item of its
    own, and the editor cannot tell the quoted ones from the ones that are the
    article's, so it is one paragraph broken into lines, and depth is shown by
    indenting with non-breaking spaces, which every editor keeps.
    """
    out: list = []
    _lines(node, 0, out)
    # The article is named like any other; the units inside it are lines of one
    # paragraph, not items, so there is no `<li>` of theirs to carry a name.
    return f"<li{_name_attribute(node, named)}><p>" + "<br>".join(out) + "</p></li>"


def _pending_wording(node, line: str | None, inline: bool) -> str:
    """The wording that will replace a provision, to stand after that provision, and the note about it last.

    It is not an `<li>` of its own: an item is a unit of the act as it stands, and the
    process that builds a law from this file makes a unit of every item, so a second
    item for the same provision would be a second "pkt 2".  For the same reason its own
    number is not printed again.  The wording comes first, bold and in its brackets as
    elsewhere; `line`, which says from when and by which act, closes the item in
    italics and parentheses, so the law is read through before the remark on it.  A
    wording with units under it is a line to each, like an article of changes
    (`_lines`).

    `inline` is whether it can go on in the provision's own line; otherwise (the
    provision has units under it, or the new wording has) it is a paragraph of its own
    at the end of the item.
    """
    lines: list = []
    _lines(node, 0, lines, marker=False)
    closing = f" <em>({escape(line)})</em>" if line else ""
    if inline and len(lines) == 1:
        return f" {lines[0]}{closing}"
    return "<p>" + "<br>".join(lines) + f"{closing}</p>"


def _in_parentheses(line: str) -> str:
    """A change line as it reads inside parentheses after the provision: no capital to open it."""
    return line[:1].lower() + line[1:]


def _change_in_parentheses(said: str | None) -> str:
    """The change note of a provision, as it is written after the provision.

    The note is printed as the act's text is, so its indices are `[32]` as often as
    they are Unicode superscripts.  They are set as superscripts here, the way every
    other index of the text is (`text.superscript_indices`), so the note is not the one
    place a reader sees `300[32]`; `superscripts_as_sup` then sets them as `<sup>`.
    """
    from ...margin import change_line

    line = change_line(said) if said else "Zmiana: nota nieodczytana"
    return superscript_indices(_in_parentheses(line))


def _render_plain_node(node, notes=None, shown=None, named=None, pending=None) -> str:
    """One unit as an `<li>`, its children nested as a `<ul>` inside it.

    `notes` maps a citation to the margin note that speaks for it (see
    `margin.notes_by_citation`); a provision that carries a change - bracketed as a
    whole, or with bracketed words - is followed by a note in italics and parentheses
    that says what changes and from when: the provision first, as it stands, and the
    change after it.  `shown` holds the citations already given such a note.

    `pending` is the wording that will replace this provision (the same provision
    printed a second time, in "< >"); it follows the provision inside the same item,
    ahead of the note, instead of being an item of its own (`_pending_wording`).

    `named` says which units carry `data-name` (`_name_attribute`).
    """
    from ...margin import change_line, inline_spans

    if _is_changing(node):
        return _render_changing_article(node, named)
    if node["unit_type"] == "interlude":
        # A wrzutka has no marker of its own - its dash is part of the text the
        # PDF printed - so it is flagged for whatever reads the list next, and
        # the text follows the tag directly rather than after the space that
        # separates a marker from its text.
        return f"<li data-no-marker>{escape(node['text'] or '')}</li>"
    bracket = _get(node, "bracket") or ""
    blocks = _get(node, "blocks")
    fields = [node["intro_text"], node["text"], node["outro_text"]]
    # Words in brackets inside a provision are a change only where a note says so: a
    # stretch like "< 5% & >" in a sum or a formula is not one.
    words = notes is not None and _get(node, "citation") in notes
    changes = bool(bracket) or (words and any(inline_spans(value) for value in fields))
    parts = [f"<li{_name_attribute(node, named)}>"]
    line = None
    # A point under a bracketed paragraph is covered by that paragraph's note.
    covered = bracket and _get(node, "parent_id") in (shown or {}).get("brackets", ())
    if notes is not None and shown is not None and changes and not covered \
            and _get(node, "citation") not in shown["lines"]:
        shown["lines"].add(_get(node, "citation"))
        said = notes.get(_get(node, "citation"))
        line = _change_in_parentheses(said)
    if bracket and shown is not None:
        shown["brackets"].add(_get(node, "id"))
    parts.append(escape(unit_marker(node)))
    if node["heading"]:
        parts.append(f" <strong>{escape(node['heading'])}</strong>")
    if node["intro_text"]:
        parts.append(f" {_marked(node['intro_text'], bracket, words, blocks)}")
    if node["text"]:
        parts.append(f" {_with_tables(node['text'], bracket, words, blocks, track=node['unit_type'] == 'annex')}")
    # With no second wording to show, the note closes the provision's own words, ahead
    # of the units under it, so that it reads as a remark on this unit and not on the
    # last of its points.
    if line and pending is None:
        parts.append(f" <em>({escape(line)})</em>")
    if node.children:
        parts.append("<ul>")
        parts.extend(_render_siblings(node.children, notes, shown, named))
        parts.append("</ul>")
    # The część wspólna reads on from the enumeration, so it stays outside the
    # <ul> of children rather than reading as one more of them.
    if node["outro_text"]:
        parts.append(f" {_marked(node['outro_text'], bracket, words, blocks)}")
    if pending is not None:
        parts.append(_pending_wording(pending, line,
                                      inline=not node.children and not node["outro_text"]))
    parts.append("</li>")
    return "".join(parts)


def _replaces(first, second) -> bool:
    """Whether two neighbouring units are one provision printed twice: the wording that goes and the one that comes."""
    if first["unit_type"] != second["unit_type"] or first["unit_type"] == "interlude":
        return False
    if not first["number"] or first["number"] != second["number"]:
        return False
    # An article of changes is laid out as one paragraph by its own rule, with no
    # place for a second wording, so such a pair stays two items.
    if _is_changing(first) or _is_changing(second):
        return False
    return {_get(first, "bracket") or "", _get(second, "bracket") or ""} == {"traci_moc", "wejdzie_w_zycie"}


def _render_siblings(nodes, notes=None, shown=None, named=None) -> list[str]:
    """The units of one level as items, a provision printed in two wordings as one item.

    Kancelaria prints a provision about to be replaced twice, "[old]" and then
    "<new>", and the parser stores two sibling units.  As two items they are two
    bullets with one number, and the outside process makes two units of them; here
    the one in force is the item and the other follows inside it, before the note.
    """
    out, at = [], 0
    while at < len(nodes):
        node = nodes[at]
        following = nodes[at + 1] if at + 1 < len(nodes) else None
        if following is not None and _replaces(node, following):
            old, new = (node, following) if (_get(node, "bracket") or "") == "traci_moc" else (following, node)
            out.append(_render_plain_node(old, notes, shown, named, pending=new))
            at += 2
            continue
        out.append(_render_plain_node(node, notes, shown, named))
        at += 1
    return out


def render_plain_html(act, roots: list, notes=(), named=None) -> str:
    """The whole act as one dependency-free HTML file, structured as nested
    `<ul><li>` rather than the `<div class="unit">` tree the live pages use.

    Built without Jinja: it is one small recursive function over the same tree
    `text.html` walks, and a plain list is what a reader wants when taking the
    act somewhere else entirely - pasted into a document, read by a screen
    reader, or opened with nothing but a text editor.  It is also what goes into a
    rich-text editor that keeps only bold, italic, strike-through, quotes and lists,
    so a change is carried in the words themselves: brackets as printed, the old
    wording struck through, the new one bold, and after the provision a note in italics
    and parentheses with the date and the act that makes it, taken from the margin
    note.  A provision printed in two wordings is one item: the wording that will
    replace it follows the one in force, not in an `<li>` of its own, and the note
    comes last.  A formula is the Mathematics
    extension's own inline node, `<span data-type="inline-math" data-latex="...">`
    (`formulas.py`), with the linear text as its content for readers that do not
    know the extension.

    It is also the input format of the process that builds a law from this file, and
    there a unit is a target a reference can point at only if its `<li>` carries a
    non-empty `data-name` (`references.py` reads it back), and an outside search
    offers the names as filters.  Every unit that can be cited is named by its step of
    a citation, "art. 5", "ust. 1", "pkt 2" (`unit_name`); `named`, a set of `unit_type`s, narrows that
    to the levels one jurisdiction refers to - only articles, say - and leaves the
    other units in the text, unnamed.
    """
    from ...margin import notes_by_citation

    named = None if named is None else frozenset(named)
    title = escape(act["title"])
    by_citation = notes_by_citation(_flat(roots), notes)
    shown = {"lines": set(), "brackets": set()}
    # The indices of unit numbers and cross-references ("art. 505¹", "art. 130¹ᵃ") are
    # Unicode superscripts drawn from four blocks, which a font renders unevenly; in
    # the file they are `<sup>` over plain characters (`superscripts_as_sup`).  The
    # `<title>` stays text - it cannot hold a tag.  The explanation under a formula
    # names its symbols in the same mathematical letters the formula is set in
    # ("𝐾𝑃 – oznacza kwotę podatku"), and the formula itself is drawn with plain ones
    # (`plain_math_letters`), so the explanation is given plain letters too.
    body = superscripts_as_sup(plain_math_letters(
        "".join(_render_siblings(roots, by_citation, shown, named))))
    heading = superscripts_as_sup(title)
    return (
        "<!doctype html>\n"
        "<html lang=\"pl\">\n"
        "<head>\n"
        "<meta charset=\"utf-8\">\n"
        f"<title>{title}</title>\n"
        "</head>\n"
        "<body>\n"
        f"<h1>{heading}</h1>\n"
        f"<ul>{body}</ul>\n"
        "</body>\n"
        "</html>\n"
    )


def export_act(settings: Settings, act_ref: str, out_dir: Path, na: str | None = None,
               wydanie: str | None = None, client: TestClient | None = None,
               html_only: bool = False) -> Path:
    """Render one act's Tekst and Kontrola pages, plus its PDF, into `out_dir`.

    With `html_only` the directory keeps nothing but `.html` files: the PDFs are
    not fetched at all (which also spares the source server a download per act)
    and the images the kontrola pages carry are dropped, so the links to them
    point nowhere.  That is the point of the variant - pages to read or to paste
    into an editor, not a mirror of the source.

    The Kontrola summary is `kontrola.html`; the views it leads to are in
    `out_dir/kontrola/`.

    `na` and `wydanie` pick the text the way every other act page does: a date
    selects the version in force then, `wydanie` selects a rendition no date
    reaches - `ujednolicony` for the act's own current text, a rendition code
    for a printing that was read and passed over.  With neither, the act's
    current text where it has one.  An act holds several texts, each read from
    its own PDF and each with its own differences, so an export is always of
    one particular text, never of "the act" in the abstract.

    Both are passed to the rendered pages as well as to the PDF lookup below,
    so `index.html`, `kontrola.html` and `act.pdf` in one directory are three
    views of the same text rather than three of whatever each resolved to.

    `client` lets a caller reuse one app across many exports rather than
    building a fresh one per act - `unified.export.all_unified_body` does, for
    both the cost of it and the reason any exporter that builds its app
    inside a job passes `interrupt_stale=False`: an app built *inside* a running job would
    otherwise sweep that very run's row as abandoned on every single call.
    Built with the startup sweep off when nobody passes one, too: `GET
    /export.zip` renders inside a server that is already running, and a sweep
    there would mark every import another process is working on as
    interrupted (and start the modules' schedulers a second time).
    """
    act_id = parse_act_id(act_ref)
    base = f"/act/{act_id.publisher}/{act_id.year}/{act_id.position}"
    params = {"export": 1, **({"na": na} if na else {}),
              **({"wydanie": wydanie} if wydanie else {})}

    out_dir.mkdir(parents=True, exist_ok=True)
    if client is None:
        client = TestClient(create_app(settings, interrupt_stale=False))

    text_response = client.get(base, params=params)
    text_response.raise_for_status()
    kontrola_response = client.get(base + "/kontrola", params=params)
    kontrola_response.raise_for_status()

    # The pages first, so that both files that link to them know which exist.
    pages, images = _export_kontrola_pages(
        client, base, params, out_dir, kontrola_response.text)
    (out_dir / "index.html").write_text(
        _rewrite_links(text_response.text, base, pages=pages, images=images),
        encoding="utf-8")
    (out_dir / "kontrola.html").write_text(
        _rewrite_links(kontrola_response.text, base, pages=pages, images=images),
        encoding="utf-8")

    with Database(settings.database_url) as db:
        view = viewing(db, act_id.publisher, act_id.year, act_id.position, na, wydanie)
        roots = nest(db.get_units(view.text["id"]))
        notes = db.get_margin_notes(view.text["id"])
    (out_dir / "plain.html").write_text(
        render_plain_html(view.act, roots, notes), encoding="utf-8"
    )
    # A version a module built was never published, so it has no PDF -
    # `kontrola.html` already explains that rather than showing a blank page,
    # and there is nothing here to fetch.  Mirrors kontrola.html's own guard:
    # a text imported before `kind` was tracked reads as `None`, not
    # "official", but it was still read from a real PDF.
    if view.text["kind"] != "derived" and not html_only:
        rendition = TextRendition(
            view.text["text_type"], view.text["file_name"], view.text["source_url"]
        )
        payload, _path = EliClient(settings).download(
            parse_act_id(view.act["eli"]), rendition
        )
        (out_dir / "act.pdf").write_bytes(payload)

    # The marked copy comes from the same route the server page links to, so
    # the export and the live page cannot drift apart.  It is built from the
    # saved copy: an act with none on disk (or a derived version, which never
    # had a PDF) gets a 404 here, and the links to it then say there is no
    # PDF instead of pointing at a file that is not there or at the plain PDF,
    # which would pass for the marked one.
    marked = None
    if view.text["kind"] != "derived" and not html_only:
        marked = client.get(base + "/pominiete/pdf", params=params)
    if marked is not None and marked.status_code == 200:
        (out_dir / MARKED_PDF).write_bytes(marked.content)
    else:
        for page in out_dir.rglob("*.html"):
            html = page.read_text(encoding="utf-8")
            fixed = _without_marked_pdf_links(html)
            if fixed != html:
                page.write_text(fixed, encoding="utf-8")

    if html_only:
        for leftover in [f for f in out_dir.rglob("*") if f.is_file() and f.suffix != ".html"]:
            leftover.unlink()
    return out_dir


def zip_export(out_dir: Path) -> Path:
    """Zip an exported directory next to itself; returns the archive path."""
    archive = shutil.make_archive(str(out_dir), "zip", root_dir=out_dir)
    return Path(archive)


def eli_slug(eli: str) -> str:
    """`DU/2010/1` as `DU-2010-1`, for a directory name."""
    return eli.replace("/", "-")
