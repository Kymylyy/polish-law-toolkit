"""Indeksy na kolumnach, które wskazują na `act_nodes`, bo bez nich kasowanie aktu skanuje tabelę.

Klucz obcy z `ON DELETE SET NULL` albo `CASCADE` zmusza bazę, żeby przy
skasowaniu każdego wiersza `act_nodes` znalazła wiersze, które na niego
wskazują. Bez indeksu na kolumnie wskazującej to pełny przegląd tabeli na
każdy skasowany wiersz, więc zastąpienie aktu o ponad milionie jednostek
(wczytanie paczki, przeliczenie od zera) trwa kwadratowo: `DELETE FROM
act_nodes WHERE act_id = …` liczyło ponad dwie godziny i się nie kończyło.
Indeksy są częściowe tam, gdzie kolumna bywa pusta.

Dopisanie indeksów nic nie niszczy, więc rewizja nie ma odwrotności tylko z
przyzwyczajenia rdzenia.
"""

from alembic import op

revision = "c0007"
down_revision = "c0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE INDEX IF NOT EXISTS idx_act_nodes_derived_from "
               "ON act_nodes (derived_from) WHERE derived_from IS NOT NULL")
    op.execute("CREATE INDEX IF NOT EXISTS idx_link_approvals_node "
               "ON link_approvals (node_id) WHERE node_id IS NOT NULL")
    op.execute("CREATE INDEX IF NOT EXISTS idx_version_links_node "
               "ON version_links (node_id) WHERE node_id IS NOT NULL")


def downgrade() -> None:
    raise NotImplementedError(
        "Rewizja c0007 nie ma odwrotności: wracasz do kopii (`kopia --przywroc`).")
