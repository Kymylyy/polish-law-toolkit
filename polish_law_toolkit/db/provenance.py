"""Which script produced an act's artefacts, gathered per stage.

Part of `Database`; `db/__init__.py` says why it is a mixin.

The stamps themselves are written by the stage that produced the artefact -
`replace_checks` writes `checks_version`, `replace_version_links` writes
`identity_version`, and so on - because a stamp written anywhere else would be
a second thing to remember.  What lives here is the reading of them: one query
per stage, driven by `provenance.STAGES` rather than by six hand-written
queries, so adding a stage adds a row to a table and nothing else.

The rule this module exists to keep: **an artefact with no stamp is one whose
provenance is unknown, and unknown is not the same as out of date.**  In SQL
that distinction is one `IS NULL` away from vanishing - `WHERE version != ?`
quietly drops every unstamped row - so the counts are kept apart all the way to
`StageState.status`, where `nieznana` wins over `nieaktualna`.
"""

from __future__ import annotations

from polish_law_toolkit.db.conn import Conn

from dataclasses import dataclass

from ..provenance import STAGES


@dataclass(frozen=True, slots=True)
class StageState:
    """Where one act stands on one stage.

    `recorded` holds the distinct stamps found, `None` among them where some
    artefact carries none - so a page can say "1.0.0 i nieznana" rather than
    collapsing the two into a single reassuring number.
    """

    stage: str
    label: str
    current: str
    scope: str
    scope_forms: tuple[str, ...]
    confirm: str
    note: str
    recorded: tuple[str | None, ...]
    unknown: int
    stale: int
    fresh: int
    #: `brak` - nothing of this stage exists for this act, so there is nothing
    #: to be stale.  `nieznana` - something exists and we cannot say what made
    #: it.  `nieaktualna` - an older script made it.  `aktualna` - today's did.
    #: Unknown outranks stale deliberately: "we do not know" is a worse answer
    #: than "we know, and it is old", and reporting it as the milder of the two
    #: is the failure this whole feature is about.
    status: str

    @property
    def total(self) -> int:
        return self.unknown + self.stale + self.fresh

    @property
    def needs_rerun(self) -> int:
        """Artefacts a re-run would rewrite: everything not stamped today."""
        return self.unknown + self.stale


def _status(unknown: int, stale: int, fresh: int) -> str:
    if unknown:
        return "nieznana"
    if stale:
        return "nieaktualna"
    if fresh:
        return "aktualna"
    return "brak"


class ProvenanceQueries:
    conn: Conn

    def stamp_stage(self, row_id: int, stage: str, version: str) -> None:
        """Record that `version` of `stage` produced that row.

        Takes the stage rather than the column so that a writer names what it
        did rather than where the answer is filed; the column is the register's
        business.  The id is whatever that stage's table is keyed by - a text
        for most of them, and whatever a module stamps for the rest.
        """
        entry = STAGES[stage]
        self.conn.execute(
            f"UPDATE {entry.table} SET {entry.column} = %s WHERE id = %s",
            (version, row_id))

    def stage_versions(self, act_id: int) -> list[StageState]:
        """Every stage, and what this act's artefacts of it were made by.

        One row per stage, always - a stage with nothing behind it reports
        `brak` rather than being left out, because "we have never done this"
        and "we did it and it is fine" must not render the same.
        """
        states: list[StageState] = []
        for name, entry in STAGES.items():
            rows = self.conn.execute(
                f"SELECT {entry.column} AS v, count(*) AS n "
                f"FROM {entry.table} WHERE {entry.act_column} = %s "
                f"{entry.where} GROUP BY v",
                (act_id,)).fetchall()
            unknown = stale = fresh = 0
            recorded: list[str | None] = []
            for row in rows:
                value, count = row["v"], int(row["n"])
                recorded.append(value)
                if value is None:
                    unknown += count
                elif value == entry.version:
                    fresh += count
                else:
                    stale += count
            states.append(StageState(
                stage=name, label=entry.label, current=entry.version,
                scope=entry.scope, scope_forms=entry.scope_forms, confirm=entry.confirm, note=entry.note,
                recorded=tuple(recorded), unknown=unknown, stale=stale,
                fresh=fresh, status=_status(unknown, stale, fresh)))
        return states
