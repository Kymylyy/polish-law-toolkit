"""Daty tekstów: `text_date` (data aktu) i `state_as_of` (na jaki dzień tekst pokazuje stan), z powodem braku.

`valid_from` i `valid_to` zostają, jak były: dla tekstu jednolitego to data obwieszczenia, dla wersji
zbudowanej data, od której zmiana obowiązuje. Obowiązywanie tekstu może jednak zależeć od przepisów
przejściowych, więc nie wolno go utożsamiać z datą aktu ani ze stanem, który tekst przedstawia.
Dlatego dwie osobne rzeczy, każda ze źródłem i powodem braku (nigdy zgadywania):

* `text_date` - data aktu lub publikacji tekstu: obwieszczenia, ogłoszenia aktu, stopki PDF-u
  tekstu ujednoliconego, tytułu ustawy zmieniającej (słownik w `docs/kontrakt-dla-odbiorcow.md`);
* `state_as_of` - na jaki dzień tekst jednolity albo ujednolicony pokazuje stan prawny, liczone z noty
  „Opracowano na podstawie” i dat wejścia w życie wymienionych w niej aktów; `state_flags`
  (JSON) mówi np., że tekst zawiera zmiany, które w dniu jego wygenerowania jeszcze nie weszły w życie.

Kolumny należą do rdzenia (neutralne dla odbiorców); wylicza je moduł osi czasu (`daty`), więc bez
niego zostają puste. Dopisanie kolumn niczego nie niszczy, więc rewizja nie ma odwrotności.
"""

from alembic import op

revision = "c0015"
down_revision = "c0014"
branch_labels = None
depends_on = None

COLUMNS = ("text_date", "text_date_source", "text_date_gap",
           "state_as_of", "state_as_of_source", "state_as_of_gap", "state_flags")


def upgrade() -> None:
    for column in COLUMNS:
        op.execute(f"ALTER TABLE act_texts ADD COLUMN IF NOT EXISTS {column} TEXT")


def downgrade() -> None:
    raise NotImplementedError(
        "Rewizja c0015 nie ma odwrotności: wracasz do kopii (`kopia --przywroc`).")
