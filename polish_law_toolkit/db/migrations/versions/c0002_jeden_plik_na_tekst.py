"""Jeden wiersz `act_texts` na plik, z wyjątkiem tekstów zarchiwizowanych.

Część dawnej rewizji `0002`, która dotyczy tabeli rdzenia: ograniczenie
`UNIQUE(act_id, text_type, file_name)` zastępuje indeks częściowy, który nie
obejmuje wierszy `kind = 'unified_archive'`.  Zachowanie zastąpionego tekstu
jako archiwalnego robi `replace_text`, czyli rdzeń, więc indeks należy do
rdzenia, choć wprowadził go moduł tekstów ujednoliconych.
"""

from alembic import op

revision = "c0002"
down_revision = "c0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE act_texts DROP CONSTRAINT act_texts_act_id_text_type_file_name_key")
    op.execute("""CREATE UNIQUE INDEX idx_texts_one_per_file ON act_texts(act_id, text_type, file_name)
        WHERE kind IS DISTINCT FROM 'unified_archive'""")


def downgrade() -> None:
    raise NotImplementedError(
        "Rewizja c0002 nie ma odwrotności: wracasz do kopii (`kopia --przywroc`).")
