"""Footnotes, sidenotes, and putting a wrapped word back together.

A footnote is set below a rule in a smaller face and refers upward by number;
a sidenote sits in the margin column `lines` found.  Both have to be lifted
out of the body text before anything reads it as a provision.

`join_wrapped` is here because it needs what the footnotes leave behind: a
vocabulary of the words this document actually uses, which is the only way to
tell `badawczo-\nrozwojowej` (one hyphenated word) from `uzasadnie-\nnie`
(one word broken by the line).
"""

from __future__ import annotations

import re
from collections import Counter

from ..text import superscript_indices

from .model import FOOTNOTE_START, Footnote, Notice, PdfLine


# --------------------------------------------------------------------------- #
# footnotes
# --------------------------------------------------------------------------- #


def _assemble_footnotes(
    lines: list[PdfLine],
    vocabulary: Counter[str] | None = None,
) -> tuple[list[Footnote], dict[int, int], list[Notice]]:
    """Collect footnotes, stitching the ones that continue on the next page.

    `vocabulary` is the act's own words, for `join_wrapped` to resolve a
    hyphen at a line end by; without it the hyphen is kept.

    A note opens with its number set as a *superscript*, which is what
    distinguishes it from an enumeration inside a note ("1) dyrektywy ...") set
    at full size.  A line with no number of its own only continues the note
    most recently opened if it sits in that note's own block - the same page,
    or the top of the next one.  Anything else is drifting small type with no
    number and no open block to join, so it is reported rather than glued onto
    whatever note happened to be last, however far back that was.

    The number does not always share a row with the note's own text: some
    typesettings (the PCC's 2010 and 2015 printings, the CIT's 1993 one) set
    it far enough above the note's first line that `_cluster_chars_into_lines`
    splits it into a row of its own, with no body-size glyph beside it for
    `_render_line` to measure "raised" against - so `lead_ref` never fires and
    the whole note is lost as drifting small type.  Such a row is nothing but
    the bare marker (`FOOTNOTE_START` with an empty remainder), and is read as
    an opening number exactly like a genuine `lead_ref` would be - guarded by
    requiring the number to be *larger* than the one last opened, since
    numbering only ever moves forward and a bare `1)` heading an enumeration
    inside a note's own text must not be mistaken for note 1 starting over.
    """
    notes: list[Footnote] = []
    provenance: dict[int, int] = {}
    stray: list[Notice] = []
    buf: list[str] = []
    pending: list[int] = []
    current: int | None = None
    last_opened = 0
    page = 0
    last_page: int | None = None

    def flush() -> None:
        nonlocal current
        if current is not None:
            notes.append(Footnote(
                current, superscript_indices(join_wrapped(buf, vocabulary)), page))
            for idx in pending:
                provenance[idx] = current
        current = None
        buf.clear()
        pending.clear()

    for i, ln in enumerate(lines):
        if ln.kind != "footnote" or not ln.text:
            continue
        split_ref: int | None = None
        if ln.lead_ref is None:
            match = FOOTNOTE_START.match(ln.text.strip())
            if match and not match.group(2):
                number = int(match.group(1))
                if number > last_opened:
                    split_ref = number
        if ln.lead_ref is not None or split_ref is not None:
            flush()
            current = ln.lead_ref if ln.lead_ref is not None else split_ref
            last_opened = current
            page = ln.page
            buf = [] if split_ref is not None else [ln.text]
            pending.append(i)
            last_page = ln.page
        elif current is not None and last_page is not None and ln.page in (last_page, last_page + 1):
            buf.append(ln.text)
            pending.append(i)
            last_page = ln.page
        else:
            stray.append(
                Notice(
                    kind="stray_small_type",
                    page=ln.page,
                    line_index=i,
                    bbox=(ln.x0, ln.bbox_y0, ln.x1, ln.bbox_y1),
                    detail=(
                        "Wiersz drobnego druku bez numeru przypisu i poza "
                        "blokiem przypisu otwartym na tej stronie."
                    ),
                )
            )
    flush()
    return notes, provenance, stray


_PRINT_DATE = re.compile(r"^\s*\d{4}-\d{2}-\d{2}\s*")


def _collect_margin_notes(
    lines: list[PdfLine], vocabulary: Counter[str] | None = None,
) -> tuple[list[str], dict[int, int]]:
    """Join the runs of right-margin lines that make up one annotation.

    Margin annotations are set in their own narrow column, and two of them can
    sit side by side; grouping by page and by left edge keeps them apart instead
    of interleaving their lines into one unreadable sentence.

    Also returns which of ``lines`` fed which note (1-based, matching the
    position in the returned, de-duplicated list), so every margin line can be
    traced to a home the way a body or footnote line already can.
    """
    groups: dict[tuple[int, int], list[tuple[int, PdfLine]]] = {}
    order: list[tuple[int, int]] = []
    margin = [(i, ln) for i, ln in enumerate(lines) if ln.kind == "margin"]
    # The print date stamped in the foot of a page starts the note's row at its own, much
    # further left, x0 - so by x0 the row is in a column of its own and the note loses its
    # middle line ("... wejdzie w życie z dn." and then, elsewhere, "1.01.2027 r. (Dz.").
    # Such a row is of the column of the note lines nearest to it on the page.
    stamped = {i for i, ln in margin if _PRINT_DATE.match(ln.text) and _PRINT_DATE.sub("", ln.text)}
    for i, ln in margin:
        column = int(ln.x0 // 20)
        if i in stamped:
            near = [(abs(other.top - ln.top), int(other.x0 // 20)) for j, other in margin
                    if j not in stamped and other.page == ln.page]
            column = min(near)[1] if near else column
        key = (ln.page, column)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append((i, ln))
    raw: list[tuple[str, list[int]]] = []
    for key in order:
        block = sorted(groups[key], key=lambda p: p[1].top)
        run_idx: list[int] = []
        run_text: list[str] = []
        last_top = -1e9
        for i, ln in block:
            # The print date the Kancelaria stamps in the foot of a page ("2026-11-05")
            # sits in the margin column too, on the row of the note's last line, and
            # was read as the note's first word: "2026-11-05 U. z 2026 r. poz.".
            text = _PRINT_DATE.sub("", ln.text)
            if run_text and ln.top - last_top > 3 * ln.size:
                raw.append((join_wrapped(run_text, vocabulary), run_idx))
                run_idx, run_text = [], []
            run_idx.append(i)
            run_text.append(text)
            last_top = ln.top
        if run_text:
            raw.append((join_wrapped(run_text, vocabulary), run_idx))

    notes: list[str] = []
    seen: dict[str, int] = {}
    provenance: dict[int, int] = {}
    for text, idxs in raw:
        number = seen.get(text)
        if number is None:
            notes.append(text)
            number = len(notes)
            seen[text] = number
        for i in idxs:
            provenance[i] = number
    return notes, provenance


WORD_RE = re.compile(r"[A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż]{3,}")


def build_vocabulary(lines: list[PdfLine]) -> Counter[str]:
    """How often the document uses each word - the corpus for de-hyphenation.

    Counts rather than a plain set, because a word that occurs exactly once may
    be the very fragment we are trying to classify.
    """
    words: Counter[str] = Counter()
    for ln in lines:
        words.update(w.lower() for w in WORD_RE.findall(ln.text))
    return words


#: The invisible hyphen a typesetter sets where a word may be broken.
SOFT_HYPHEN = "\u00ad"


def join_wrapped(parts: list[str], vocabulary: Counter[str] | None = None) -> str:
    """Join wrapped lines, resolving a hyphen at the end of a line.

    A trailing hyphen is ambiguous in Polish legal typesetting.  It may split one
    word across lines ("uzasadnie-" + "nie") or it may be the hyphen of a real
    compound that happens to fall at the line end ("celno-" + "skarbowego").
    Two things resolve it:

    * if the next line opens with a hyphen too, the compound's hyphen was simply
      repeated, so it is certainly a compound;
    * otherwise we ask the act itself - if the two halves glued together are a
      word the document uses elsewhere, the hyphen was a line break.

    With no corpus to consult the hyphen is kept, because that reproduces what is
    actually printed rather than inventing a word.
    """
    text = ""
    for part in parts:
        part = part.strip()
        if not part:
            continue
        if not text:
            text = part
            continue
        if text.endswith(SOFT_HYPHEN):
            # An optional hyphen at a line's end is not the writer's hyphen: the
            # typesetter broke the word there.  Taken for ordinary text it left
            # "księ\u00ad gi" - a space inside the word and an invisible
            # character that defeats search and citation (B2, 1 190 times).
            text = text[:-1] + part
            continue
        if text.endswith("-") and not text.endswith(" -") and part[:1] != " ":
            if part.startswith("-"):
                text = text + part[1:]
                continue
            if _is_split_word(text, part, vocabulary):
                text = text[:-1] + part
                continue
            text = text + part
            continue
        text = f"{text} {part}"
    return re.sub(r"\s+", " ", text.replace(SOFT_HYPHEN, "")).strip()


#: What may follow a hyphen left hanging on a prefix: "nie- lub małoletni".
SUSPENDED_PREFIX_CONJUNCTIONS = frozenset({"lub", "albo", "oraz", "czy", "ani", "bądź", "względnie"})


def _is_split_word(text: str, part: str, vocabulary: Counter[str] | None) -> bool:
    """Decide whether a trailing hyphen split one word across two lines.

    Two questions, asked of the act's own vocabulary:

    1. do the halves glued together spell a word the act uses elsewhere?  If so
       the hyphen was a line break ("uzasadnie-" + "nie" -> *uzasadnienie*);
    2. otherwise, does the second half stand as a word on its own?  In a genuine
       compound it does ("celno-" + *skarbowego*), while the tail of a split word
       does not ("niewystar-" + *czający*).  The tail has to occur at least twice,
       since this very line already contributes one occurrence of it.
    """
    if not vocabulary:
        return False
    head = WORD_RE.findall(text[:-1])
    tail_words = WORD_RE.findall(part)
    if not head or not part[:1].islower():
        return False
    tail = tail_words[0] if tail_words else ""
    # "nie-" at a line's end is the prefix of the word that goes on ("nie-" +
    # "możliwe", art. 32 § 2 of the Ordynacja), never the start of a compound:
    # nothing is spelled "nie-możliwe", and a "nie-" before a conjunction ("nie- lub
    # niepełnoletni") is the suspended-prefix idiom, whose tail is no word to glue.
    # The act's own vocabulary cannot say so when the glued word occurs once, and
    # the tail "możliwe" then reads as a word in its own right - a compound.
    if (head[-1].lower() == "nie" and part.lstrip().startswith(tail) and len(tail) >= 3
            and tail.lower() not in SUSPENDED_PREFIX_CONJUNCTIONS):
        return True
    if (head[-1] + tail).lower() in vocabulary:
        return True
    return vocabulary.get(tail.lower(), 0) < 2
