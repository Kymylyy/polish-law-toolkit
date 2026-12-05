"""What the tekst-ujednolicony module finds missing from an act.

Two gaps, both answered by fetching the act's own text again: there is none,
or the ELI record was edited after the day we read it.  Offered through the
module's descriptor (`Module.completeness`) for `completeness.assess`.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Mapping

from polish_law_toolkit.completeness import Findings, Gap, has_base, record_moved
from polish_law_toolkit.rows import get as _get


def assess(row: Mapping[str, Any], today: date | None = None) -> Findings:
    gaps: list[tuple[int, Gap]] = []
    if has_base(row) and not _get(row, "unified_text_id"):
        gaps.append((10, Gap(
            key="ujednolicony", label="brak tekstu ujednoliconego",
            detail="Nie pobrano tekstu ujednoliconego, więc „stan na "
                   "dziś” pokazujemy według najnowszej wersji z datą — "
                   "może być nieaktualna.",
            severity="uwaga", action_field="ujednolicony",
            action_label="pobierz tekst ujednolicony")))

    # Reported whatever state the reconciliation is in - it is a fact we hold
    # either way - and the absence of one is never rendered anywhere as "nic
    # się nie zmieniło": `change_date` is only as fresh as the last
    # reconciliation, so its silence means nothing on a stale act.
    changed_on = record_moved(row)
    if changed_on:
        gaps.append((110, Gap(
            key="zmieniony",
            label=f"rekord ELI zmieniony {changed_on.isoformat()}",
            detail="Sejm zmienił opis tego aktu już po dniu, w którym "
                   "pobraliśmy jego bieżący tekst — więc „stan na dziś” może "
                   "nie być stanem na dziś. Wpis nie mówi, co się zmieniło; "
                   "mówi, że tekst warto pobrać ponownie.",
            severity="nieaktualne", action_field="ujednolicony",
            action_label="pobierz tekst ujednolicony ponownie")))
    return Findings(gaps=tuple(gaps))
