"""Kolumna `import_runs.llm_run_id` przestaje być kolumną rdzenia.

Znacznik przebiegu u zewnętrznej usługi należy do modułu, który z niej
korzysta, więc dopisuje go jego własna historia (`l0002`, `ADD COLUMN IF NOT
EXISTS`), a rdzeń nie czyta ani nie pisze tej kolumny.  `c0001` jeszcze ją
zakłada i nie wolno go zmienić, bo jest już zastosowany w każdej bazie; ta
rewizja robi więc to, co da się zrobić bezpiecznie: **usuwa kolumnę tylko
tam, gdzie żaden przebieg nie ma w niej wartości**.

Dlaczego tylko wtedy.  Rdzeń migruje przed modułami, więc usunięcie kolumny z
danymi zniszczyłoby je, zanim moduł zdąży ją dopisać z powrotem; a rdzeń nie
wie i nie ma wiedzieć, czy któryś moduł te dane ma.  Pusta kolumna nie niesie
niczego, a moduł, który jej potrzebuje, dopisze ją sam: `l0002` jest
idempotentne.  Skutek:

* świeża baza z modułem - kolumna powstaje w `c0001`, ginie tutaj, wraca w
  `l0002`; baza jest taka sama jak przedtem;
* świeża baza bez modułu - kolumny nie ma;
* baza z przebiegami modułu - kolumna zostaje z danymi, `l0002` niczego nie
  zmienia, a od teraz należy do modułu (jego „usuń dane” ją zabiera);
* baza, którą moduł opuścił z danymi w kolumnie - kolumna zostaje, jak
  zostawia ją każde odłączenie bez „usuń dane”.

Rewizja nie ma odwrotności, jak pozostałe w rdzeniu.
"""

from alembic import op

revision = "c0004"
down_revision = "c0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""DO $$
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM import_runs WHERE llm_run_id IS NOT NULL) THEN
            ALTER TABLE import_runs DROP COLUMN IF EXISTS llm_run_id;
        END IF;
    END $$""")


def downgrade() -> None:
    raise NotImplementedError(
        "Rewizja c0004 nie ma odwrotności: wracasz do kopii (`kopia --przywroc`).")
