"""Rewizja pusta.

Zakładała tabele i kolumnę, które należą teraz do osobnego modułu (osobny moduł, ten sam
kod). Rewizja zostaje w łańcuchu, żeby `u0004` miał przodka, ale sama niczego nie robi: instalacja
samych tekstów ujednoliconych nie ma tych tabel. Baza, w której ją zastosowano wcześniej, ma je i
dane w nich, a dalej zakłada je ten drugi moduł (`IF NOT EXISTS`). Zmiana treści rewizji już
zastosowanej jest wyjątkiem od reguły z `CLAUDE.md`; dotyczy tylko świeżych instalacji.
"""

from alembic import op  # noqa: F401

revision = "u0003"
down_revision = "u0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
