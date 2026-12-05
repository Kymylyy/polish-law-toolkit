"""Cztery kolumny `act_texts` przestają być kolumnami rdzenia.

`based_on_text_id`, `amendment_eli`, `announcement_eli` i `derive_version`
opisują, skąd wzięła się wersja tekstu i na czym ją zbudowano - to sprawa osi
czasu, więc dopisuje je jej własna historia (`t0002`, `ADD COLUMN IF NOT
EXISTS`), a rdzeń i moduł `unified` ich nie czytają ani nie piszą.  `c0001`
jeszcze je zakłada i nie wolno go zmienić, bo jest już zastosowany w każdej
bazie; ta rewizja robi więc to, co da się zrobić bezpiecznie, jak `c0004`:
**usuwa każdą z kolumn tylko tam, gdzie żaden tekst nie ma w niej wartości**.

Dlaczego tylko wtedy.  Rdzeń migruje przed modułami, więc usunięcie kolumny z
danymi zniszczyłoby je, zanim moduł zdąży ją dopisać z powrotem, a rdzeń nie
wie i nie ma wiedzieć, czy moduł je ma.  Pusta kolumna nie niesie niczego, a
moduł, który jej potrzebuje, dopisze ją sam: `t0002` jest idempotentne.
Skutek jest taki sam jak przy `c0004`: świeża baza z modułem ma kolumny (wracają
w `t0002`), świeża baza bez modułu ich nie ma, a baza z danymi je zachowuje.

Przy okazji jedno przepisanie danych, bo rdzeń przestał czytać
`announcement_eli`: tekst, który moduł trzyma w całości, a nie umieścił
nigdzie (obwieszczenie odczytane i niedatowane), miał `kind` NULL i adres
obwieszczenia.  Rdzeń rozpoznaje własny tekst ujednolicony po `kind` NULL, więc
taki tekst dostaje rodzaj `undated` (`kinds.UNDATED_KIND`).  Robi to ta rewizja
- jeżeli kolumna jeszcze jest - i `t0002` (dla baz, w których kolumna wróciła
później), oba idempotentnie.

Kolumny `valid_from` i `valid_to` oraz indeks `idx_texts_timeline` zostają w
rdzeniu: to datowanie wersji (`identity/dated.py`, `db/versions.py`), które
rdzeń czyta neutralnie, a indeks stoi tylko na kolumnach rdzenia
(`act_id, valid_from`).

Rewizja nie ma odwrotności, jak pozostałe w rdzeniu.
"""

from alembic import op

revision = "c0005"
down_revision = "c0004"
branch_labels = None
depends_on = None

_MOVED = ("based_on_text_id", "amendment_eli", "announcement_eli", "derive_version")


def upgrade() -> None:
    # Before any column goes: the rows that say "held, not placed" by an
    # address in a column are given the kind that says it in the core's words.
    op.execute("""DO $$
    BEGIN
        IF EXISTS (SELECT 1 FROM information_schema.columns
                   WHERE table_schema = current_schema()
                     AND table_name = 'act_texts' AND column_name = 'announcement_eli') THEN
            UPDATE act_texts SET kind = 'undated'
            WHERE kind IS NULL AND announcement_eli IS NOT NULL;
        END IF;
    END $$""")
    # Nested, not `AND`ed: PL/pgSQL plans the whole condition at once, and a
    # column that is not there fails the planning before the first half can say so.
    for column in _MOVED:
        op.execute(f"""DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM information_schema.columns
                       WHERE table_schema = current_schema()
                         AND table_name = 'act_texts' AND column_name = '{column}') THEN
                IF NOT EXISTS (SELECT 1 FROM act_texts WHERE {column} IS NOT NULL) THEN
                    ALTER TABLE act_texts DROP COLUMN {column};
                END IF;
            END IF;
        END $$""")


def downgrade() -> None:
    raise NotImplementedError(
        "Rewizja c0005 nie ma odwrotności: wracasz do kopii (`kopia --przywroc`).")
