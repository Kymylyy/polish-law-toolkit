"""Error messages Word printed into the consolidated texts, and cutting them off.

Kancelaria Sejmu typesets the consolidated texts from Word files, and a field
that failed to update leaves its error message in the printed text - in the PDF
of the Ordynacja podatkowa, "Nie znaleziono żadnych pozycji spisu treści." sits
in italic at the head of the line that opens art. 86a, glued to it without a
space.  It is not part of the act, and it is not harmless either: a line that no
longer *begins* with "Art." opens no article, so the points of art. 86a were read
as points of the chapter, and every article after it was then turned down
because the chapter's last child was a punkt (see `TreeBuilder._may_open`).

So the message is cut off the line before anything reads it.  The list below is
deliberately explicit - a phrase is added here, with a test, when somebody finds
it in a file; guessing at "anything that looks like an error" would one day cut
a real sentence.  Cutting it is a change of the text, so the reader does not do
it silently: `extract` records every cut as a `word_field_error` note on the
line, which `verify` puts before a person with the original line as evidence.
"""

from __future__ import annotations

import re

#: What Word prints for a field it could not fill.  Matched at the very start of
#: a line only, and only when the line goes on after it - a line that is nothing
#: but the message has no text to rescue and is left for the usual accounting.
FIELD_ERRORS = (
    "Nie znaleziono żadnych pozycji spisu treści.",
    "Błąd! Nie można odnaleźć źródła odwołania.",
    "Błąd! Nie zdefiniowano zakładki.",
)

_FIELD_ERROR_RE = re.compile(
    r"^(?P<message>" + "|".join(re.escape(m) for m in FIELD_ERRORS) + r")\s*(?=\S)"
)


_ANYWHERE_RE = re.compile(
    r"(?<=[.;:])(?P<message>" + "|".join(re.escape(m) for m in FIELD_ERRORS) + r")"
)


def strip_field_error(text: str) -> tuple[str, str | None]:
    """`text` without a Word field error, and the message that was cut.

    The second item is None when the line held none, in which case the first is
    `text` unchanged.

    The message is cut from the head of the line, and also from the middle of
    it: in art. 178 of the Kodeks karny it stands after the paragraph marker
    ("§ 1a.Błąd! Nie zdefiniowano zakładki.) Skazując …"), where a head-only
    match let it through into the stored text.  A ")" glued to it is cut with
    it only when the rest of the line would otherwise close a bracket nobody
    opened, so a real parenthesis of the act is left alone.
    """
    match = _FIELD_ERROR_RE.match(text)
    if match is not None:
        return text[match.end():], match.group("message")
    match = _ANYWHERE_RE.search(text)
    if match is None or match.end() >= len(text.rstrip()):
        # Nothing after it to rescue: left for the usual accounting.
        return text, None
    before, after = text[:match.start()], text[match.end():]
    if after.startswith(")") and (before + after).count(")") > (before + after).count("("):
        after = after[1:]
    return before + " " + after.lstrip(), match.group("message")
