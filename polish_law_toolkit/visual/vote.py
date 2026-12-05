"""A second reader agreeing: OCR's finding and PDFium's difference on one spot.

`independent_reading` re-reads each version's PDF with PDFium and stores where
that reading and the stored text disagree (`import_diffs`, `pdf_only` and
`program_only`).  OCR is a third reader, with a different way of being wrong:
a word it finds missing that PDFium also finds missing, on the same page, is
no longer one reader's misreading but two readers' agreement - the strongest
statement the check can make, `potwierdzone`.

Done when the page is read, never stored: `import_diffs` is rewritten by every
verification, so a level kept beside the page would outlive the difference it
was drawn from.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping, Sequence

from .compare import word_keys

#: The kinds of finding that say "the page has something the text lacks", which
#: is what a `pdf_only` difference says too.
_MISSING = ("word_missing", "number_missing", "number_differs", "unrecorded_text")

_GAP = re.compile(r"⟦(.*?)⟧", re.S)


def _gap(text: str | None) -> str:
    """What sits between the `⟦` and `⟧` of a difference's text."""
    found = _GAP.search(text or "")
    return found.group(1) if found else (text or "")


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def _agrees(finding: Mapping[str, Any], diff: Mapping[str, Any]) -> bool:
    kind = finding["kind"]
    if kind == "uncovered_line":
        if diff["kind"] != "program_only":
            return False
        ours = set(word_keys(finding["stored"]))
        return len(ours & set(word_keys(_gap(diff["stored_text"])))) >= 2
    if kind not in _MISSING or diff["kind"] != "pdf_only":
        return False
    gap = _gap(diff["source_text"])
    if finding["unit_id"] is not None and finding["unit_id"] == diff["unit_id"]:
        return True
    words = finding.get("words") or []
    if kind in ("number_missing", "number_differs"):
        return any(w and w in _digits(gap) for w in words)
    return any(w and w in word_keys(gap) for w in words)


def vote(pages: Sequence[dict[str, Any]],
         diffs: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The pages, with each finding PDFium agrees with raised to `potwierdzone`.

    A copy: the stored rows are not touched.  Only `mocne` and `wskazowka`
    are raised - a finding on a corrected line is a decision already made, and
    `informacja` is a note, so neither is promoted by a reader that agrees.
    """
    by_page: dict[int, list[Mapping[str, Any]]] = {}
    for diff in diffs:
        by_page.setdefault(diff["page"], []).append(diff)
    out = []
    for page in pages:
        found = by_page.get(page["page"])
        if not found or not page.get("findings"):
            out.append(page)
            continue
        raised = []
        for finding in page["findings"]:
            if finding["level"] in ("mocne", "wskazowka"):
                match = next((d for d in found if _agrees(finding, d)), None)
                if match is not None:
                    finding = {**finding, "level": "potwierdzone", "pdfium": match["id"]}
            raised.append(finding)
        out.append({**page, "findings": raised})
    return out
