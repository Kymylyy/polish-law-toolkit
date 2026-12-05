"""The check on what a person corrected in this file, and whether it holds.

Three states, and only one of them is quiet - which is why this is a check and
not a counter.  Not to be confused with `polish_law_toolkit.corrections`, which is where
a correction is applied; this only asks after it.
"""

from __future__ import annotations

from typing import Any, Mapping

from ..kinds import has_file
from ..words import plural
from .labels import CHECK_LABELS
from .model import Check


def verify_corrections(db, act_id: int, text: Mapping[str, Any] | None) -> list[Check]:
    """What a person corrected in this file, and whether it still holds.

    Three states, and only one of them is quiet.  A correction that applies and
    has been carried into the stored text is settled.  One that is recorded but
    not yet applied means the text on the page is not the text somebody agreed
    to, and one that lapsed means their work stopped working - both are
    findings, and a check that passed over either would be saying "nothing to
    see" about the one queue nobody else is watching.

    Modelled on `_reattached`, and for the same reason: a repair is a reading,
    not a fact, so it is not allowed to pass silently.
    """
    # A version nobody printed has no file to have been read wrongly, and no
    # source lines to move anything between - the editor is not offered on one
    # and nothing can be anchored to it.  Recorded inapplicable rather than
    # passing silently, for the same reason the PDF checks and both identity
    # checks are.  A correction to the official text it was built from reaches
    # it anyway, through `derive`.
    # `has_file`, not `file_name`: a version a module built is given one
    # (`derived-DU-2026-779-2026-06-16`) so that it has a natural key like any
    # other, and it names no file on disk.
    if text is None or not has_file(text) or not text["file_name"]:
        return [Check(name="corrections", label=CHECK_LABELS["corrections"],
                      passed=True, applicable=False,
                      detail="ta wersja nie ma własnego pliku do poprawiania")]
    from ..db.corrections import scope_key_of

    rows = db.corrections_in_force(act_id, "text", scope_key_of(text))
    lapsed = [r for r in rows if r["lapsed"]]
    waiting = [r for r in rows if not r["lapsed"] and not r["applied_at"]]
    if not rows:
        detail = "brak"
    elif not lapsed and not waiting:
        # The same words the "Poprawki" queue uses for the same three states,
        # so a correction is not "wygasła" here and "przestała pasować" there.
        detail = ("1 poprawka, naniesiona na tekst" if len(rows) == 1 else
                  f"{plural(len(rows), 'poprawka', 'poprawki', 'poprawek')}, "
                  "wszystkie naniesione na tekst")
    else:
        said = []
        if lapsed:
            said.append(f"{plural(len(lapsed), 'przestała', 'przestały', 'przestało')} "
                        "pasować do pliku: " +
                        "; ".join(r["lapsed"] for r in lapsed[:2]))
        if waiting:
            said.append(f"{plural(len(waiting), 'czeka', 'czekają', 'czeka')} "
                        "na przebudowę tekstu")
        detail = (f"{plural(len(rows), 'poprawka', 'poprawki', 'poprawek')} — "
                  + "; ".join(said))
    return [Check(
        name="corrections",
        label=CHECK_LABELS["corrections"],
        passed=not lapsed and not waiting,
        value=float(len(lapsed) + len(waiting)),
        detail=detail,
    )]
