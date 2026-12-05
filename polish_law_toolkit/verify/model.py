"""What a check is, and how the two sides of the comparison are read back.

`Check` and `Report` are the shape every module in this package returns, and
`stored_text` is the one that renders the database back out as running text -
the half of the comparison that is not the PDF.  Nothing here knows which
checks exist, so every other module can import it and none of them collide.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from ..diffing import Difference
from ..pdf.layout import PdfDocument
from ..text import superscript_indices
from ..tree import group_children, marker_of



#: Share of the PDF's characters that must survive into the database.
MIN_COVERAGE = 0.98

WORD_RE = re.compile(r"[0-9A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźż]+")


@dataclass(slots=True)
class Check:
    name: str            # machine id, stored and used by the UI
    label: str           # Polish caption
    passed: bool
    detail: str          # one line a human can act on
    value: float | None = None   # optional number for the badge
    #: The full list `detail` only samples from, for a "szczegóły" expansion.
    #: Empty for checks that fail on a single fact rather than a collection.
    items: list[str] = field(default_factory=list)
    #: Whether the check could run at all.  A derived version has no PDF, so
    #: the checks that compare against one - `NEEDS_A_PDF` - cannot say
    #: anything about it, and "could not be asked" must read as neither a pass
    #: nor a failure, for the same reason a missing check never reads as a pass.
    applicable: bool = True
    #: Whether this check settles anything.  A *soft* check is drawn beside the
    #: others and read by a person, but it is excluded from `passed`, from
    #: `failures` and from `db.outstanding_checks` - so it moves no badge, no
    #: queue and no stage verdict.  One thing carries it today: what a model
    #: said about an import (`evidence.audit_check`), which is bought from
    #: somebody else's machine and may be wrong in ways nothing here can see.
    #:
    #: Deliberately outside `fingerprint`.  A person's verdict is keyed to the
    #: finding, and whether we treat a finding as decisive is a fact about us,
    #: not about what was looked at - so marking a check soft must not
    #: unapprove every act in the database, and unmarking one must not either.
    soft: bool = False

    @property
    def fingerprint(self) -> str:
        """What a person's verdict on this check is keyed to.

        The finding, not the row: the check's name and what it found.  So a
        verdict survives a re-import that finds the same thing, and comes back
        unreviewed the moment the finding changes - exactly the contract
        `diff_approvals` already keeps for a difference (`Difference.
        fingerprint`), and for the same reason: a judgement is about what was
        looked at, and this is what was looked at.

        `detail` is deliberately excluded.  It is prose, it embeds a sample of
        `items`, and it gets reworded; a caption edit must not silently
        unapprove every act in the database.
        """
        payload = "\x1f".join([
            self.name,
            "" if self.value is None else format(float(self.value), ".6g"),
            "1" if self.passed else "0",
            "\x1e".join(sorted(self.items)),
        ])
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


@dataclass(slots=True)
class Report:
    checks: list[Check] = field(default_factory=list)
    differences: list[Difference] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        """Whether every check that could be asked, and decides anything, held.

        A soft check is excluded by the same reasoning that excludes an
        inapplicable one: neither is evidence about this version that the
        application is entitled to act on.  Nothing produced by `verify_text`
        or `verify_derived` is soft today, so this is a guard rather than a
        behaviour - and a guard worth having, because the alternative is a
        model's opinion silently deciding whether an import counts as clean.
        """
        return all(check.passed for check in self.checks
                   if check.applicable and not check.soft)

    @property
    def failures(self) -> list[Check]:
        return [check for check in self.checks
                if check.applicable and not check.soft and not check.passed]

    @property
    def inapplicable(self) -> list[Check]:
        return [check for check in self.checks if not check.applicable]

    def get(self, name: str) -> Check | None:
        return next((c for c in self.checks if c.name == name), None)

    @property
    def warnings(self) -> list[str]:
        return [f"{c.label}: {c.detail}" for c in self.failures]


def _source(doc: PdfDocument, stats: Mapping[str, Any]) -> tuple[str, list[str], list[int]]:
    """The PDF's own text: as one string, and as word tokens with their pages.

    The title block is excluded - it is deliberately kept as act metadata rather
    than as units, so counting it would report a loss that is not one.  Footnote
    and margin lines are included: they are content of the file, and the stored
    side now carries them too (see `verify_text`), so coverage is no longer
    silently inflated by a mismatched denominator.
    """
    skip = set(stats.get("title_lines") or [])
    text_parts: list[str] = []
    words: list[str] = []
    pages: list[int] = []
    for line in doc.lines:
        if line.kind not in ("body", "annex", "footnote", "margin") or line.text in skip:
            continue
        folded = superscript_indices(line.text)
        text_parts.append(folded)
        for word in WORD_RE.findall(folded):
            words.append(word.lower())
            pages.append(line.page)
    return " ".join(text_parts), words, pages


def stored_text(rows: Sequence[Mapping[str, Any]]) -> str:
    """Render the stored act back into running text, in reading order.

    Depth-first, with ``outro_text`` after the children: the *część wspólna*
    closes an enumeration, so emitting it inline would put it before the items it
    applies to.
    """
    by_parent = group_children(rows)
    out: list[str] = []

    def walk(row: Mapping[str, Any]) -> None:
        out.append(marker_of(row))
        for field_name in ("heading", "intro_text", "text"):
            if row[field_name]:
                out.append(row[field_name])
        for child in by_parent.get(row["id"], []):
            walk(child)
        if row["outro_text"]:
            out.append(row["outro_text"])

    for root in by_parent.get(None, []):
        walk(root)
    return " ".join(part for part in out if part)
