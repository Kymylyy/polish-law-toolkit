"""Przebieg zapamiętuje, które miejsce kolejki zajął (`import_runs.worker`).

Kolejka (`jobs.runner.JobSlots`) ma tyle miejsc, ile ustawiono w ustawieniach,
i do tej pory nic nie mówiło, które zadanie siedzi na którym: strona kolejki
pokazywała „w toku” trzy razy, a człowiek przy ośmiu równoległych zadaniach nie
mógł powiedzieć, co robi każdy z ośmiu. Numer miejsca (od 1; 0 dla zadania, które
zajęło wszystkie naraz) zapisuje `mark_run_working`. Kolumna jest pusta w
starych wierszach i w przebiegach spoza kolejki, i strona to znosi.

Dopisanie kolumny nic nie niszczy, więc rewizja nie ma odwrotności tylko z
przyzwyczajenia rdzenia.
"""

from alembic import op

revision = "c0006"
down_revision = "c0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE import_runs ADD COLUMN IF NOT EXISTS worker INTEGER")


def downgrade() -> None:
    raise NotImplementedError(
        "Rewizja c0006 nie ma odwrotności: wracasz do kopii (`kopia --przywroc`).")
