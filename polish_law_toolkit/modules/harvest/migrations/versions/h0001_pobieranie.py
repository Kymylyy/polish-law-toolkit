"""Katalog aktów, kolejka pobierania, zużycie API i stan pobierania masowego.

`harvest_catalog` to to, co źródło wymienia w swoich wykazach rocznych i co
jakiś dostawca (`Module.fetch_providers`) uznał za swoje; kluczem jest
kanoniczny adres ELI.  `harvest_queue` to trwała lista aktów do pobrania albo
sprawdzenia, jeden wiersz na akt - pobranie pętlą w pamięci nie przeżywało
restartu.  `harvest_usage` liczy żądania do źródła godzina po godzinie, a
`harvest_state` trzyma to, co ma przeżyć restart i być widoczne z każdego
serwera na tej bazie: wstrzymanie, przerwę po odmowie źródła, znacznik
pierwszego oznaczenia ulubionych.

Kolejka i zużycie są lokalne dla maszyny i nie wchodzą do paczek.
"""

from alembic import op

revision = "h0001"
down_revision = None
branch_labels = None
depends_on = None

_UP = [
    """CREATE TABLE harvest_catalog (
        eli              TEXT PRIMARY KEY,
        publisher        TEXT NOT NULL,
        year             INTEGER NOT NULL,
        position         INTEGER NOT NULL,
        title            TEXT NOT NULL,
        act_type         TEXT,
        status           TEXT,
        -- `changeDate` of the listing; a signal, never a reason to skip a look.
        change_date      TEXT,
        announcement_date TEXT,
        -- 1 = first wave; NULL = no provider wants it (any more).
        wave             INTEGER,
        provider         TEXT,
        discovered_at    TEXT NOT NULL,
        seen_at          TEXT NOT NULL
    )""",
    "CREATE INDEX idx_harvest_catalog_wave ON harvest_catalog(wave, year)",
    """CREATE TABLE harvest_queue (
        eli           TEXT PRIMARY KEY,
        provider      TEXT NOT NULL,
        -- pobierz (not held) | sprawdz (held; look at the source again)
        kind          TEXT NOT NULL,
        -- 0 favorite, 1 asked for by a person, 2 scheduled check, 3 filling in
        priority      INTEGER NOT NULL,
        -- czeka | wstrzymany (too many failures; a person resumes it)
        state         TEXT NOT NULL DEFAULT 'czeka',
        attempts      INTEGER NOT NULL DEFAULT 0,
        next_try_at   TEXT NOT NULL,
        last_error    TEXT,
        last_done_at  TEXT,
        last_outcome  TEXT,
        enqueued_at   TEXT NOT NULL,
        source        TEXT NOT NULL
    )""",
    "CREATE INDEX idx_harvest_queue_due ON harvest_queue(state, next_try_at, priority)",
    """CREATE TABLE harvest_usage (
        -- 'YYYY-MM-DDTHH', UTC
        hour                TEXT PRIMARY KEY,
        requests            INTEGER NOT NULL DEFAULT 0,
        background_requests INTEGER NOT NULL DEFAULT 0,
        bytes               BIGINT NOT NULL DEFAULT 0,
        throttled           INTEGER NOT NULL DEFAULT 0
    )""",
    """CREATE TABLE harvest_state (
        key        TEXT PRIMARY KEY,
        value      TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
]


def upgrade() -> None:
    for statement in _UP:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS harvest_state, harvest_usage, harvest_queue, harvest_catalog")
