"""The visual check for one act: doing it, and saying what has been done.

`polish_law_toolkit wizualna` and the panel's job both come through `generate_for_act`,
so the two cannot come to read a PDF differently - the same reason
`reprocess` is the one place an act is reprocessed.  The status half
(`state_of`) is pure: the panel and the tests hand it a row of
`Database.visual_summary` and get back one word, compared against
`VISUAL_VERSION`, which nothing compared before.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .. import modules
from ..eli_client import TextRendition
from ..pdf import extract_document
from . import OCR_NOW, OCR_OFF, VISUAL_VERSION
from .run import record

#: The states a version can be in, as the panel words them.
NONE, CURRENT, OLDER, MIXED = "brak", "aktualna", "starsza", "mieszana"


def page_range(text: str | None) -> set[int] | None:
    """`3`, `2-5` or `2-5,9` as a set of page numbers; `None` for all pages.

    Raises `ValueError` for anything else, including an empty part or a range
    that runs backwards - a typo in a form must not quietly mean "all pages".
    """
    if not text or not text.strip():
        return None
    pages: set[int] = set()
    for part in text.split(","):
        first, dash, last = part.strip().partition("-")
        low, high = int(first), int(last if dash else first)
        if low < 1 or high < low:
            raise ValueError(part)
        pages.update(range(low, high + 1))
    return pages


def state_of(summary: dict, current: str = VISUAL_VERSION) -> str:
    """One word for a row of `visual_summary`."""
    versions = summary["versions"]
    if not summary["pages"]:
        return NONE
    if len(versions) > 1:
        return MIXED
    return CURRENT if versions == [current] else OLDER


@dataclass
class Generated:
    """What happened to one stored version."""
    file_name: str
    failure: str | None = None       # a Polish sentence; `None` when stored
    missing: bool = False            # the PDF is neither in an archive nor in the cache


def archived_pdf(db, act, text) -> bytes | None:
    """The text's own file where a module keeps one (`Module.stored_pdf`).

    The archive of tekst ujednolicony PDFs is the only place those files are
    sure to be: they are not fetched through the download cache that the texts of other
    modules go through.  Reading the cache alone, the check could never read a
    tekst ujednolicony - every one of them was left with its pages "w kolejce"
    and nobody able to read them.  Asked first, for every text: the cache is
    keyed by file name and the Kancelaria republishes under one name, so for
    an older publication it holds a later file than the one that was read.
    """
    for source in modules.loaded("stored_pdf"):
        kept = source(db, act["id"], text["sha256"])
        if kept is not None:
            return kept
    return None


def generate_for_act(
    db, client, act, act_ref, *, pages: set[int] | None = None, ocr: bool = True,
    on_text: Callable[[str], None] | None = None, only_text_id: int | None = None,
    on_progress: Callable[[int, int, str, int, int], None] | None = None,
    pending_only: bool = False,
) -> list[Generated]:
    """Look at every stored PDF of an act and record what was seen.

    Reads from the disk cache only - nothing is downloaded - and skips derived
    versions, which have no PDF.  `ocr=False` is layer 1 alone; `ocr=True`
    reads every page, whatever the page count - the import itself never does,
    it leaves the reading to this.

    `pending_only` is that job: it takes only the pages an import left
    `w_kolejce`, in the versions that have any, so finishing the queue does not
    redo what is already read.  A version whose file has gone from the cache
    cannot be read by anyone, and its waiting pages are settled as `blad`
    rather than left claiming to be queued.
    """
    from ..eli_client import cached_under

    results: list[Generated] = []
    texts = [t for t in db.get_texts(act["id"])
             if t["file_name"] and t["source_format"] != "derived"
             and (only_text_id is None or t["id"] == only_text_id)]
    waiting: dict[int, set[int]] = {}
    if pending_only:
        for t in texts:
            held_pages = set(db.pending_ocr_pages(t["id"]))
            if pages is not None:
                held_pages &= pages
            waiting[t["id"]] = held_pages
        texts = [t for t in texts if waiting[t["id"]]]
    # How many pages the whole run will look at, for a progress bar.  Known
    # from the stored page count before any file is opened; corrected as each
    # PDF is read, because a text stored without a count (or a page range
    # reaching past the end) would otherwise leave the total wrong for good.
    def planned(text) -> int:
        if pending_only:
            return len(waiting[text["id"]])
        count = text["page_count"] or 0
        return len([n for n in pages if n <= count]) if pages is not None and count else (
            len(pages) if pages is not None else count)

    total = sum(planned(t) for t in texts)
    done_before = 0
    for index, text in enumerate(texts, start=1):
        if on_text:
            on_text(text["file_name"])
        kept = archived_pdf(db, act, text)
        held = (kept, None) if kept is not None else client.cached(
            cached_under(text, act_ref),
            TextRendition(text["text_type"], text["file_name"], text["source_url"]))
        if held is None:
            total -= planned(text)
            if pending_only:
                db.settle_pending_ocr(text["id"], "blad")
                db.conn.commit()
            results.append(Generated(text["file_name"], missing=True,
                                     failure="brak pliku w pamięci podręcznej"))
            continue
        document = extract_document(held[0], position=(
            act["position"] if text["text_type"] in ("O", "I") else None))
        wanted = waiting[text["id"]] if pending_only else pages
        own = (len([n for n in wanted if 1 <= n <= document.page_count])
               if wanted is not None else document.page_count)
        total += own - planned(text)

        def on_page(done: int, _of: int, _index=index, _name=text["file_name"],
                    _before=done_before) -> None:
            if on_progress:
                on_progress(_before + done, total, _name, _index, len(texts))

        failure = record(db, text["id"], held[0], document, pages=wanted,
                         ocr=OCR_NOW if ocr else OCR_OFF, on_page=on_page)
        if pending_only:
            # Whatever is still waiting now cannot be read by running again: the
            # page is past the end of a file that has changed, or the renderer
            # refused the file.  Left `w_kolejce` it would be offered forever.
            db.settle_pending_ocr(text["id"], "blad")
            db.conn.commit()
        done_before += own
        results.append(Generated(text["file_name"], failure=failure))
    return results
