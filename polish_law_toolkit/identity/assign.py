"""Giving every provision of a newly stored version its identity.

The first version of an act has nothing to be reconciled against, so every
provision is simply minted a node.  Every version after it inherits: a provision
that was already there keeps the node it had, whatever its number has become,
and only what is genuinely new gets a fresh one.

This is the step that makes a provision's history possible at all.  Get it wrong
and the history does not merely look odd - it quietly attributes one provision's
words to another, which is why anything the matcher is unsure of is recorded for
a person to confirm rather than taken on trust.

Recording is literal: every pairing `reconcile()` proposes is stored as a
`version_links` row, exactly as `import_diffs` stores every difference found
against a PDF.  A person's verdict on one - keyed to its fingerprint, so it
outlives a re-import - can override what the matcher proposed before node ids
are ever computed, the same way a person's decision overrides a proposed
reading elsewhere.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field, replace
from typing import Any, Mapping, Sequence

from ..rows import citation as _citation
from ..words import content
from .match import Link, reconcile


@dataclass(slots=True)
class Assignment:
    """What happened when a version was given its identities."""

    node_of: dict[int, int] = field(default_factory=dict)   # unit row id -> node id
    links: list[Link] = field(default_factory=list)
    minted: int = 0
    inherited: int = 0

    @property
    def renumbered(self) -> list[Link]:
        return [link for link in self.links if link.how == "renumbered"]

    @property
    def added(self) -> list[Link]:
        return [link for link in self.links if link.how == "added"]

    @property
    def removed(self) -> list[Link]:
        return [link for link in self.links if link.how == "removed"]

    @property
    def demoted(self) -> list[Link]:
        return [link for link in self.links if link.how == "demoted"]

    @property
    def doubtful(self) -> list[Link]:
        """Pairings a person should confirm before the history is trusted."""
        return [link for link in self.links if link.needs_review]

    def summary(self) -> str:
        parts = [f"{self.inherited} zachowanych", f"{self.minted} nowych"]
        for name, links in (("przenumerowanych", self.renumbered),
                            ("uchylonych", self.removed),
                            ("do potwierdzenia", self.doubtful)):
            if links:
                parts.append(f"{len(links)} {name}")
        return ", ".join(parts)


def _fingerprint(how: str, earlier: Mapping[str, Any] | None,
                 later: Mapping[str, Any] | None) -> str:
    """Identity of a pairing, so a verdict on it can outlive a re-import.

    Keyed on both provisions' paths and wording - not on row ids, which change
    whenever the act is imported again - mirroring `Difference.fingerprint` in
    `diffing.py`.
    """
    earlier_path = str(earlier["path"]) if earlier is not None and earlier["path"] else ""
    later_path = str(later["path"]) if later is not None and later["path"] else ""
    earlier_text = content(earlier) if earlier is not None else ""
    later_text = content(later) if later is not None else ""
    payload = f"{how}\x1f{earlier_path}\x1f{later_path}\x1f{earlier_text}\x1f{later_text}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


@dataclass(slots=True)
class _Prepared:
    """One pairing, what a person decided about it, and what to do about it."""

    link: Link
    fingerprint: str
    earlier: Mapping[str, Any] | None
    later: Mapping[str, Any] | None
    action: str                         # inherit | mint | none
    inherit_node: int | None = None


def _prepare(
    raw_links: Sequence[Link],
    earlier_by_id: Mapping[int, Mapping[str, Any]],
    later_by_id: Mapping[int, Mapping[str, Any]],
    node_of_earlier: Mapping[int, int],
    approved: Mapping[str, Mapping[str, Any]],
) -> list[_Prepared]:
    """Attach a fingerprint and a verdict (if any) to every pairing.

    A `confirmed` verdict only raises confidence - the matcher's own reading
    still governs identity.  `corrected` and `split` are different in kind: a
    person's judgement *replaces* the algorithm's, so identity follows the
    verdict rather than the score.  An unconfirmed link is still applied -
    review changes the marking, never the availability, exactly as an
    unapproved import difference does not block a version from being read.
    """
    prepared: list[_Prepared] = []
    for link in raw_links:
        earlier_row = earlier_by_id.get(link.earlier_id) if link.earlier_id else None
        later_row = later_by_id.get(link.later_id) if link.later_id else None
        fingerprint = _fingerprint(link.how, earlier_row, later_row)
        verdict = approved.get(fingerprint)

        if link.later_id is None:
            display = link
            if verdict is not None:
                display = replace(link, confident=True,
                                  note=link.note or verdict["note"] or "")
            prepared.append(_Prepared(display, fingerprint, earlier_row, later_row, "none"))
            continue

        can_inherit = (
            link.how in ("kept", "renumbered")
            and node_of_earlier.get(link.earlier_id) is not None
        )

        if verdict is None:
            action = "inherit" if can_inherit else "mint"
            inherit_node = node_of_earlier.get(link.earlier_id) if can_inherit else None
            prepared.append(_Prepared(link, fingerprint, earlier_row, later_row,
                                      action, inherit_node))
            continue

        if verdict["verdict"] == "corrected" and verdict["node_id"]:
            display = replace(link, confident=True,
                              note=link.note or verdict["note"] or "poprawione przez człowieka")
            prepared.append(_Prepared(display, fingerprint, earlier_row, later_row,
                                      "inherit", verdict["node_id"]))
            continue

        if verdict["verdict"] in ("corrected", "split"):
            # Not the same provision: the later one is minted a node of its
            # own, and the earlier one's node simply gains no successor here -
            # which is what makes it read as gone, without touching a status
            # column that belongs to a different version's own import.
            display = replace(link, how="split", confident=True,
                              note=link.note or verdict["note"] or "rozdzielone przez człowieka")
            prepared.append(_Prepared(display, fingerprint, earlier_row, later_row, "mint"))
            continue

        # confirmed
        display = replace(link, confident=True, note=link.note or verdict["note"] or "")
        action = "inherit" if can_inherit else "mint"
        inherit_node = node_of_earlier.get(link.earlier_id) if can_inherit else None
        prepared.append(_Prepared(display, fingerprint, earlier_row, later_row,
                                  action, inherit_node))
    return prepared


def _record(item: _Prepared, node_id: int | None) -> dict[str, Any]:
    return {
        "earlier_unit_id": item.link.earlier_id,
        "later_unit_id": item.link.later_id,
        "node_id": node_id,
        "how": item.link.how,
        "score": item.link.score,
        "confident": item.link.confident,
        "earlier_citation": _citation(item.earlier),
        "later_citation": _citation(item.later),
        "earlier_text": content(item.earlier) if item.earlier is not None else "",
        "later_text": content(item.later) if item.later is not None else "",
        "fingerprint": item.fingerprint,
        "note": item.link.note,
    }


def assign_nodes(
    db,
    act_id: int,
    text_id: int,
    units: Sequence[Mapping[str, Any]],
    previous: Sequence[Mapping[str, Any]] | None = None,
    previous_text_id: int | None = None,
) -> Assignment:
    """Work out a node for every unit of a version, and store it.

    `units` and `previous` are whole unit trees as stored, in document order.
    Pass no `previous` for an act's earliest version.  `text_id` and
    `previous_text_id` are what the reconciliation is recorded against
    (`act_texts.identified_against`), which is what lets a later check tell a
    version identified against its true, current predecessor from one left
    stale by an import that arrived out of order.
    """
    result = Assignment()

    # `is None`, not falsiness: a predecessor that exists but holds no units is
    # still a predecessor, and everything in this version is simply added to
    # it.  Treated as "first version" it was stored as identified against
    # nothing, which `stale_versions` then flagged for ever.
    if previous is None:
        node_ids = db.mint_nodes(act_id, len(units))
        result.node_of = {row["id"]: node for row, node in zip(units, node_ids)}
        result.minted = len(node_ids)
        db.set_node_ids(result.node_of)
        # Nothing to reconcile against - not reconciled, and not stale either.
        db.replace_version_links(act_id, text_id, previous_text_id, [])
        return result

    earlier_by_id = {row["id"]: row for row in previous}
    later_by_id = {row["id"]: row for row in units}
    node_of_earlier = {row["id"]: row["node_id"] for row in previous}

    raw_links = reconcile(previous, units)
    approved = db.approved_links(act_id)
    prepared = _prepare(raw_links, earlier_by_id, later_by_id, node_of_earlier, approved)

    for item in prepared:
        if item.action == "inherit":
            result.node_of[item.link.later_id] = item.inherit_node
            result.inherited += 1

    to_mint = [item for item in prepared if item.action == "mint"]
    node_ids = db.mint_nodes(act_id, len(to_mint))
    for item, node_id in zip(to_mint, node_ids):
        result.node_of[item.link.later_id] = node_id
        # A demoted provision is new, but not out of nowhere: record which
        # provision handed it those words.
        if item.link.how == "demoted":
            db.record_node_provenance(
                node_id, node_of_earlier.get(item.link.earlier_id), item.link.note
            )
    result.minted = len(node_ids)

    result.links = [item.link for item in prepared]
    db.set_node_ids(result.node_of)
    db.replace_version_links(act_id, text_id, previous_text_id, [
        _record(item, result.node_of.get(item.link.later_id) if item.link.later_id else None)
        for item in prepared
    ])
    return result
