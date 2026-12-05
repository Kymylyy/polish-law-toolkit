"""Parsing of the many shapes a Polish act identifier can take.

Users cite acts in a handful of conventional ways; all of them collapse onto the
ELI triple ``(publisher, year, position)``:

    Dz.U. 1992 nr 21 poz. 86      classic citation with a volume ("nr")
    Dz. U. z 2004 r. Nr 54 poz. 535
    Dz.U. 2020 poz. 1325          post-2012 citation (no volume)
    DU/1992/86                    ELI id used by the API
    WDU19920210086                ISAP publication address
    M.P. 2019 poz. 1              Monitor Polski
"""

from __future__ import annotations

import re
from dataclasses import dataclass

PUBLISHERS = {
    "DU": "DU",
    "DZ.U.": "DU",
    "DZ. U.": "DU",
    "DZU": "DU",
    "DZIENNIK USTAW": "DU",
    "MP": "MP",
    "M.P.": "MP",
    "M. P.": "MP",
    "MONITOR POLSKI": "MP",
}

_ELI_RE = re.compile(r"^\s*(?P<pub>[A-Z]{2})\s*/\s*(?P<year>\d{4})\s*/\s*(?P<pos>\d+)\s*$", re.I)
_ADDRESS_RE = re.compile(r"^\s*W(?P<pub>DU|MP)(?P<year>\d{4})(?P<vol>\d{3})(?P<pos>\d{4})\s*$", re.I)
_CITATION_RE = re.compile(
    r"""^\s*
    (?P<pub>Dz\.?\s*U\.?|M\.?\s*P\.?|DU|MP)      # journal
    \s*(?:z\s*)?
    (?P<year>\d{4})\s*(?:r\.?)?                   # year
    \s*(?:(?:nr|Nr|NR)\s*(?P<vol>\d+))?           # optional volume
    \s*,?\s*poz\.?\s*(?P<pos>\d+)                 # position
    \s*\.?\s*$""",
    # Case-blind like `_COMPACT_RE` beside it: `dz.u. 1992 nr 21 poz. 86` is
    # the same citation typed quickly, and was refused while its compact
    # spelling in the same lower case was read.
    re.X | re.I,
)
#: "1992/21/86" or "1992 21 86" / "1992 86".  The middle number, when there
#: are three, is the volume ("Nr") of an old citation - no part of the ELI, so
#: it is matched and dropped, exactly as the citation forms drop it.  The
#: comment here promised the three-number form long before the pattern took
#: it: a bare `\D+` between year and position could never skip a number.
_LOOSE_RE = re.compile(
    r"^\s*(?P<year>(?:19|20)\d{2})\D+(?:(?P<vol>\d+)\D+)?(?P<pos>\d+)\s*$")

#: The compact form courts and commentaries use: "Dz.U.2026.592 t.j.".  No
#: "poz.", no spaces, and often a trailing "t.j." saying it is a consolidated
#: text.  `parse_act_id` used to refuse it, which stops being cosmetic once
#: citations have to be recognised inside an act's own prose.
_COMPACT_RE = re.compile(
    r"""^\s*
    (?P<pub>Dz\.?\s*U\.?|M\.?\s*P\.?)
    \s*\.?\s*(?P<year>(?:19|20)\d{2})
    \s*\.\s*(?:(?P<vol>\d+)\s*\.\s*)?(?P<pos>\d+)
    (?:\s*\.?\s*(?:t\.?\s*j\.?|ze\s+zm\.?|z\s+p[oó]źn\.?\s*zm\.?))?
    \s*\.?\s*$""",
    re.X | re.I,
)

#: The same citation, found *inside* running text rather than validated whole.
#: An act names another act in the middle of a sentence -
#: "W ustawie z dnia 7 grudnia 2000 r. o ... (Dz. U. z 2025 r. poz. 265)
#: wprowadza się" - and the anchored patterns above cannot reach into that.
_IN_TEXT_RE = re.compile(
    r"""(?P<pub>Dz\.?\s*U\.?|M\.?\s*P\.?)
    \s*(?:z\s*)?(?P<year>(?:19|20)\d{2})\s*(?:r\.?)?
    \s*(?:(?:nr|Nr|NR)\s*(?P<vol>\d+))?
    \s*,?\s*poz\.?\s*(?P<pos>\d+)""",
    re.X,
)

#: And the compact form, in text.
_IN_TEXT_COMPACT_RE = re.compile(
    r"""(?P<pub>Dz\.?\s*U\.?|M\.?\s*P\.?)\s*\.?\s*
    (?P<year>(?:19|20)\d{2})\s*\.\s*(?:(?P<vol>\d+)\s*\.\s*)?(?P<pos>\d+)""",
    re.X | re.I,
)


@dataclass(frozen=True, slots=True)
class ActId:
    publisher: str
    year: int
    position: int

    @property
    def eli(self) -> str:
        return f"{self.publisher}/{self.year}/{self.position}"

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.eli


class ActIdError(ValueError):
    """Raised when a user-supplied act reference cannot be understood."""


def _publisher(raw: str) -> str:
    key = re.sub(r"\s+", " ", raw.strip().upper())
    if key in PUBLISHERS:
        return PUBLISHERS[key]
    compact = key.replace(" ", "")
    for alias, code in PUBLISHERS.items():
        if alias.replace(" ", "") == compact:
            return code
    raise ActIdError(f"Unknown publisher: {raw!r}")


def parse_act_id(raw: str) -> ActId:
    """Turn any supported citation form into an :class:`ActId`."""
    if not raw or not raw.strip():
        raise ActIdError("Empty act identifier")
    text = raw.strip()

    m = _ADDRESS_RE.match(text)
    if m:
        return ActId(m.group("pub").upper(), int(m.group("year")), int(m.group("pos")))

    m = _ELI_RE.match(text)
    if m:
        return ActId(_publisher(m.group("pub")), int(m.group("year")), int(m.group("pos")))

    m = _CITATION_RE.match(text)
    if m:
        return ActId(_publisher(m.group("pub")), int(m.group("year")), int(m.group("pos")))

    m = _COMPACT_RE.match(text)
    if m:
        return ActId(_publisher(m.group("pub")), int(m.group("year")), int(m.group("pos")))

    m = _LOOSE_RE.match(text)
    if m:
        # Bare "year/position" defaults to the Journal of Laws.
        return ActId("DU", int(m.group("year")), int(m.group("pos")))

    raise ActIdError(
        f"Cannot parse act identifier {raw!r}. "
        "Try e.g. 'Dz.U. 1992 nr 21 poz. 86', 'DU/1992/86' or 'WDU19920210086'."
    )


#: A later journal year inside a running citation series.  One `Dz. U.` prefix
#: can govern several groups - `(Dz.U. Nr 80, poz. 350 i Nr 100, poz. 442,
#: z 1992 r. Nr 21, poz. 86 oraz z 1993 r. Nr 11, poz. 50)` - and the act being named is as often named by one of the later groups as by the first.
_SERIES_YEAR_RE = re.compile(r"\bz\s*(?P<year>(?:19|20)\d{2})\s*r\.?", re.I)

#: A `Nr N, poz. M` group with no journal or year of its own, carrying whichever
#: were last stated.
_SERIES_ITEM_RE = re.compile(
    r"(?:(?:nr|Nr|NR)\s*(?P<vol>\d+)\s*,?\s*)?poz\.?\s*(?P<pos>\d+)"
)

#: The year in the lead-in an old-style citation hangs off: `ustawa z dnia
#: 9 września 2000 r. o podatku od czynności cywilnoprawnych (Dz.U. Nr 86,
#: poz. 959 ...)`.  The first group of that series restates no year of its own,
#: because the convention is that it carries the one just given.
_LEAD_IN_YEAR_RE = re.compile(r"z\s+dnia\s+\d{1,2}\s+\S+\s+(?P<year>(?:19|20)\d{2})\s*r\.", re.I)

#: How far back of a journal name to look for that lead-in.  A citation sits in
#: the brackets right after the title it belongs to; reading further back would
#: start borrowing years off whatever sentence came before.
_LEAD_IN_REACH = 160


def find_citations(text: str) -> list[ActId]:
    """Every journal citation appearing in a passage, in the order they appear.

    Distinct from :func:`parse_act_id`, which validates a whole string.  An act names another in the middle of its own sentence, and that citation has to be pulled out rather than matched against.

    The addresses that show up there are not always the act's own: a citation names an act by its **newest consolidated text**, so a statute from 2000 arrives as `Dz. U. z 2025 r. poz. 265`.  Recognising the citation
    is therefore only half the job - a module that knows the other addresses of an act finishes it.
    """
    text = text or ""
    found: list[ActId] = []
    seen: set[str] = set()

    def keep(act: ActId) -> None:
        if act.eli not in seen:
            seen.add(act.eli)
            found.append(act)

    spans: list[tuple[int, int]] = []
    for pattern in (_IN_TEXT_RE, _IN_TEXT_COMPACT_RE):
        for m in pattern.finditer(text):
            # The compact pattern would re-match the tail of a full citation.
            if any(start <= m.start() < end for start, end in spans):
                continue
            try:
                act = ActId(_publisher(m.group("pub")), int(m.group("year")),
                            int(m.group("pos")))
            except (ActIdError, ValueError):
                continue
            spans.append((m.start(), m.end()))
            keep(act)

    # Then the series: a journal named once, then group after group.  Reading
    # only the first group of `(Dz.U. Nr 80, poz. 350 ... z 1992 r. Nr 21,
    # poz. 86)` misses the very act the sentence is about.
    for journal in re.finditer(r"Dz\.?\s*U\.?|M\.?\s*P\.?", text):
        try:
            publisher = _publisher(journal.group(0))
        except ActIdError:
            continue
        tail = text[journal.end():journal.end() + 400]
        # The series ends at the closing bracket, or where the sentence resumes.
        close = tail.find(")")
        if close != -1:
            tail = tail[:close]
        # A series whose leading groups restate no year - `(Dz.U. Nr 86, poz.
        # 959 i Nr 103, poz. 1099)` - carries the year of the act the citation
        # hangs off, which the lead-in has just stated.  Without it those groups
        # were dropped outright, and the address dropped first was the act's own
        # original one: exactly the address an old act names ours by.
        lead_in = _LEAD_IN_YEAR_RE.search(
            text[max(0, journal.start() - _LEAD_IN_REACH):journal.start()])
        year: int | None = int(lead_in.group("year")) if lead_in else None
        boundaries = sorted(
            [(m.start(), m) for m in _SERIES_YEAR_RE.finditer(tail)]
            + [(m.start(), m) for m in _SERIES_ITEM_RE.finditer(tail)]
        )
        for _, m in boundaries:
            if m.re is _SERIES_YEAR_RE:
                year = int(m.group("year"))
                continue
            if year is None:
                continue
            try:
                keep(ActId(publisher, year, int(m.group("pos"))))
            except (ActIdError, ValueError):
                continue
    return found


def display_citation(publisher: str, year: int, position: int, volume: int | None = None) -> str:
    """Render the canonical Polish citation for an act."""
    label = "Dz.U." if publisher == "DU" else "M.P."
    if volume:
        return f"{label} {year} nr {volume} poz. {position}"
    return f"{label} {year} poz. {position}"


def eli_citation(eli: str | None) -> str:
    """`DU/1993/1` as a reader would write it: "Dz.U. 1993 poz. 1".

    For the pages that hold nothing but the ELI id - a publication, the act a version was built from - where printing the id
    itself made a lawyer read an API key.  The volume ("nr") of a pre-2012
    act is not in the id, so it is left out rather than guessed; the result
    still names the one act unambiguously.  Anything that is not an ELI id
    is returned as it came, so a caller never has to check first.
    """
    if not eli:
        return ""
    match = _ELI_RE.match(eli)
    if match is None or match["pub"].upper() not in ("DU", "MP"):
        return eli
    return display_citation(match["pub"].upper(), int(match["year"]), int(match["pos"]))
