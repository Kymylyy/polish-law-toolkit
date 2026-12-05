"""Zestawy zmian: stan wczytanych zdarzeń i pamięć o partnerach.

`sync_events` dostaje stan: `applied` (zdarzenie jest w mocy), `pending` (nie ma
jeszcze aktu albo odcisku, do którego się odnosi), `conflict` (dwie osoby
rozstrzygnęły to samo inaczej i człowiek jeszcze nie wybrał), `stale` (cudze
zdarzenie, które nasza własna decyzja już wyprzedziła), `resolved` (konflikt
rozstrzygnięty). `sync_peers` pamięta, dokąd z naszego dziennika doszedł
ostatni zestaw wysłany danemu partnerowi, żeby następny niósł tylko nowe.

Zdarzenia dostają też `received_at`: kiedy ten komputer je poznał (dla własnych
równe `created_at`). Dopisanie kolumn z wartością domyślną niczego nie niszczy,
więc rewizja nie ma odwrotności z przyzwyczajenia rdzenia.
"""

from alembic import op

revision = "c0011"
down_revision = "c0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE sync_events ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'applied'")
    op.execute("ALTER TABLE sync_events ADD COLUMN IF NOT EXISTS status_note TEXT")
    op.execute("ALTER TABLE sync_events ADD COLUMN IF NOT EXISTS received_at TEXT")
    op.execute("UPDATE sync_events SET received_at = created_at WHERE received_at IS NULL")
    op.execute("CREATE INDEX IF NOT EXISTS idx_sync_events_status ON sync_events (status) "
               "WHERE status <> 'applied'")
    op.execute("""
        CREATE TABLE IF NOT EXISTS sync_peers (
            name TEXT PRIMARY KEY,
            last_exported_id BIGINT NOT NULL DEFAULT 0,
            last_exported_at TEXT,
            last_imported_at TEXT
        )""")


def downgrade() -> None:
    raise NotImplementedError(
        "Rewizja c0011 nie ma odwrotności: wracasz do kopii (`kopia --przywroc`).")
