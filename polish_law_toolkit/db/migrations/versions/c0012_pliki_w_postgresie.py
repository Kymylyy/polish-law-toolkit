"""Pliki pobranych źródeł w bazie: tabela `stored_files`.

Ustawienie „przechowuj pliki w PostgreSQL” (`Settings.files_in_postgres`) kieruje
tu to, co inaczej leżałoby w `data/cache/`: PDF-y i HTML-e pobrane z API oraz
te, które wczytała paczka. Klucz to ścieżka względem katalogu pamięci
podręcznej, jak nazwa pliku na dysku, więc ten sam plik ma ten sam adres w obu
miejscach. Tabela należy do komputera (jak kolejka), nie do aktu, więc w
paczkach nie jedzie jako wiersze: pliki jadą w niej jako `files/…`
(`parcel.schema.LEFT_OUT`). Dopisanie tabeli niczego nie niszczy, więc rewizja
nie ma odwrotności z przyzwyczajenia rdzenia.
"""

from alembic import op

revision = "c0012"
down_revision = "c0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS stored_files (
            path TEXT PRIMARY KEY,
            sha256 TEXT NOT NULL,
            size BIGINT NOT NULL,
            content BYTEA NOT NULL,
            stored_at TEXT NOT NULL
        )""")
    # A PDF is compressed already; asking the server to try again only costs time.
    op.execute("ALTER TABLE stored_files ALTER COLUMN content SET STORAGE EXTERNAL")


def downgrade() -> None:
    raise NotImplementedError(
        "Rewizja c0012 nie ma odwrotności: wracasz do kopii (`kopia --przywroc`).")
