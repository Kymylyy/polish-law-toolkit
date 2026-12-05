"""The last few PDFs read, kept so the editor can answer quickly.

Reading a four-hundred-page consolidated text out of a PDF takes the better
part of a minute; building a tree from lines already read takes a moment.  The
correction editor shows the operator what their change does by parsing again,
so the difference between those two numbers is the difference between an editor
somebody can work in and one they cannot.

Two documents, no more.  A read one is tens of megabytes of lines, and an
operator works on one act at a time - the second slot is there so that moving
between two versions of the same act does not throw the first away.  Nothing
here is correctness-bearing: a miss costs time and nothing else, the file is
read from the same disk cache either way, and `act_texts.sha256` is still
computed from the bytes actually stored.

Keyed on the file's digest rather than on a `text_id`, because a re-import
mints a new `text_id` for the same file - which is exactly what applying a
correction does, and would otherwise evict the document on the way past.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Any

from ..eli_client import EliClient, TextRendition
from .. import modules
from ..pdf import extract_document

#: How many read documents to keep.  See the module docstring for why it is two.
KEEP = 2

_lock = threading.Lock()
_held: "OrderedDict[str, tuple[bytes, Any]]" = OrderedDict()


def source_act(text: Any, fallback: Any):
    """Which act's cache a version's PDF lives under (`modules.source_act`)."""
    return modules.source_act(text, fallback)


def peek(text: Any) -> tuple[bytes, Any] | None:
    """The document if it is already in hand, without reading anything.

    Reading a four-hundred-page PDF is the better part of a minute, and doing
    it inside the request that merely *opens* the editor would make the first
    click look like a hang.  So the editor shows what it can without paying
    that, and asks before paying it.
    """
    digest = _digest(text)
    with _lock:
        held = _held.get(digest)
        if held is not None:
            _held.move_to_end(digest)
        return held


def _digest(text: Any) -> str:
    return text["sha256"] or f"{text['text_type']}|{text['file_name']}"


def read(settings: Any, act_id: Any, text: Any) -> tuple[bytes, Any]:
    """The bytes and the read document of one stored version.

    From the disk cache, so nothing is fetched; `EliClient.download` falls back
    to the network only where the cached copy has gone missing since the import
    that wrote it.
    """
    digest = _digest(text)
    held = peek(text)
    if held is not None:
        return held
    rendition = TextRendition(text["text_type"], text["file_name"], text["source_url"])
    payload, _path = EliClient(settings).download(source_act(text, act_id), rendition)
    document = extract_document(payload)
    with _lock:
        _held[digest] = (payload, document)
        _held.move_to_end(digest)
        while len(_held) > KEEP:
            _held.popitem(last=False)
    return payload, document
