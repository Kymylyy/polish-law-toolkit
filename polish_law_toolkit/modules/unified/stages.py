"""Where each act's tekst ujednolicony stands, in the steps every module reports in (`polish_law_toolkit.stages`)."""

from __future__ import annotations

from polish_law_toolkit.stages import DONE, ERROR, NA, TODO, Stage


def ids(db) -> list:
    """Every text of this kind, for the module's page to count at each step."""
    return [int(r[0]) for r in db.conn.execute("SELECT id FROM acts").fetchall()]


def flows(db, act_ids: list[int]) -> dict[int, list[Stage]]:
    pubs = {int(r["act_id"]): r for r in db.conn.execute(
        "SELECT act_id, COUNT(*) AS n, COUNT(text_id) AS read, "
        "COUNT(read_error) FILTER (WHERE text_id IS NULL) AS failed "
        "FROM unified_publications WHERE act_id = ANY(%s) GROUP BY act_id", (act_ids,)).fetchall()}
    checks = {int(r["act_id"]): r for r in db.conn.execute(
        "SELECT DISTINCT ON (act_id) act_id, outcome, checked_at FROM unified_checks "
        "WHERE act_id = ANY(%s) ORDER BY act_id, checked_at DESC", (act_ids,)).fetchall()}
    out: dict[int, list[Stage]] = {}
    for i in act_ids:
        pub, chk = pubs.get(i), checks.get(i)
        stages = [Stage("znany", DONE, "akt w bazie")]
        if pub is None:
            stages.append(Stage("pobrany", TODO, "", "Sprawdzanie u źródła pobierze PDF tekstu ujednoliconego."))
            out[i] = stages
            continue
        stages.append(Stage("pobrany", DONE, f"{pub['n']} wersji PDF"))
        if pub["failed"]:
            stages.append(Stage("odczytany", ERROR, "odczyt PDF nie powiódł się"))
        elif pub["read"]:
            stages.append(Stage("odczytany", DONE, "podzielony na jednostki"))
        else:
            stages.append(Stage("odczytany", TODO, "", "Pobrany PDF czeka na odczyt."))
        if chk is None:
            stages.append(Stage("sprawdzony", TODO, "", "Sprawdzanie u źródła porówna tekst z aktualnym PDF."))
        elif chk["outcome"] == "blad":
            stages.append(Stage("sprawdzony", ERROR, "ostatnie sprawdzenie u źródła nie powiodło się"))
        else:
            stages.append(Stage("sprawdzony", DONE, "sprawdzony u źródła"))
        out[i] = stages
    return out
