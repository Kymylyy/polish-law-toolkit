"""Plany cykliczne: powtarzanie zadania, o które poprosił człowiek (`schedule_plans`).

Moduły ogłaszają rodzaje pracy (`Module.schedules`), a człowiek może poprosić,
żeby jeden z nich, dotąd ręczny, powtarzał się według wpisu w stylu cron albo
co N godzin. Wiersz zapamiętuje tylko tę prośbę: który plan, jaki rytm, w jakim
oknie godzin, od kiedy i kiedy ostatnio ruszył. Sama praca zostaje w modułach.

Baza należy do jednego komputera, więc nie ma tu pola „gdzie wolno”. Jeden plan
ma najwyżej jedno powtarzanie (`UNIQUE`). Dopisanie tabeli niczego nie niszczy,
więc rewizja nie ma odwrotności tylko z przyzwyczajenia rdzenia.
"""

from alembic import op

revision = "c0008"
down_revision = "c0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS schedule_plans (
            id SERIAL PRIMARY KEY,
            plan_key TEXT NOT NULL UNIQUE,
            enabled INTEGER NOT NULL DEFAULT 1,
            rhythm TEXT NOT NULL,
            time_window TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            last_started_at TEXT,
            last_run_id INTEGER,
            last_note TEXT NOT NULL DEFAULT ''
        )""")


def downgrade() -> None:
    raise NotImplementedError(
        "Rewizja c0008 nie ma odwrotności: wracasz do kopii (`kopia --przywroc`).")
