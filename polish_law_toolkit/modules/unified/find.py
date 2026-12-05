"""Finding an act that has a tekst ujednolicony by what it is called.

Until now an act could be added only by its Dz.U. address, which a reader who
wants "the constitution" or "the CIT act" does not have to hand.  The ELI
search answers a title query, but not in a way that can be shown as it is:

* it matches the words anywhere in the title, so "od osób prawnych" returns
  hundreds of acts, nearly all of them acts *about* another act ("o zmianie
  ustawy o podatku dochodowym od osób prawnych…") - the act that is meant sits
  among them with no mark of its own;
* it lists the newest first, so that act is on the last page, and the first
  page is a wall of 2022-2026 acts of that kind;
* many of the hits have no tekst ujednolicony at all (international
  agreements, regulations), and this module can only hold acts that do.

So the hits are filtered to those that advertise a `U` rendition and ranked
by how likely each is to be the act the phrase names: a base act (the source
marks it as having a consolidated text) before one that only modifies another, a title that
*begins* its subject with the phrase before one that merely contains it, and a
repealed act last.  The ranking is a heuristic and says nothing the status
does not already say; it only decides the order in which a person looks.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from polish_law_toolkit.eli_client import EliClient

#: How many pages of the search to read.  The source caps a page at 500 and
#: lists the newest first, so a phrase as common as "od osób prawnych" needs
#: the second page to reach 1992; more than this is a phrase too short to name
#: an act, and the person is told to narrow it.
MAX_PAGES = 4
PAGE = 500

#: Abbreviations people type for the codes, expanded to the words of their
#: titles.  Only the ones whose official title does not contain the
#: abbreviation; "konstytucja" and "kodeks cywilny" need no entry because the
#: title already begins its subject with them.
ABBREVIATIONS = {
    "kc": "kodeks cywilny",
    "kk": "kodeks karny",
    "kkw": "kodeks karny wykonawczy",
    "kpc": "kodeks postępowania cywilnego",
    "kpk": "kodeks postępowania karnego",
    "kpa": "kodeks postępowania administracyjnego",
    "kp": "kodeks pracy",
    "kro": "kodeks rodzinny i opiekuńczy",
    "ksh": "kodeks spółek handlowych",
    "kks": "kodeks karny skarbowy",
    "kw": "kodeks wykroczeń",
}

#: Titles that say the act is about another act rather than being it.
_ABOUT_ANOTHER = re.compile(r"\bo zmianie\b|\bzmieni\w*|\buchylaj\w+|\bwprowadzaj\w+", re.I)

#: The kinds of document that are acts in their own right.  The source also
#: files notices of other kinds under the same search, and they carry a `U` of
#: their own that is not the text of any act a person is looking for.
ACT_KINDS = ("Ustawa", "Rozporządzenie", "Dekret", "Uchwała", "Zarządzenie")
_SUBJECT_START = re.compile(r"\d{4} r\.?\s*(?:[-–—]\s*)?(?:o\s+)?", re.I)



@dataclass(slots=True)
class Candidate:
    """One act the search found that has a tekst ujednolicony."""

    publisher: str
    year: int
    position: int
    address: str
    title: str
    kind: str
    status: str
    modifies: bool
    score: float
    has_unified: bool = True

    @property
    def eli(self) -> str:
        return f"{self.publisher}/{self.year}/{self.position}"


def fold(text: str) -> str:
    """Lower case without diacritics, so "osob prawnych" finds "osób prawnych"."""
    text = text.lower().replace("ł", "l")
    text = unicodedata.normalize("NFKD", text)
    return re.sub(r"\s+", " ", "".join(c for c in text if not unicodedata.combining(c))).strip()


def expand(query: str) -> str:
    """The query with a typed abbreviation (`kpc`) spelled as the title says it."""
    return ABBREVIATIONS.get(query.strip().lower().rstrip("."), query.strip())


def _score(item: dict, folded_query: str) -> tuple[float, bool]:
    title = str(item.get("title") or "")
    folded = fold(title)
    status = str(item.get("status") or "")
    modifies = bool(_ABOUT_ANOTHER.search(title))
    score = 0.0
    if "posiada" in status:               # "akt posiada tekst …": the base act itself
        score += 30
    elif status == "obowiązujący":
        score += 10
    elif status in ("uchylony", "uznany za uchylony", "wygaśnięcie aktu"):
        score -= 20
    if modifies:
        score -= 50
    if item.get("type") == "Ustawa":
        score += 5
    if folded_query in folded:
        score += 20
        at = folded.find(folded_query)
        subject = _SUBJECT_START.search(folded)
        if at == 0 or (subject and subject.end() == at):
            score += 25
    # Among equals the shorter title is the one that says only the phrase.
    score -= len(title) / 100
    return score, modifies


def search_unified(client: EliClient, query: str, *, limit: int = 25,
                   only_unified: bool = True) -> list[Candidate]:
    """Acts with a tekst ujednolicony whose title matches `query`, best first.

    With `only_unified` false the acts that have none are returned too, marked
    `has_unified=False`: an act is a set of texts, and one without a tekst
    ujednolicony may still have another text to hold.

    Raises `EliError` when the source cannot be asked; the caller words it.
    """
    wanted = expand(query)
    if len(fold(wanted)) < 3:
        return []
    folded_query = fold(wanted)
    found: dict[str, Candidate] = {}
    for page in range(MAX_PAGES):
        payload = client.search(title=wanted, limit=PAGE, offset=page * PAGE)
        items = payload.get("items") or []
        for item in items:
            has_unified = "U" in {str(t.get("type")).upper() for t in item.get("texts") or []}
            if only_unified and not has_unified:
                continue
            if item.get("type") not in ACT_KINDS:
                continue
            try:
                publisher, year, position = (
                    str(item["publisher"]), int(item["year"]), int(item["pos"]))
            except (KeyError, TypeError, ValueError):
                continue
            score, modifies = _score(item, folded_query)
            candidate = Candidate(
                publisher, year, position, str(item.get("displayAddress") or ""),
                str(item.get("title") or ""), str(item.get("type") or ""),
                str(item.get("status") or ""), modifies, score, has_unified)
            found.setdefault(candidate.eli, candidate)
        total = int(payload.get("totalCount") or 0)
        if not items or (page + 1) * PAGE >= total:
            break
    ranked = sorted(found.values(), key=lambda c: (-c.score, -c.year, -c.position))
    return ranked[:limit]
