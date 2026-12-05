"""Początek historii modułu „Eksport dla AI”: bez tabel.

Moduł niczego nie przechowuje - pliki powstają w katalogu wskazanym poleceniem
(domyślnie w katalogu eksportów), a dane czyta z tabel rdzenia. Historia
istnieje po to, żeby panel modułów miał czego instalować (tabela wersji części)
i żeby moduł dało się włączyć i wyłączyć jak każdy inny.
"""

revision = "k0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
