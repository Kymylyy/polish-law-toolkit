"""Które moduły są w tej bazie zainstalowane i które z nich są włączone.

Schemat modułu stoi w jego własnej historii migracji z własną tabelą wersji
(`alembic_version_<moduł>`), więc to, czy moduł jest *zainstalowany*, mówi
istnienie tej tabeli.  Czy jest *włączony*, mówi ta tabela: wyłączenie modułu
nie rusza ani jego schematu, ani danych (docs/plan-modularyzacji.md, §5.3).
Stoi w bazie, a nie w pliku ustawień, bo baza jest wspólna dla wszystkich
serwerów i worktree, a schemat modułu jest jeden dla nich wszystkich.
"""

from alembic import op

revision = "c0003"
down_revision = "c0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE app_modules (
        name       TEXT PRIMARY KEY,
        active     BOOLEAN NOT NULL DEFAULT TRUE,
        changed_at TEXT NOT NULL,
        -- The run that last changed it, where a run did (the modules panel).
        run_id     INTEGER REFERENCES import_runs(id) ON DELETE SET NULL
    )""")


def downgrade() -> None:
    raise NotImplementedError(
        "Rewizja c0003 nie ma odwrotności: wracasz do kopii (`kopia --przywroc`).")
