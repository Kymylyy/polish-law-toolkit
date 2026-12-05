"""Schemat początkowy rdzenia.

Treść siedzi w `c0001_poczatkowy.sql` obok, a nie w tym pliku, żeby komentarze
przy tabelach - to „dlaczego”, którego nie ma w kodzie - zostały czytelne jako
SQL.  To ta część dawnego `0001_poczatkowy.sql`, która należy do rdzenia;
tabele osi czasu i modelu językowego zakładają migracje tych modułów.
"""

from pathlib import Path

from alembic import op

revision = "c0001"
down_revision = None
branch_labels = None
depends_on = None

_SQL = Path(__file__).resolve().parents[1] / "c0001_poczatkowy.sql"


def upgrade() -> None:
    sql = _SQL.read_text(encoding="utf-8")
    # `%` stands in the comments only (a percentage quoted from a measurement),
    # and the driver reads it as a placeholder wherever it is.
    op.get_bind().exec_driver_sql(sql.replace("%", "%%"))


def downgrade() -> None:
    raise NotImplementedError(
        "Schemat rdzenia nie ma odwrotności: wracasz do kopii (`kopia --przywroc`).")
