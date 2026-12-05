"""Trwałe odniesienia do wierszy: uid węzłów i tabela odwzorowań numerów po ponownym wczytaniu.

Part of `Database`; `db/__init__.py` says why it is a mixin.  Klucze tekstów, znacznik
zmiany i nagrobki liczą wyzwalacze (`migrations/versions/c0014`), bo muszą objąć każdą
ścieżkę zapisu; tu jest to, czego wyzwalacz nie wie.

**`act_nodes.uid`.**  Węzeł jest tożsamością przepisu przez wszystkie wersje aktu, więc
jego trwały adres to pierwszy tekst, w którym przepis stanął, i jego ścieżka w tym
tekście: `md5(eli | klucz tekstu | ścieżka)` jako UUID.  Węzeł powstaje wcześniej, niż
jego jednostki dostają `node_id`, więc uid dostaje dopiero `refresh_node_uids`,
wołane tam, gdzie jednostki zyskują węzeł (`set_node_ids`, `insert_units`).  Raz nadany
nie zmienia się, choćby tekst został wczytany od nowa.

**`id_remap`.**  `replace_text` kasuje tekst i jego jednostki i wstawia je od nowa pod
nowymi numerami.  Przed skasowaniem zapamiętujemy numer tekstu i numery jednostek po
ścieżce, a po zapisaniu nowych wpisujemy pary `stary -> nowy` z metodą dopasowania
(`ten_sam_klucz`: ten sam PDF, `ta_sama_nazwa_pliku`: źródło podmieniło plik, `ta_sama_sciezka`:
jednostka o tej samej ścieżce).  Łańcuch jest skracany: wiersz, którego `new_id` sam został
zastąpiony, wskazuje od razu na najnowszy numer, więc tabela nie rośnie z każdym odczytem.
Tekst, który zostaje w bazie pod starym numerem (poprzednia publikacja `U` trafia do
archiwum), niczego tu nie zapisuje: jego numer nadal jest prawdziwy.
"""

from __future__ import annotations

from typing import Any, Iterable

from polish_law_toolkit.db.conn import Conn

from .. import rows as _rows

#: Uzupełnia `act_nodes.uid` tam, gdzie go brak (`{where}` zawęża do wskazanych węzłów).
NODE_UIDS_SQL = """
    UPDATE act_nodes n SET uid = md5(a.eli || '|' || first.text_key || '|' || coalesce(first.path, ''))::uuid::text
      FROM (SELECT DISTINCT ON (u.node_id) u.node_id, t.text_key, u.path
              FROM units u JOIN act_texts t ON t.id = u.text_id
             WHERE u.node_id IS NOT NULL
             ORDER BY u.node_id, t.valid_from NULLS LAST, t.text_key, u.seq) first,
           acts a
     WHERE n.id = first.node_id AND a.id = n.act_id AND {where}"""


class StabilityQueries:
    conn: Conn

    def refresh_node_uids(self, node_ids: Iterable[int]) -> None:
        """Give the listed nodes their uid, where they have none yet."""
        ids = sorted({int(n) for n in node_ids if n is not None})
        if not ids:
            return
        self.conn.execute(
            NODE_UIDS_SQL.format(where="n.uid IS NULL AND n.id = ANY(%s)"), (ids,))

    def remap_snapshot(self, act_id: int, text_type: str, file_name: str | None,
                       archive_kind: str) -> dict[str, Any] | None:
        """The text about to be replaced: its number, key and its units' numbers by path."""
        old = self.conn.execute(
            """SELECT id, text_key FROM act_texts
                WHERE act_id = %s AND text_type = %s AND file_name IS NOT DISTINCT FROM %s
                  AND kind IS DISTINCT FROM %s""",
            (act_id, text_type, file_name, archive_kind)).fetchone()
        if old is None:
            return None
        units = {}
        for row in self.conn.execute(
                """SELECT id, path, row_number() OVER (PARTITION BY path ORDER BY seq) AS nth
                     FROM units WHERE text_id = %s""", (old["id"],)):
            units[(row["path"] or "", row["nth"])] = row["id"]
        return {"text_id": old["id"], "key": old["text_key"], "units": units}

    def remap_record(self, text_id: int, snapshot: dict[str, Any]) -> None:
        """Write `old -> new` for the text and for each unit that kept its path."""
        gone = self.conn.execute(
            "SELECT 1 FROM act_texts WHERE id = %s", (snapshot["text_id"],)).fetchone()
        if gone is not None:
            return                                  # kept under its number (archived)
        now = _rows.now()
        new_key = self.conn.execute(
            "SELECT text_key FROM act_texts WHERE id = %s", (text_id,)).fetchone()[0]
        pairs = [("act_texts", snapshot["text_id"], text_id,
                  "ten_sam_klucz" if snapshot["key"] == new_key else "ta_sama_nazwa_pliku", now)]
        old_units = snapshot["units"]
        for row in self.conn.execute(
                """SELECT id, path, row_number() OVER (PARTITION BY path ORDER BY seq) AS nth
                     FROM units WHERE text_id = %s""", (text_id,)):
            old = old_units.get((row["path"] or "", row["nth"]))
            if old is not None:
                pairs.append(("units", old, row["id"], "ta_sama_sciezka", now))
        for table in ("act_texts", "units"):
            mine = [(old, new) for t, old, new, _m, _n in pairs if t == table]
            if not mine:
                continue
            # The chain is shortened first: what already pointed at a number that is
            # going away now points at its replacement.
            self.conn.executemany(
                "UPDATE id_remap SET new_id = %s WHERE table_name = %s AND new_id = %s",
                [(new, table, old) for old, new in mine])
        self.conn.executemany(
            "INSERT INTO id_remap (table_name, old_id, new_id, method, at) "
            "VALUES (%s, %s, %s, %s, %s)", pairs)

    def id_remap_for(self, table: str, old_id: int):
        """Where a number that no longer exists went, or `None`."""
        return self.conn.execute(
            "SELECT new_id, method, at FROM id_remap WHERE table_name = %s AND old_id = %s "
            "ORDER BY id DESC LIMIT 1", (table, old_id)).fetchone()
