"""Reading a slice of the corpus once, and keeping just enough of it to diff.

`take_snapshot` runs `extract_document` and `build_tree` over cached PDFs -
the parser's own output, not whatever an import happened to store - so two
snapshots taken from two working trees of the parser show exactly what
changed between them, nothing an already-imported database might be behind
on (and nothing that needs one: every act this reads from is identified by
its `data/cache` address, not by a row in `acts.sqlite3`).

What is kept per unit and per line is small on purpose: a fingerprint (page,
kind, a hash of the text) plus a short excerpt (`_EXCERPT_CHARS`), not the
whole wording - a snapshot of the full corpus (128 texts) would otherwise
carry most of Polish statute law. The excerpt is enough for `compare`'s
samples and for asking PDFium which of two wordings it backs more; anything
longer belongs to the database this tool deliberately stays out of.

Each PDF is opened, read and released before the next one, the same
discipline `pdf.extract` keeps for pages within one file (see its module
docstring) - a run over the whole corpus must not hold the whole corpus in
memory at once.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable

from ..parsing import build_tree
from ..parsing.model import Unit
from ..pdf import extract_document
from .facts import CACHE_ROOT

#: Where `polish_law_toolkit regresja --zapisz ETYKIETA` writes. Under `data/`, so
#: already covered by `.gitignore` (see CLAUDE.md) - a snapshot is a
#: developer's working file, not something the repository carries.
SNAPSHOT_DIR = Path(__file__).resolve().parents[2] / "data" / "regresja"

#: How much of a unit's or a line's own text is kept verbatim, for a
#: report's samples and for the PDFium judge. Not the whole wording - see
#: the module docstring.
_EXCERPT_CHARS = 200

#: Bumped whenever a field is added, renamed or dropped - `load_snapshot`
#: refuses a mismatch outright rather than reading a JSON shaped for an
#: older version of this module and silently mis-comparing it. 32 hex
#: characters, the same width `Difference.fingerprint` and `Check.fingerprint`
#: use, not because this is one of them (it identifies a *file*, not a
#: finding, and carries no approval), but so a `git grep` for a hash length
#: does not have to special-case this one.
_FORMAT_SEED = "polish_law_toolkit.regression.snapshot/2"
SNAPSHOT_FORMAT = hashlib.sha256(_FORMAT_SEED.encode("utf-8")).hexdigest()[:32]


class SnapshotFormatError(Exception):
    """A snapshot was written by a different version of this module."""


def _hash(text: str | None) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:32]


def key_for(eli: str, text_type: str) -> str:
    return f"{eli}|{text_type}"


@dataclass(slots=True)
class UnitFingerprint:
    citation: str
    unit_type: str
    page_from: int
    text_hash: str
    excerpt: str
    child_count: int


@dataclass(slots=True)
class LineFingerprint:
    page: int
    kind: str
    centered: bool
    text_hash: str
    excerpt: str


@dataclass(slots=True)
class TextSnapshot:
    eli: str
    text_type: str
    #: Of the PDF this was read from - so `compare` can tell "the parser
    #: changed" from "the Kancelaria republished the file", which need
    #: different reactions (the first is what this tool is for; the second
    #: means the snapshot itself is stale).
    sha256: str
    units: list[UnitFingerprint]
    lines: list[LineFingerprint]


@dataclass(slots=True)
class Snapshot:
    label: str
    texts: dict[str, TextSnapshot] = field(default_factory=dict)
    #: `key -> what went wrong`, for a text `take_snapshot` could not read at
    #: all (a scan with no text layer, a truncated download) - kept apart
    #: from `texts` rather than raising, so one bad file over a `--pelny` run
    #: of 128 does not lose the other 127.
    errors: dict[str, str] = field(default_factory=dict)


def _walk(unit: Unit) -> Iterable[Unit]:
    yield unit
    for child in unit.children:
        yield from _walk(child)


def _fingerprint_units(root: Unit) -> list[UnitFingerprint]:
    out: list[UnitFingerprint] = []
    for unit in _walk(root):
        if unit is root:
            continue  # the synthetic "act" wrapper `build_tree` returns, not a unit
        wording = "\x1f".join(part or "" for part in
                              (unit.heading, unit.intro_text, unit.text, unit.outro_text))
        out.append(UnitFingerprint(
            citation=unit.citation, unit_type=unit.unit_type, page_from=unit.page_from,
            text_hash=_hash(wording), excerpt=wording[:_EXCERPT_CHARS],
            child_count=len(unit.children),
        ))
    return out


def discover_texts(cache_root: Path = CACHE_ROOT, *,
                   full: bool = False) -> list[tuple[str, str, Path]]:
    """Every cached text, or - by default - one `U` and one `O`/`I` per act.

    The smoke default keeps a `--zapisz` run to the order of a few dozen
    files, so it stays a thing a developer runs before a commit rather than
    something reserved for the day before a merge; `full=True` (`--pelny`)
    reads the whole corpus.
    """
    out: list[tuple[str, str, Path]] = []
    if not cache_root.is_dir():
        return out
    for act_dir in sorted(p for p in cache_root.glob("*/*/*") if p.is_dir()):
        eli = "/".join(act_dir.parts[-3:])
        by_type: dict[str, Path] = {}
        for pdf in sorted(act_dir.glob("*.pdf")):
            text_type = pdf.name.split("_", 1)[0]
            by_type.setdefault(text_type, pdf)
        if full:
            out.extend((eli, text_type, path) for text_type, path in sorted(by_type.items()))
            continue
        if "U" in by_type:
            out.append((eli, "U", by_type["U"]))
        for text_type in ("O", "I"):
            if text_type in by_type:
                out.append((eli, text_type, by_type[text_type]))
                break
    return out


def take_snapshot(label: str, texts: Iterable[tuple[str, str, Path]]) -> Snapshot:
    """Read each `(eli, text_type, path)` and keep only its fingerprints.

    A text that cannot be read at all (a scan with no text layer, a file
    `extract_document` refuses for any other reason) is recorded in
    `Snapshot.errors` and skipped, not raised - one bad file must not lose
    the fingerprints of the rest of a `--pelny` run.
    """
    snapshot = Snapshot(label=label)
    for eli, text_type, path in texts:
        key = key_for(eli, text_type)
        try:
            payload = path.read_bytes()
            document = extract_document(payload)
            result = build_tree(document)
        except Exception as exc:  # noqa: BLE001 - reported per text, not raised
            snapshot.errors[key] = f"{type(exc).__name__}: {exc}"
            continue
        lines = [
            LineFingerprint(page=ln.page, kind=ln.kind, centered=ln.centered,
                            text_hash=_hash(ln.text), excerpt=ln.text[:_EXCERPT_CHARS])
            for ln in document.lines
        ]
        snapshot.texts[key] = TextSnapshot(
            eli=eli, text_type=text_type, sha256=hashlib.sha256(payload).hexdigest(),
            units=_fingerprint_units(result.root), lines=lines,
        )
    return snapshot


def save_snapshot(snapshot: Snapshot, directory: Path = SNAPSHOT_DIR) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{snapshot.label}.json"
    payload = {"label": snapshot.label, "format": SNAPSHOT_FORMAT,
              "texts": {key: asdict(text) for key, text in snapshot.texts.items()},
              "errors": snapshot.errors}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def load_snapshot(label: str, directory: Path = SNAPSHOT_DIR) -> Snapshot:
    path = directory / f"{label}.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    format_ = payload.get("format", 0)  # 0: written before the format field existed
    if format_ != SNAPSHOT_FORMAT:
        raise SnapshotFormatError(
            f"{path}: migawka w formacie {format_}, ten kod czyta format "
            f"{SNAPSHOT_FORMAT} - zrób ją ponownie z bieżącym kodem.")
    texts = {}
    for key, raw in payload["texts"].items():
        texts[key] = TextSnapshot(
            eli=raw["eli"], text_type=raw["text_type"], sha256=raw["sha256"],
            units=[UnitFingerprint(**u) for u in raw["units"]],
            lines=[LineFingerprint(**ln) for ln in raw["lines"]],
        )
    return Snapshot(label=payload["label"], texts=texts, errors=payload.get("errors", {}))
