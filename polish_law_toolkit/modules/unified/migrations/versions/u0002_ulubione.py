"""Ulubione teksty ujednolicone.

Ulubiony akt jest sprawdzany u źródła częściej i przed resztą, a na liście
`/ujednolicone` stoi na górze.  Klucz to kanoniczny adres ELI, nie `act_id`:
akt można oznaczyć, zanim jego tekst został pobrany (masowe pobieranie
oznacza też to, czego jeszcze nie ma), a po pobraniu wiersz sam się z nim
wiąże, bo adres jest ten sam.

`source` odróżnia wybór człowieka (`reczne`) od hurtowego oznaczenia
dotychczasowych aktów przy pierwszym masowym pobieraniu (`seed`), żeby to
drugie dało się cofnąć jednym poleceniem, nie ruszając pierwszego.
"""

from alembic import op

revision = "u0002"
down_revision = "u0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """CREATE TABLE unified_favorites (
            eli      TEXT PRIMARY KEY,
            added_at TEXT NOT NULL,
            -- reczne | seed
            source   TEXT NOT NULL DEFAULT 'reczne'
        )""")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS unified_favorites")
