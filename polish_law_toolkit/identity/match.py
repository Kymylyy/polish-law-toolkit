"""Which provision is which, across every version of an act.

A path says *where* a provision sits; it is not what the provision **is**.
Polish drafting avoids renumbering articles - that is exactly why `art. 24a`,
`art. 505¹` and `art. 130¹ᵃ` exist - but below the article it renumbers freely::

    dotychczasowy ust. 2 otrzymuje oznaczenie ust. 3
    dotychczasowe pkt 1-3 otrzymują oznaczenie pkt 2-4
    dotychczasową treść oznacza się jako ust. 1

Track a provision by its path and its history breaks precisely there: the next
change to `ust. 3` looks like a change to a brand-new provision, and the one
that was `ust. 2` seems to vanish.  So every unit carries a **node id**, stable
across versions, and history, diffing and the attention marks key on that.

Identity arrives two ways, and only one of them is easy.  Where a version is
built from the one before it, identity is *carried*: whatever built it says
outright which provision it renumbers.  Between two published texts there is no
such link - they are two
independently parsed PDFs - so identity has to be **reconciled**, which is what
this module does.

The reconciliation leans on the one guarantee that does hold: **articles keep
their numbers**.  Renumbering happens among the children of a provision whose
own identity is already settled, so matching proceeds top-down and at each level
compares only siblings under an already-matched parent.  That turns one
intractable 2500 x 2500 problem into a few thousand tiny ones, and it is what
lets a shuffle inside a single article be read correctly.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from ..words import content, similarity

#: Below this a pairing is not proposed at all.  Set exactly at the score a
#: same-path pairing gets with no wording in common, so that a provision keeps
#: its identity when its number stays put however far the words are rewritten -
#: art. 7 is still art. 7 to a reader, and the pairing is flagged rather than
#: denied.  A pairing across *different* paths has only its wording to argue
#: with, and so needs a third of it to agree before it is entertained at all.
MATCH_FLOOR = 0.25

#: Above this a pairing is taken as settled; below it a person is asked.
CONFIDENT = 0.60

#: How much of a pairing's score comes from the two sitting at the same path.
#: Small on purpose.  Wording is the evidence; position is corroboration.  When
#: `ust. 1` and `ust. 2` both shift up by one, the paths positively disagree
#: with the truth, so a pairing that matches the *words* exactly (0.75) has to
#: outrank a same-path pairing unless that one's wording is close too - which
#: puts the crossing point at two thirds' similarity rather than one third.
PATH_WEIGHT = 0.25

#: How alike the moved text must be to call a demotion a demotion.
DEMOTION_FLOOR = 0.9


@dataclass(frozen=True, slots=True)
class Link:
    """One provision, followed from an earlier version into a later one."""

    earlier_id: int | None
    later_id: int | None
    how: str            # kept | renumbered | added | removed | demoted
    score: float = 0.0
    confident: bool = True
    note: str = ""

    @property
    def needs_review(self) -> bool:
        """A wrong identity link silently corrupts a whole history."""
        return not self.confident


#: The prefix a sure pairing's note starts with; `Database._LINK_FILTERS` finds them by it.
SURE_PREFIX = "pewne: "

_REPEALED_TEXT = re.compile(r"^\(?\s*(?:uchylon|skreślon)\w*\s*\)?\.?$", re.I)


def sure_class(earlier: Mapping[str, Any], later: Mapping[str, Any], score: float) -> str:
    """Why a pairing the score alone is not sure of is sure after all (K22.3).

    The score is wording similarity, and a provision that was changed has by
    definition changed wording - so a low score says "changed", not "another
    provision".  Two shapes are certain without a person: the same address with
    one side repealed (the number is kept and says so), and the same address where
    one wording simply continues the other (a lead-in that gained its list, or lost
    it).  A score just under the line is *not* one of them - a doubtful pairing is
    exactly what the queue is for.  Anything else still waits.
    """
    if earlier["path"] != later["path"] or earlier["unit_type"] != later["unit_type"]:
        return ""
    left, right = (content(earlier) or "").strip(), (content(later) or "").strip()
    if _REPEALED_TEXT.match(left) or _REPEALED_TEXT.match(right):
        return "uchylenie: ten sam adres, jedna strona to przepis uchylony"
    short, long = sorted((left, right), key=len)
    if len(short) >= 8 and long.startswith(short):
        return "rozszerzenie: jedno brzmienie jest dalszym ciągiem drugiego"
    return ""


def _by_parent(rows: Sequence[Mapping[str, Any]]) -> dict[Any, list[Mapping[str, Any]]]:
    grouped: dict[Any, list[Mapping[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(row["parent_id"], []).append(row)
    return grouped


def _own_segment(path: Any) -> str:
    return str(path or "").rsplit("/", 1)[-1]


def _score(earlier: Mapping[str, Any], later: Mapping[str, Any]) -> float:
    """How strongly these two look like the same provision.

    Wording carries the weight; sitting at the same path is corroboration, not
    proof.  Two units of different kinds - an ustęp and a punkt - are never the
    same provision however alike they read.
    """
    if earlier["unit_type"] != later["unit_type"]:
        return 0.0
    # The unit's own segment, not the whole path: siblings are only ever
    # compared under an already-matched parent, so the parent's segment is
    # known to differ when it was renumbered (ust. 2 -> ust. 3) and would
    # deny every child the evidence that it kept its own place.
    same_place = 1.0 if _own_segment(earlier["path"]) == _own_segment(later["path"]) else 0.0
    left, right = content(earlier), content(later)
    if not left or not right:
        # Nothing to compare.  A unit with children holds no text of its own,
        # and an article that has just handed its wording down to a new `ust. 1`
        # holds none either - in neither case is the silence evidence that the
        # provision changed.  Identity then rests on position alone, and the
        # children settle it on the way down.
        return same_place
    return (1.0 - PATH_WEIGHT) * similarity(left, right) + PATH_WEIGHT * same_place


def _match_siblings(
    earlier: Sequence[Mapping[str, Any]],
    later: Sequence[Mapping[str, Any]],
) -> list[tuple[Mapping[str, Any] | None, Mapping[str, Any] | None, float]]:
    """Pair up two sets of siblings, in order.

    Sibling provisions are a **sequence**.  A revision inserts, repeals,
    rewrites and renumbers, but it never makes `ust. 3` come before `ust. 1` -
    so a pairing that has two provisions crossing over is not a possible reading
    of what happened, however well the words happen to score.

    That is what settles the hard shuffle.  Insert a new `pkt 1` and push the
    old 1, 2 and 3 down to 2, 3 and 4, and every old point now sits at the path
    its *successor* used to hold; where the points read alike, each one scores
    higher against the wrong neighbour - which agrees on the path - than against
    itself.  Picking best-first would take those wrong pairings, and no scoring
    tweak rescues it, because the crossing alignment genuinely scores higher.
    Requiring order rules it out instead: the alignment that keeps the sequence
    intact is the only one on offer, and it is the right one.

    So this is a sequence alignment, not a bipartite matching - the same shape
    of problem as a text diff, with an unmatched provision on the left a repeal
    and one on the right an insertion.
    """
    n, m = len(earlier), len(later)
    scores = [[_score(e, l) for l in later] for e in earlier]

    # best[i][j] - the best total over the first i earlier and first j later.
    best = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            paired = (
                best[i - 1][j - 1] + scores[i - 1][j - 1]
                if scores[i - 1][j - 1] >= MATCH_FLOOR
                else float("-inf")
            )
            best[i][j] = max(paired, best[i - 1][j], best[i][j - 1])

    pairs: list[tuple[Mapping[str, Any] | None, Mapping[str, Any] | None, float]] = []
    i, j = n, m
    while i > 0 and j > 0:
        score = scores[i - 1][j - 1]
        if score >= MATCH_FLOOR and best[i][j] == best[i - 1][j - 1] + score:
            pairs.append((earlier[i - 1], later[j - 1], score))
            i, j = i - 1, j - 1
        elif best[i][j] == best[i - 1][j]:
            pairs.append((earlier[i - 1], None, 0.0))
            i -= 1
        else:
            pairs.append((None, later[j - 1], 0.0))
            j -= 1
    pairs += [(earlier[k], None, 0.0) for k in range(i - 1, -1, -1)]
    pairs += [(None, later[k], 0.0) for k in range(j - 1, -1, -1)]
    pairs.reverse()
    return pairs


def _demoted_child(
    earlier: Mapping[str, Any],
    later: Mapping[str, Any],
    later_children: Sequence[Mapping[str, Any]],
    claimed: set[Any],
) -> Mapping[str, Any] | None:
    """The `dotychczasową treść oznacza się jako ust. 1` case.

    An article that carried its own text gains its first ustęp, and that text
    becomes the ustęp's.  The article keeps its identity - it is still art. 15 -
    but the wording has moved down a level, into a unit that did not exist
    before.  Calling the new ustęp the old article would be wrong; losing the
    connection would be worse.  So the new unit gets a node of its own, recorded
    as descended from the old one, and a reader following the history is told
    where the words came from.
    """
    if not content(earlier) or content(later):
        return None
    fresh = [child for child in later_children if child["id"] not in claimed]
    if not fresh:
        return None
    # Not necessarily the only new child: `dotychczasową treść oznacza się jako
    # ust. 1` commonly arrives together with a fresh `ust. 2`.  The one that
    # carries the old wording is the one that was demoted.
    best = max(fresh, key=lambda child: similarity(content(earlier), content(child)))
    return best if similarity(content(earlier), content(best)) >= DEMOTION_FLOOR else None


def _one_sided(
    row: Mapping[str, Any],
    children: Mapping[Any, list[Mapping[str, Any]]],
    how: str,
) -> list[Link]:
    """A whole subtree that exists on only one side."""
    removed = how == "removed"
    links = [Link(
        earlier_id=row["id"] if removed else None,
        later_id=None if removed else row["id"],
        how=how,
    )]
    for child in children.get(row["id"], []):
        links += _one_sided(child, children, how)
    return links


def reconcile(
    earlier: Sequence[Mapping[str, Any]],
    later: Sequence[Mapping[str, Any]],
) -> list[Link]:
    """Follow every provision from one version of an act into the next.

    Both arguments are whole unit trees as stored, in document order.  The
    result holds one :class:`Link` per provision on either side, so nothing is
    dropped silently: a provision that went is a `removed` link, not an absence.
    """
    earlier_children = _by_parent(earlier)
    later_children = _by_parent(later)
    links: list[Link] = []
    #: Later units that already have a link.  A demoted child is claimed by its
    #: former parent before the walk reaches it, so it is not also reported as
    #: an addition - every provision gets exactly one link.
    claimed: set[Any] = set()

    def walk(earlier_parent: Any, later_parent: Any) -> None:
        pairs = _match_siblings(
            earlier_children.get(earlier_parent, []),
            [row for row in later_children.get(later_parent, [])
             if row["id"] not in claimed],
        )
        for old, new, score in pairs:
            if old is None:
                links.extend(_one_sided(new, later_children, "added"))
                continue
            if new is None:
                links.extend(_one_sided(old, earlier_children, "removed"))
                continue

            claimed.add(new["id"])
            renumbered = old["path"] != new["path"]
            sure = "" if score >= CONFIDENT else sure_class(old, new, score)
            links.append(Link(
                earlier_id=old["id"], later_id=new["id"],
                how="renumbered" if renumbered else "kept",
                score=score, confident=score >= CONFIDENT or bool(sure),
                note=(f'{old["citation"]} → {new["citation"]}' if renumbered
                      else (SURE_PREFIX + sure if sure else "")),
            ))
            moved = _demoted_child(
                old, new, later_children.get(new["id"], []), claimed
            )
            if moved is not None:
                claimed.add(moved["id"])
                links.append(Link(
                    earlier_id=old["id"], later_id=moved["id"], how="demoted",
                    score=1.0,
                    note=f'treść {old["citation"]} oznaczona jako {moved["citation"]}',
                ))
                # The walk skips a claimed unit, so its own children would
                # otherwise get no link and no node.
                for child in later_children.get(moved["id"], []):
                    links.extend(_one_sided(child, later_children, "added"))
            walk(old["id"], new["id"])

    walk(None, None)
    return links
