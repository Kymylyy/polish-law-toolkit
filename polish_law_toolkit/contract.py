"""The contract with the programs that read this data (`docs/kontrakt-dla-odbiorcow.md`).

The number is the receiver's way to know whether what it was built against still holds:
a new field or a new value of a vocabulary raises the minor part, removing or changing the meaning of
anything raises the major part, a correction of the description alone the patch.  The fields below are
the ones the contract promises; the existing ones (`acts`, `act_texts`, `units`, `act_nodes` as they
were) are not listed because they are not changed.  `docs/kontrakt-dla-odbiorcow.md` holds the same
table in a block a test compares with this one, so the document cannot drift from the schema.
"""

from __future__ import annotations

CONTRACT_VERSION = "1.0.0"

#: table -> the columns the contract adds to it, which a receiver may rely on.
ADDED_COLUMNS = {
    "acts": ("changed_at", "row_version"),
    "act_texts": ("changed_at", "row_version", "text_key", "text_date", "text_date_source",
                  "text_date_gap", "state_as_of", "state_as_of_source", "state_as_of_gap",
                  "state_flags"),
    "act_nodes": ("uid",),
}

#: New tables: table -> columns.
ADDED_TABLES = {
    "deleted_rows": ("id", "table_name", "key", "act_eli", "deleted_at", "row_version"),
    "id_remap": ("id", "table_name", "old_id", "new_id", "method", "at"),
}


def describe() -> dict:
    return {"version": CONTRACT_VERSION,
            "added_columns": {k: list(v) for k, v in ADDED_COLUMNS.items()},
            "added_tables": {k: list(v) for k, v in ADDED_TABLES.items()}}
