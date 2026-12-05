"""Where each provision of a text came from in the text before it.

`version_links` already says how the matcher paired the provisions of two consecutive texts of an
act (`kept`, `renumbered`, `added`, `removed`, `demoted`); the receiving system asks a plainer
question - was this provision the same, reworded, moved, new, or gone - and wants an address that
does not change when a text is read again.  This puts the one in terms of the other, and says so
where it cannot: a pairing the matcher itself was unsure of is `niepewne`, never rounded to a
status.  Nothing is stored; it reads the links and the node addresses (`act_nodes.uid`).
"""

from __future__ import annotations

from collections import Counter

STATUSES = ("bez_zmian", "zmienione_brzmienie", "przenumerowany", "uchylony", "dodany",
            "obnizony", "niepewne")

_HOW = {"renumbered": "przenumerowany", "added": "dodany", "removed": "uchylony",
        "demoted": "obnizony"}


def status_of(how: str, confident: int, earlier_text: str | None, later_text: str | None) -> str:
    """One link's status.  An unsure pairing stays unsure."""
    if not confident:
        return "niepewne"
    if how == "kept":
        return "bez_zmian" if (earlier_text or "") == (later_text or "") else "zmienione_brzmienie"
    return _HOW.get(how, "niepewne")


def provenance(db, act_id: int) -> list[dict]:
    """Every provision of every text of the act that has a text before it, with its status."""
    rows = db.conn.execute(
        """SELECT l.text_id, l.against_text_id, l.how, l.confident, l.earlier_citation,
                  l.later_citation, l.earlier_text, l.later_text, n.uid, t.text_key,
                  a.text_key AS against_key
             FROM version_links l
             JOIN act_texts t ON t.id = l.text_id
             LEFT JOIN act_texts a ON a.id = l.against_text_id
             LEFT JOIN act_nodes n ON n.id = l.node_id
            WHERE l.act_id = %s
         ORDER BY l.text_id, l.ordinal""", (act_id,)).fetchall()
    return [{"text_key": r["text_key"], "against_text_key": r["against_key"], "node_uid": r["uid"],
             "status": status_of(r["how"], r["confident"], r["earlier_text"], r["later_text"]),
             "earlier": r["earlier_citation"], "later": r["later_citation"]} for r in rows]


def report(db) -> str:
    """Measurement (Markdown): links by status, and how many carry a node address."""
    counts: Counter = Counter()
    addressed = total = 0
    for row in db.conn.execute(
            "SELECT l.how, l.confident, l.earlier_text, l.later_text, n.uid "
            "FROM version_links l LEFT JOIN act_nodes n ON n.id = l.node_id"):
        counts[status_of(row["how"], row["confident"], row["earlier_text"], row["later_text"])] += 1
        total += 1
        addressed += 1 if row["uid"] else 0
    acts = db.conn.execute("SELECT count(DISTINCT act_id) FROM version_links").fetchone()[0]
    lines = ["## Pochodzenie przepisów między tekstami", "",
             f"Powiązań: {total} w {acts} aktach; z adresem węzła: {addressed}.", "",
             "| status | powiązania |", "|---|---:|"]
    lines += [f"| {s} | {counts.get(s, 0)} |" for s in STATUSES]
    return "\n".join(lines)
