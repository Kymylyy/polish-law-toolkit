"""The act the suite starts from, and putting it in a database.

DU/1992/86 is the corporate income tax act.  Its first article and the little
enumeration under it are enough to exercise every level the tree builder knows
- article, ustęp, punkt, litera, and a common part closing the list - which is
why nearly every file in the suite reaches for it.
"""

from __future__ import annotations

from polish_law_toolkit.diffing import assignments_to_lines

from .pdf import build, built, line, numbered

META = {
    "ELI": "DU/1992/86", "publisher": "DU", "year": 1992, "pos": 86, "volume": 21,
    "address": "WDU19920210086", "displayAddress": "Dz.U. 1992 nr 21 poz. 86",
    "title": "Ustawa o podatku dochodowym od osób prawnych", "type": "Ustawa",
    "status": "akt posiada tekst jednolity", "inForce": "IN_FORCE",
    "keywords": ["podatki"],
    "references": {"Akty zmienione": [{"id": "DU/1991/216", "date": "1992-01-01"}]},
}

TREE_LINES = [
    line(97, "Art. 1. 1. Ustawa reguluje opodatkowanie dochodów osób prawnych."),
    line(97, "2. Zwalnia się od podatku:"),
    line(71, "1) dochody z gospodarki leśnej;"),
    line(71, "2) dochody rolnicze:"),
    line(97, "a) z uprawy zbóż,"),
    line(97, "b) z hodowli;"),
    line(71, "– w zakresie określonym w odrębnych przepisach."),
]


def store(db, meta=META, lines=TREE_LINES, *, source_lines=False):
    """Write the act, one consolidated text and its units; commit.

    `source_lines` also records which line produced which unit, the way
    `graph.persist` does.  Off by default because most of the suite asks about
    the tree alone and the provenance rows would only be noise - on for
    anything about differences, orphan lines or corrections, none of which
    exist without it.
    """
    act_id = db.upsert_act(meta)
    text_id = db.replace_text(
        act_id, text_type="U", text_type_label="tekst ujednolicony",
        file_name="D19920086Lj.pdf", source_url="https://example/x.pdf",
        source_format="pdf", sha256="abc123", byte_size=10, page_count=405,
        basis_note="Opracowano na podstawie: t.j. Dz. U. z 2026 r. poz. 554.",
        stats={"total_units": 7}, warnings=[],
    )
    if source_lines:
        root, builder = built(numbered(list(lines)))
        unit_ids = db.insert_units(act_id, text_id, root)
        db.replace_source_lines(act_id, text_id, assignments_to_lines(
            lines, builder.assignments, unit_ids))
    else:
        unit_ids = db.insert_units(act_id, text_id, build(lines))
    db.conn.commit()
    return act_id, text_id, len(unit_ids)
