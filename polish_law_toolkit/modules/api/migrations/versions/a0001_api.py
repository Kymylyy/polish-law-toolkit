"""Początek historii modułu „API”: bez tabel.

Moduł niczego nie przechowuje - trasy montuje z usług zgłoszonych przez moduły i niczego
nie zapisuje. Historia istnieje po to, żeby panel modułów miał czego instalować (tabela wersji części)
i żeby moduł dało się włączyć i wyłączyć jak każdy inny.
"""

revision = "a0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
