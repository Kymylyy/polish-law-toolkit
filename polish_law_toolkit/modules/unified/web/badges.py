"""The counters beside the pill of the tekst-ujednolicony area."""

from __future__ import annotations


def badges(status: dict) -> list[tuple[str, str]]:
    """What waits in this area, from the page's status strip: texts fetched
    and not yet read, and a schedule of checks at the source that has fallen behind."""
    state = status.get("unified") if status else None
    found: list[tuple[str, str]] = []
    if state and state.get("pending"):
        found.append((str(state["pending"]), "Pobrane wersje czekające na odczyt"))
    if state and state.get("late"):
        found.append(("!", f"Harmonogram sprawdzania u źródła zalega o {state.get('lag_hours')} h"))
    return found
