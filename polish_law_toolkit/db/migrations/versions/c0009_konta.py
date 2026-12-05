"""Rewizja zarezerwowana: tu były konta użytkowników, dziś ma je osobny moduł.

Tabele `users` i `login_attempts` powstawały w tym miejscu. Rdzeń publicznej paczki nie ma
logowania, więc ich DDL przeszedł do historii modułu, który je dostarcza. Rewizja zostaje, bo
istniejące bazy są już na `c0009` (usunięcie jej zatrzymałoby preflight), ale niczego nie robi:
bazy, które tabele mają, zachowują je razem z wierszami, a nowe dostają je dopiero z modułu.
"""

revision = "c0009"
down_revision = "c0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    raise NotImplementedError(
        "Rewizja c0009 nie ma odwrotności: wracasz do kopii (`kopia --przywroc`).")
