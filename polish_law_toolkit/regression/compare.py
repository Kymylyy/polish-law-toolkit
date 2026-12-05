"""Turning two snapshots into what changed, grouped so a person can read it.

A single code change touches many texts the same way - a line reclassified,
a unit gained or lost a child - and a report that lists every one of them
per text is 128 walls of numbers, not an answer. `compare_snapshots` instead
groups by *what kind* of change happened across the whole corpus: "12 tekstów
straciło jednostkę typu `punkt`", not twelve separate paragraphs saying so.

The PDFium judge (`judge_changed_units`, wrapping
`verify.independent.word_alignment_score`) only runs where it can mean
something: a unit whose wording changed between snapshots taken from the
*same* PDF (`sha256` unchanged) - the parser moved, not the source. A text in
`report.republished` is skipped outright - comparing against a PDF that also
changed would confuse the two causes - and one whose change sits past
`_EXCERPT_CHARS` is reported as "poza fragmentem" rather than judged: the two
excerpts read identical, so scoring them would compare one wording against
itself and call that a verdict. Every PDF this asks about is opened once per
text, not once per changed unit in it - `_judge_text` takes every change for
one key together.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from ..verify.independent import word_alignment_score
from .facts import CACHE_ROOT
from .snapshot import Snapshot, TextSnapshot


@dataclass(slots=True)
class UnitChange:
    key: str            # "eli|text_type"
    citation: str
    kind: str            # "added" | "removed" | "changed"
    unit_type: str
    #: The page the *new* reading puts this unit on (falls back to the old
    #: one for a removed unit) - `UnitFingerprint.page_from`, kept here so
    #: the judge does not have to look either snapshot back up by citation.
    page: int = 0
    old_excerpt: str = ""
    new_excerpt: str = ""
    #: "bliżej" | "dalej" | "bez zmian" | "poza fragmentem" | "" (not judged
    #: at all - a text in `report.republished`, or not "changed") - see the
    #: module docstring for what each one means.
    verdict: str = ""


@dataclass(slots=True)
class LineChange:
    key: str
    kind: str            # "added" | "removed"
    page: int
    line_kind: str
    excerpt: str = ""


@dataclass(slots=True)
class RegressionReport:
    old_label: str
    new_label: str
    only_in_old: list[str] = field(default_factory=list)   # keys
    only_in_new: list[str] = field(default_factory=list)
    republished: list[str] = field(default_factory=list)   # keys where sha256 differs
    unit_changes: list[UnitChange] = field(default_factory=list)
    line_changes: list[LineChange] = field(default_factory=list)

    def figures(self) -> dict[str, int]:
        """Counts for the CLI report - grouped, not one line per text."""
        return {
            "tylko_w_starej": len(self.only_in_old),
            "tylko_w_nowej": len(self.only_in_new),
            "opublikowane_ponownie": len(self.republished),
            "jednostki_zmienione": sum(1 for c in self.unit_changes if c.kind == "changed"),
            "jednostki_dodane": sum(1 for c in self.unit_changes if c.kind == "added"),
            "jednostki_usuniete": sum(1 for c in self.unit_changes if c.kind == "removed"),
            "bliżej_pdfium": sum(1 for c in self.unit_changes if c.verdict == "bliżej"),
            "dalej_od_pdfium": sum(1 for c in self.unit_changes if c.verdict == "dalej"),
            "poza_fragmentem": sum(1 for c in self.unit_changes if c.verdict == "poza fragmentem"),
            "wiersze_dodane": sum(1 for c in self.line_changes if c.kind == "added"),
            "wiersze_usuniete": sum(1 for c in self.line_changes if c.kind == "removed"),
        }

    def by_unit_type(self) -> dict[tuple[str, str], int]:
        """`(unit_type, kind) -> count`, across the whole corpus - the grouping
        that makes "12 tekstów straciło jednostkę typu punkt" one line."""
        out: dict[tuple[str, str], int] = {}
        for change in self.unit_changes:
            out[(change.unit_type, change.kind)] = out.get((change.unit_type, change.kind), 0) + 1
        return out


def _by_citation(units) -> dict[str, list]:
    """Units grouped by citation, each group in document order.

    A citation is not unique within a text (art. 299c three times in an act that
    repeats it), so a dict keyed by it kept only the last and silently lost the
    changes to the others.  The n-th unit of a citation in one snapshot is
    compared with the n-th in the other.
    """
    grouped: dict[str, list] = {}
    for unit in units:
        grouped.setdefault(unit.citation, []).append(unit)
    return grouped


def _unit_diff(key: str, old: TextSnapshot, new: TextSnapshot) -> list[UnitChange]:
    old_by_citation = _by_citation(old.units)
    new_by_citation = _by_citation(new.units)
    changes: list[UnitChange] = []
    for citation, olds in old_by_citation.items():
        for unit in olds[len(new_by_citation.get(citation, ())):]:
            changes.append(UnitChange(key=key, citation=citation, kind="removed",
                                      unit_type=unit.unit_type, page=unit.page_from,
                                      old_excerpt=unit.excerpt))
    for citation, news in new_by_citation.items():
        olds = old_by_citation.get(citation, [])
        for before, unit in zip(olds, news):
            if before.text_hash != unit.text_hash or before.child_count != unit.child_count:
                changes.append(UnitChange(key=key, citation=citation, kind="changed",
                                          unit_type=unit.unit_type, page=unit.page_from,
                                          old_excerpt=before.excerpt, new_excerpt=unit.excerpt))
        for unit in news[len(olds):]:
            changes.append(UnitChange(key=key, citation=citation, kind="added",
                                      unit_type=unit.unit_type, page=unit.page_from,
                                      new_excerpt=unit.excerpt))
    return changes


def _line_diff(key: str, old: TextSnapshot, new: TextSnapshot) -> list[LineChange]:
    # Multisets, not sets: two identical lines on one page are two lines, and
    # losing or gaining one of them is a change a set cannot see.
    def keyed(snapshot):
        return {(ln.page, ln.kind, ln.text_hash): ln for ln in snapshot.lines}

    old_lines = Counter((ln.page, ln.kind, ln.text_hash) for ln in old.lines)
    new_lines = Counter((ln.page, ln.kind, ln.text_hash) for ln in new.lines)
    by_key_old, by_key_new = keyed(old), keyed(new)
    changes: list[LineChange] = []
    for (page, kind, text_hash), count in (old_lines - new_lines).items():
        ln = by_key_old[(page, kind, text_hash)]
        changes.extend(LineChange(key=key, kind="removed", page=page, line_kind=kind,
                                  excerpt=ln.excerpt) for _ in range(count))
    for (page, kind, text_hash), count in (new_lines - old_lines).items():
        ln = by_key_new[(page, kind, text_hash)]
        changes.extend(LineChange(key=key, kind="added", page=page, line_kind=kind,
                                  excerpt=ln.excerpt) for _ in range(count))
    return changes


def judge_changed_units(report: RegressionReport, cache_root=CACHE_ROOT) -> None:
    """Fill in `UnitChange.verdict` for every "changed" unit it safely can.

    Mutates `report.unit_changes` in place, grouped by `key` so each text's
    PDF is opened once no matter how many of its units changed. A key in
    `report.republished` is skipped outright - see the module docstring.
    """
    republished = set(report.republished)
    by_key: dict[str, list[UnitChange]] = {}
    for change in report.unit_changes:
        if change.kind == "changed" and change.old_excerpt and change.new_excerpt:
            by_key.setdefault(change.key, []).append(change)
    for key, changes in by_key.items():
        if key in republished:
            continue
        eli, text_type = key.split("|", 1)
        act_dir = cache_root / eli
        if not act_dir.is_dir():
            continue
        candidates = sorted(act_dir.glob(f"{text_type}_*.pdf"))
        if not candidates:
            continue
        pdf_bytes = candidates[0].read_bytes()
        for change in changes:
            _judge_one(change, pdf_bytes)


def _judge_one(change: UnitChange, pdf_bytes: bytes) -> None:
    if change.old_excerpt == change.new_excerpt:
        # The excerpts read identical, but `text_hash` differed - the change
        # is real but sits past `_EXCERPT_CHARS`, where this has no wording
        # to hand PDFium. Scoring two identical fragments would compare a
        # wording against itself and report that as a verdict.
        change.verdict = "poza fragmentem"
        return
    pages = {change.page, change.page + 1} if change.page else None
    old_score = word_alignment_score(pdf_bytes, _single_row(change.unit_type, change.old_excerpt),
                                     pages=pages)
    new_score = word_alignment_score(pdf_bytes, _single_row(change.unit_type, change.new_excerpt),
                                     pages=pages)
    if new_score.coverage > old_score.coverage:
        change.verdict = "bliżej"
    elif new_score.coverage < old_score.coverage:
        change.verdict = "dalej"
    else:
        change.verdict = "bez zmian"


def _single_row(unit_type: str, text: str) -> list[dict]:
    return [{"id": 1, "parent_id": None, "unit_type": unit_type, "number": "",
            "label": "", "citation": "", "heading": None, "intro_text": None,
            "text": text, "outro_text": None}]


def compare_snapshots(old: Snapshot, new: Snapshot, *, judge: bool = True,
                      cache_root=CACHE_ROOT) -> RegressionReport:
    """What changed between two snapshots of the corpus.

    `judge=False` skips the PDFium pass (`judge_changed_units`) - useful in
    tests, where there may be no PDF on disk to ask.
    """
    report = RegressionReport(old_label=old.label, new_label=new.label)
    old_keys = set(old.texts)
    new_keys = set(new.texts)
    report.only_in_old = sorted(old_keys - new_keys)
    report.only_in_new = sorted(new_keys - old_keys)
    for key in sorted(old_keys & new_keys):
        old_text = old.texts[key]
        new_text = new.texts[key]
        if old_text.sha256 != new_text.sha256:
            report.republished.append(key)
        report.unit_changes.extend(_unit_diff(key, old_text, new_text))
        report.line_changes.extend(_line_diff(key, old_text, new_text))
    if judge:
        judge_changed_units(report, cache_root=cache_root)
    return report
