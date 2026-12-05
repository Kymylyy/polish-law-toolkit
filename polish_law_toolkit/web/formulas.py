"""A provision's formulas as the editor's Mathematics extension reads them.

The PDF reader keeps every formula it collapsed to a single line (see
`polish_law_toolkit.pdf.blocks`) twice: as that linear text, which is what the unit's own
`text` holds, and as `blocks`, the pieces it was set from (numerator,
denominator, tail).  `plain.html` goes into Tiptap, whose Mathematics extension
parses `<span data-type="inline-math" data-latex="...">` into an atom node and
draws it with KaTeX; a formula that stays linear text is only ever text there.

The node is inline on purpose.  A provision is one `<li><p>` of running words, and
the formula sits in the middle of that sentence ("... według wzoru: <formula>,
gdzie:"); a block node could not stand inside the paragraph without splitting the
provision in two.  The span keeps the linear text as its content, so a reader that
does not know the extension (a browser, a text editor, a screen reader) still
shows `(licznik) / (mianownik)` rather than an empty gap - Tiptap ignores the
content of an atom.

The words of a formula are Polish prose ("suma kwalifikowanego dochodu"), not
symbols, so they go through `\\text{}`; only the operators and numbers between
them are typeset as math.
"""

from __future__ import annotations

import json
import re
import unicodedata
from html import escape

#: What the act prints for an operator, and the LaTeX that draws it.  The PDF
#: sets the multiplication dot as U+2219, which KaTeX has no glyph for.  The
#: asterisk (U+2217 in CambriaMath, or a plain `*`) is a times sign too: left out,
#: it fell inside a `\text{}` run with the number after it ("∗ 1,3"), so the
#: factor was set as a word.
_OPERATORS = {
    "∙": r"\cdot", "⋅": r"\cdot", "·": r"\cdot", "×": r"\times",
    "∗": r"\ast", "*": r"\ast",
    "÷": r"\div", "/": "/", "−": "-", "–": "-", "+": "+", "=": "=",
    "(": "(", ")": ")", "[": "[", "]": "]", "%": r"\%",
    "≤": r"\le", "≥": r"\ge", "<": "<", ">": ">",
}
_SPLIT = re.compile("([" + re.escape("".join(_OPERATORS)) + "])")

#: Characters that LaTeX reads as commands, even inside `\text{}`.
_TEXT_ESCAPES = {
    "\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "$": r"\$", "&": r"\&",
    "#": r"\#", "_": r"\_", "^": r"\^{}", "~": r"\~{}",
}


#: Mathematical Alphanumeric Symbols: the italic `𝐾𝑃` and `𝑊𝐵` some acts set their
#: symbols in instead of an italic face.  Inside `\text{}` KaTeX draws them in
#: whatever font has the glyph, if any does, and a reader comparing "𝑊B" in a
#: formula with "WB" in its explanation sees two symbols.
_MATH_LETTERS = re.compile("[\U0001D400-\U0001D7FF]")


def plain_math_letters(text: str) -> str:
    """Every mathematical italic, bold or script letter or digit as the plain one it stands for."""
    if not text:
        return text
    return _MATH_LETTERS.sub(lambda m: unicodedata.normalize("NFKC", m.group()), text)


def _text(chunk: str) -> str:
    chunk = plain_math_letters(chunk)
    return r"\text{" + "".join(_TEXT_ESCAPES.get(c, c) for c in chunk) + "}"


def _number(token: str) -> str:
    # A bare comma is an operator-like separator to KaTeX and gets a space after
    # it; braces make it the decimal comma the act prints.
    return re.sub(r"(?<=\d),(?=\d)", "{,}", token)


def _items(text: str) -> list[tuple[str, str, str]]:
    """The pieces of one line as `(kind, latex, printed)`.

    A chunk between two operators whose tokens are all numbers, single letters
    or the multiplication `x` is typeset as math, token by token ("0,5 x W");
    a chunk with a real word in it stays one `\\text{}` run, because the words
    of a formula are Polish prose and a lone "w" or "z" in it is a preposition.
    A token set wholly in mathematical letters ("𝐾𝑃") is a symbol, not a word:
    the act chose the math face for it, so it is drawn as one italic name.
    """
    items: list[tuple[str, str, str]] = []
    for chunk in _SPLIT.split(text):
        if chunk in _OPERATORS:
            items.append(("op", _OPERATORS[chunk], chunk))
            continue
        tokens = chunk.split()
        if not tokens:
            continue
        kinds = []
        for token in tokens:
            plain = plain_math_letters(token)
            if re.fullmatch(r"[\d.,]+", plain):
                kinds.append("num")
            elif len(plain) == 1 and plain.isalpha():
                kinds.append("var")
            elif plain.isalnum() and all(_MATH_LETTERS.fullmatch(c) for c in token):
                kinds.append("sym")
            else:
                kinds = []
                break
        if not kinds:
            items.append(("text", _text(" ".join(tokens)), chunk))
            continue
        for kind, token in zip(kinds, tokens):
            plain = plain_math_letters(token)
            latex = {"num": _number(plain), "sym": r"\mathit{" + plain + "}"}.get(kind, plain)
            items.append((kind, latex, plain))
    return items


def linear_to_latex(text: str, *, after_operand: bool = False) -> str:
    """One line of a formula - words, numbers, operators - as LaTeX.

    The act prints multiplication as a lone `x` ("0,5 x W"), which is a times
    sign when an operand stands before it and the letter x otherwise.
    `after_operand` says the line continues something already written - a
    fraction - so a leading `x` has its operand.
    """
    items = _items(text)
    out: list[str] = []
    for at, (kind, latex, printed) in enumerate(items):
        if kind == "var" and printed == "x":
            before = items[at - 1] if at else None
            operand = (before is not None and (
                before[0] in ("num", "var", "sym", "text") or before[2] in (")", "]", "%")
            )) or (before is None and after_operand)
            if operand and at + 1 < len(items):
                latex = r"\cdot"
        out.append(latex)
    return " ".join(out)


def _split_punctuation(text: str) -> tuple[str, str]:
    """A formula's closing `.`/`,`/`;` is the sentence's, so it stays outside."""
    body = text.rstrip(" .,;:")
    return body, text[len(body):].strip()


def _fraction_in_equation(parts: list[str]) -> bool:
    """Whether three stacked lines are numerator, `lhs = rest`, denominator."""
    top, middle, bottom = parts
    return (middle.count("=") == 1 and "=" not in top and "=" not in bottom
            and bool(top.strip()) and bool(bottom.strip().strip(" .,;:")))


def formula_latex(block: dict) -> tuple[str, str] | None:
    """The LaTeX of one block and the punctuation that ends it, or `None`.

    `None` for a kind or shape this does not know: the formula then stays the
    linear text it always was.
    """
    parts = block.get("parts") or []
    kind = block.get("kind")
    if kind == "fraction" and len(parts) == 3:
        numerator, denominator, tail = parts
        tail, closing = _split_punctuation(tail)
        # The reader sometimes leaves the sentence's full stop at the end of a
        # line of the formula instead of in the tail ("... jurysdykcji .").
        numerator, ended = _split_punctuation(numerator)
        denominator, also = _split_punctuation(denominator)
        closing = closing or also or ended
        latex = (r"\displaystyle \frac{" + linear_to_latex(numerator) + "}{"
                 + linear_to_latex(denominator) + "}")
        if tail:
            latex += " " + linear_to_latex(tail)
        return latex, closing
    if kind == "equation_fraction" and len(parts) == 4:
        # The reader found the bar itself (`pdf.blocks`): what stood before it, the
        # numerator, the denominator and what stood after, so nothing here has to
        # guess which of three lines is which.
        lead, numerator, denominator, tail = parts
        tail, closing = _split_punctuation(tail)
        if not tail:
            denominator, closing2 = _split_punctuation(denominator)
            closing = closing or closing2
        latex = r"\displaystyle "
        if lead.strip():
            latex += linear_to_latex(lead) + " "
        latex += (r"\frac{" + linear_to_latex(numerator) + "}{"
                  + linear_to_latex(denominator) + "}")
        if tail.strip():
            latex += " " + linear_to_latex(tail, after_operand=True)
        return latex, closing
    if kind == "stacked" and len(parts) == 3 and _fraction_in_equation(parts):
        # Three lines with the equals sign on the middle one are a fraction whose
        # bar the PDF does not draw: the fraction stands right after the sign
        # and the rest of the middle line goes on after it ("Z = [K%-3%/K%] x ...").
        top, middle, bottom = parts
        bottom, closing = _split_punctuation(bottom)
        left, rest = middle.split("=", 1)
        rest, ended = _split_punctuation(rest)
        latex = (r"\displaystyle " + linear_to_latex(left + "=") + r" \frac{"
                 + linear_to_latex(top) + "}{" + linear_to_latex(bottom) + "}")
        if rest.strip():
            latex += " " + linear_to_latex(rest, after_operand=True)
        return latex, closing or ended
    if kind == "stacked" and parts:
        # Every line the PDF stacked is a line of the formula.
        last, closing = _split_punctuation(parts[-1])
        lines = [linear_to_latex(p) for p in (*parts[:-1], last)]
        if len(lines) == 1:
            return lines[0], closing
        return r"\begin{gathered} " + r" \\ ".join(lines) + r" \end{gathered}", closing
    return None


def readable(block: dict) -> str | None:
    """The formula as a line a person can read, "KP = (WB × SP) / (100 + SP)", or `None`.

    Both the editor export and the page use it for what stands inside a formula's
    node, so a reader without the Mathematics extension or KaTeX is not shown the
    order the PDF was read in.  A block the reader made from the bar itself
    (`equation_fraction`) already has its `text` in the formula's order.

    For a block stored before that, the block's own `text` is the PDF's lines in the order they were set - the
    numerator, then the line with the equals sign, then the denominator - which read
    straight through is "WB × SP KP= 100 + SP" (a plain fraction's text is already
    "(licznik) / (mianownik)", so only the equation set over three lines needs this).
    That text is all a reader sees where
    the Mathematics extension is not there (it draws the LaTeX and ignores what is in
    the span), and it was handed on as it stood.  Put back in the order of the
    formula it is the same words, with the bar of the fraction said as a "/".
    """
    parts = block.get("parts") or []
    kind = block.get("kind")
    if kind == "stacked" and len(parts) == 3 and _fraction_in_equation(parts):
        top, middle, bottom = parts
        bottom, _ = _split_punctuation(bottom)
        left, rest = middle.split("=", 1)
        rest, _ = _split_punctuation(rest)
        line = f"{left.strip()} = ({top.strip()}) / ({bottom.strip()})"
        return f"{line} {rest.strip()}" if rest.strip() else line
    return None


def shown_text(block: dict, closing: str) -> str:
    """What stands inside a formula's node for a reader that cannot draw it.

    The formula in the order a person reads it, without the sentence's closing
    punctuation (that stays outside the node).
    """
    shown = readable(block)
    if shown is not None:
        return shown
    text = block["text"]
    return text[: len(text) - len(closing)] if closing and text.endswith(closing) else text


def _node(block: dict) -> str | None:
    """The `<span>` the Mathematics extension parses, then the closing punctuation."""
    made = formula_latex(block)
    if made is None:
        return None
    latex, closing = made
    shown = shown_text(block, closing)
    return ('<span data-type="inline-math" data-latex="%s">%s</span>%s'
            % (escape(latex, quote=True), escape(plain_math_letters(shown)), escape(closing)))


def _legend_lines(block: dict) -> str | None:
    """The legend of a formula's symbols, one entry to a line, or `None`.

    "Z – ..., K – ..., S – ..." is a list in the act and a paragraph in the unit's
    text; in HTML a newline is a blank, so the entries are told apart by `<br>`.  Only
    the entries the reader recognised after a formula are in such a block, so no other
    text of the act is ever broken into lines by this.
    """
    parts = [p for p in block.get("parts") or [] if isinstance(p, str) and p.strip()]
    if len(parts) < 2:
        return None
    return "<br>" + "<br>".join(escape(p.strip()) for p in parts)


def formulas_in(value: str | None, blocks) -> list[tuple[int, int, str]]:
    """Where each formula of `blocks` stands in `value`, with the markup for it.

    `blocks` is the unit's `blocks` column as it comes: JSON text, a list, or
    nothing.  A block whose recorded text no longer appears verbatim - a later
    change reworded the provision - is left as plain text rather than guessed at,
    the same rule the live page follows (`render_unit_text`).  Overlaps keep the
    first.
    """
    if not value or not blocks:
        return []
    if isinstance(blocks, str):
        try:
            blocks = json.loads(blocks)
        except ValueError:
            return []
    found: list[tuple[int, int, str]] = []
    for block in blocks:
        if not isinstance(block, dict) or not block.get("text"):
            continue
        at = value.find(block["text"])
        html = (_legend_lines(block) if block.get("kind") == "legend" else _node(block)) \
            if at != -1 else None
        if html is not None:
            found.append((at, at + len(block["text"]), html))
    found.sort()
    kept: list[tuple[int, int, str]] = []
    for start, end, html in found:
        if not kept or start >= kept[-1][1]:
            kept.append((start, end, html))
    return kept


#: The export's layout of a formula printed in running text (`export_formulas_in`).
#: The act's own words: a formula opens "… według wzoru:" and its symbols are explained
#: after "w którym poszczególne symbole oznaczają:" or "gdzie:", one "SYMBOL – opis"
#: a line.  Those words are the only thing that marks the formula, since the PDF
#: reader sets a formula printed in the text face as ordinary words.
_FORMULA_TRIGGER = re.compile(r"\b(?:wzoru|wzorem|wzór):")
_LEGEND_INTRO = re.compile(r"\b(?:w kt[óo]rym|w kt[óo]rych|gdzie)\b[^:<]{0,160}:")
_SYMBOL = r"[A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż0-9]{1,5}"
_LEGEND_ENTRY = re.compile(_SYMBOL + r" – ")
_LEGEND_SYMBOL = re.compile(r"(?:^|(?<=[,;] ))(" + _SYMBOL + r") – ")
_LEGEND_SEPARATOR = re.compile(r"(?<=[,;]) (?=" + _SYMBOL + r" – )")
#: A formula longer than this is a stretch of prose that happens to follow "wzoru:".
_MAX_FORMULA = 200

#: Where a formula that starts a line stands: sixteen no-break spaces from the margin,
#: so it sits off the text the way it is set in the act.
EXPORT_INDENT = "\u00a0" * 16
_BREAK = "<br>"


def text_formula_latex(text: str, symbols) -> str | None:
    """The LaTeX of a formula printed as a line of text, or `None` if it is not one.

    Every word of it must be one of its `symbols` (the letters its legend explains),
    a number, an operator or a lone `x` that multiplies; a bare operand standing next
    to another ("100 % WKW") means the reader set the formula out of order, and it is
    left as the text the act printed rather than drawn wrong.
    """
    plain = plain_math_letters(text).strip()
    items = _items(plain)
    if not items:
        return None
    for kind, _latex, printed in items:
        if kind == "text" and any(token not in symbols for token in printed.split()):
            return None
        if kind == "var" and printed != "x" and printed not in symbols:
            return None
    for left, right in zip(items, items[1:]):
        ends = left[0] != "op" or left[2] in (")", "]", "%")
        starts = right[0] != "op" or right[2] in ("(", "[")
        if ends and starts and "x" not in (left[2], right[2]):
            return None
    latex = linear_to_latex(plain)
    for symbol in sorted(symbols, key=len, reverse=True):
        if len(symbol) > 1:
            latex = latex.replace(r"\text{" + symbol + "}", r"\mathit{" + symbol + "}")
    return r"\displaystyle " + latex


def _formula_layout(value: str, block_spans: list[tuple[int, int]]) -> list[tuple[int, int, str]]:
    """The line breaks and typeset formulas of every "wzoru: … w którym …: X – …" in `value`.

    Returns replacements `(start, end, markup)` on `value`'s own offsets.  A formula that
    `blocks` already records keeps its node and only gets the breaks around it.  A formula
    without a legend is left alone: the layout needs the explanation to know it is one.
    """
    plain = plain_math_letters(value)
    if len(plain) != len(value):
        return []
    out: list[tuple[int, int, str]] = []
    at = 0
    while True:
        trigger = _FORMULA_TRIGGER.search(plain, at)
        if trigger is None:
            return out
        at = trigger.end()
        intro = _LEGEND_INTRO.search(plain, trigger.end())
        if intro is None:
            continue
        raw = plain[trigger.end():intro.start()]
        # The dash before "gdzie:" is the separator the act prints, not part of the formula.
        body = raw.strip().rstrip("–").rstrip()
        if not body or len(body) > _MAX_FORMULA:
            continue
        after = intro.end()
        legend_at = after + len(plain[after:]) - len(plain[after:].lstrip())
        legend = plain[legend_at:]
        if not _LEGEND_ENTRY.match(legend):
            continue
        symbols = [m.group(1) for m in _LEGEND_SYMBOL.finditer(legend)]
        body_at = trigger.end() + len(raw) - len(raw.lstrip())
        body_end = body_at + len(body)
        out.append((trigger.end(), body_at, _BREAK + EXPORT_INDENT))
        if not any(start < body_end and end > body_at for start, end in block_spans):
            latex = text_formula_latex(body, symbols)
            if latex is not None:
                out.append((body_at, body_end, '<span data-type="inline-math" data-latex="%s">%s</span>'
                            % (escape(latex, quote=True), escape(body))))
        out.append((body_end, intro.start(), _BREAK))
        out.append((after, legend_at, _BREAK))
        for separator in _LEGEND_SEPARATOR.finditer(legend):
            out.append((legend_at + separator.start(), legend_at + separator.end(), _BREAK))
        at = legend_at + len(legend)
    return out


def export_formulas_in(value: str | None, blocks) -> list[tuple[int, int, str]]:
    """What `plain.html` replaces in `value`: the recorded formulas and the layout of the text ones.

    `formulas_in` gives the nodes of the formulas `blocks` records.  On top of them the
    export lays out a formula the reader left in the text ("według wzoru: … w którym …:
    a – …"): the formula goes on a line of its own, drawn as a node when its symbols
    are explained and its words are all symbols, and each explained symbol on a line of
    its own, as the act sets them.  The live page does not do this; it shows the text.
    """
    recorded = formulas_in(value, blocks)
    if not value:
        return recorded
    found = list(recorded)
    found += _formula_layout(value, [(start, end) for start, end, _ in recorded])
    found.sort(key=lambda item: (item[0], item[1]))
    kept: list[tuple[int, int, str]] = []
    for start, end, html in found:
        if not kept or start >= kept[-1][1]:
            kept.append((start, end, html))
    return kept
