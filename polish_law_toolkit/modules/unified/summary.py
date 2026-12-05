"""The line of numbers on this module's card of the front page (`Area.summary`)."""

from __future__ import annotations


def summary(db) -> str:
    """How many acts hold a tekst ujednolicony; one statement, since the front page asks on every load."""
    held = db.conn.execute("""SELECT COUNT(DISTINCT act_id) FROM act_texts
                               WHERE kind IS NULL AND text_type = 'U'""").fetchone()[0]
    return f"{int(held)} aktów z tekstem ujednoliconym"
