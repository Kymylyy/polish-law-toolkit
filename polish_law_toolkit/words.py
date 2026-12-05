"""Word-level primitives shared by everything that compares two texts.

Two quite different comparisons need the same tokenising:

* `diffing.py` compares a stored provision against the PDF lines it came from,
  to find out whether the *import* is faithful;
* `versions/` compares the same provision at two points in time, to find out
  what the *legislature* changed.

They answer different questions and label their findings in different
vocabularies, but both work on the same notion of a word, so that notion lives
here rather than in either of them.
"""

from __future__ import annotations

import difflib
import re
from typing import Iterable, Mapping, Any

#: A word, or a single character of punctuation.  Polish diacritics are letters.
WORD_RE = re.compile(r"[0-9A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż]+|[^\s]")
_ALNUM = re.compile(r"[^0-9A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż]+")

#: The text-bearing columns of a unit, in the order they read.
TEXT_FIELDS = ("heading", "intro_text", "text", "outro_text")


def tokens(text: str) -> list[str]:
    return WORD_RE.findall(text or "")


def squash(parts: Iterable[str]) -> str:
    """Everything but the letters and digits removed, for comparing shapes."""
    return _ALNUM.sub("", "".join(parts)).lower()


def content(unit: Mapping[str, Any]) -> str:
    """Everything a unit says, in reading order, markers excluded.

    Markers are not text: `Art. 505¹.` lives in `unit_type` and `number`.  So
    this is the wording alone, which is what both a similarity score and a
    version diff want to compare.
    """
    return " ".join(
        str(unit[field]) for field in TEXT_FIELDS
        if field in unit.keys() and unit[field]
    ).strip()


def cut_points(text: str) -> tuple[list[str], list[int]]:
    """The words of a passage, and where each one starts.

    A diff that reports its findings by joining tokens back together with single
    spaces mangles the text it is meant to show - `poz. 1672,` comes back as
    `poz . 1672 ,`.  Keeping the offsets means a run of words can be rendered as
    the slice of the original it actually was, spacing and punctuation intact.
    The final cut point is the end of the text, so slicing `[cuts[i], cuts[j]]`
    works for any run, including the last.
    """
    matches = list(WORD_RE.finditer(text or ""))
    return [m.group() for m in matches], [m.start() for m in matches] + [len(text or "")]


def similarity(left: str, right: str) -> float:
    """How alike two passages are, from 0.0 to 1.0.

    Compared as sequences of words rather than characters, so a changed ending
    costs one word rather than a dozen letters.  Two empty passages are
    identical - a heading that is absent on both sides is not a difference.
    """
    a, b = tokens(left), tokens(right)
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def plural(n: int, one: str, few: str, many: str) -> str:
    """`n` with its Polish noun in the right form.

    Polish counts in three: 1 uwaga, 2-4 uwagi, 5+ uwag - and the teens go with
    the last of those, so 12 takes `many` while 22 takes `few`.  Interpolating a
    single fixed form gets it wrong for most numbers, which is how the interface
    came to say "1 uwag".

    Lived in `web.rendering` until `completeness` needed to label a count too,
    and could not reach it: that module is a pure function over a database row
    precisely so that the page showing a gap and the page offering to fill it
    cannot disagree, and a module with that job must not import the web layer.
    A rule for declining a noun is a word-level primitive, so it lives here.
    """
    n = int(n)
    from . import i18n

    if i18n.CURRENT.get() != i18n.DEFAULT:
        # English has two forms; the catalog keeps them as "one|other" under the
        # three Polish ones joined the same way (`i18n_catalog.wanted`).
        forms = i18n.load(i18n.CURRENT.get()).get(f"{one}|{few}|{many}")
        if forms and "|" in forms:
            singular, other = forms.split("|", 1)
            return f"{n} {singular if n == 1 else other}"
    if n == 1:
        return f"{n} {one}"
    tens, units = n % 100, n % 10
    if 2 <= units <= 4 and not 12 <= tens <= 14:
        return f"{n} {few}"
    return f"{n} {many}"


def number(value: float) -> str:
    """A number as a Polish reader writes it: no trailing `.0`, a comma for the point.

    The schedule's interval is a float, and the pages printed it through
    `round(1)` as "co 12.0 h" - a programmer's number in a sentence.
    """
    text = f"{float(value):.1f}".rstrip("0").rstrip(".")
    return text.replace(".", ",")


def file_size(size: int | None) -> str:
    """A file's size in the unit a reader thinks in: "2,3 MB" rather than 2437788."""
    if not size:
        return "—"
    for unit, scale in (("MB", 1024 * 1024), ("KB", 1024)):
        if size >= scale:
            return f"{number(size / scale)} {unit}"
    return f"{size} B"
