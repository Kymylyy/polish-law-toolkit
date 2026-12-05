"""The tekst-ujednolicony module's card on `/stan`, and the words
`/ujednolicone` puts on what we hold of each act's text and on what the
source last said about it.

The card is offered through the module's descriptor (`Module.material_cards`);
see `material.material_cards` for how the cards are put together.  The two
vocabularies follow the pattern of `states.py`: a table of
``key -> (glyph, label, explanation, tone)`` and the function that picks
from it, so the wording lives next to the condition that produces it.
"""

from __future__ import annotations

from typing import Any, Mapping

from polish_law_toolkit.rows import get as _get
from polish_law_toolkit.web.cards.material import MaterialCard


def cards(a: Mapping[str, Any]) -> list[tuple[int, MaterialCard]]:
    have = _get(a, "unified_text_id")
    parsed_at = _get(a, "unified_parsed_at")
    return [(40, MaterialCard(
        key="ujednolicony", kind="urzedowy", stage="ujednolicony", held=bool(have),
        title="Tekst ujednolicony",
        desc="Aktualny tekst ujednolicony Kancelarii Sejmu — stan „na "
             "dziś”, bez daty obowiązywania.",
        state=(f"✓ {_get(a, 'unified_units') or 0:,} jedn.".replace(",", " ")
               + (f" · {parsed_at[:10]}" if parsed_at else "")
               if have else "nie pobrano"),
        warn=("plik inny niż u źródła — pobrany PDF już nie jest tym, "
              "który udostępnia ELI" if _get(a, "republished_unified") else ""),
        estimate="zwykle 1–3 minuty",
        action_field="ujednolicony",
        action_label="pobierz ponownie" if have else "pobierz",
        open_params=({"wydanie": "ujednolicony"} if have else None),
        open_label="otwórz tekst ujednolicony",
    ))]


#: What we hold of one act's tekst ujednolicony, for `/ujednolicone`.  `tone`
#: is the CSS class, as in `INTERVAL_STATE_LABELS`.
#:
#: The two green-ish states are deliberately two.  "Pobrany" and "zgodny z
#: plikiem u źródła" are not the same claim: the first says we read a file
#: once, the second says somebody has since asked ELI whether that file is
#: still what it serves and got a yes.  Collapsing them would let "nobody has
#: looked" read as reassurance, which is the mistake `remote_checked_at` was
#: added to prevent (see `act_summary.sql`) and the one this whole application
#: keeps refusing to make.
UNIFIED_STATE_LABELS = {
    "brak": ("—", "nie pobrano tekstu ujednoliconego",
            "Nie pobrano tekstu ujednoliconego tego aktu. To nie znaczy, że "
            "go nie ma — tylko że nikt go stąd nie pobrał.", "muted"),
    "inny-niz-u-zrodla": ("⚠", "plik inny niż u źródła",
                         "Pobrany PDF już nie jest tym, który ELI serwuje pod "
                         "tym adresem. Wszystko poniżej — jednostki, kontrole — "
                         "opisuje plik, którego pod tym adresem już nie ma.", "warn"),
    "niekompletny": ("⚠", "niekompletny",
                    "Tej wersji nie udało się zbudować w całości.", "warn"),
    "zgodny": ("✓", "zgodny z plikiem u źródła",
              "Pytano ELI o plik pod tym adresem i jest to ten sam plik, który "
              "odczytaliśmy.", "ok"),
    "pobrany": ("", "pobrany, nie sprawdzano u źródła",
               "Mamy tekst z tego odczytu. Nikt nie pytał źródła, czy plik się "
               "od tamtej pory nie zmienił.", "muted"),
}


#: Where the act's tekst ujednolicony stands against the *source*, as the register
#: last found it - a different question from `UNIFIED_STATE_LABELS`', which is
#: about the file we hold.  "Aktualny" is only ever said of an act whose last
#: look at the source found nothing newer; an act nobody has looked at is
#: "niesprawdzany", not "aktualny".
SOURCE_STATE_LABELS = {
    "niesprawdzany": ("niesprawdzany", "Nikt jeszcze nie pytał źródła, czy tekst się zmienił.", "muted"),
    "aktualny": ("aktualny", "Ostatnie sprawdzenie nie znalazło nic nowszego.", "ok"),
    "czeka": ("nowsza czeka na odczyt", "Źródło udostępnia nowszą wersję, którą pobrano i zarchiwizowano, ale jeszcze nie odczytano.", "warn"),
    "blad": ("błąd sprawdzenia", "Ostatniego sprawdzenia nie udało się dokończyć.", "warn"),
    "brak-u": ("brak U u źródła", "Źródło nie podaje tekstu ujednoliconego tego aktu.", "warn"),
}


def _source_state(row: Mapping[str, Any]) -> dict[str, Any]:
    """Which of `SOURCE_STATE_LABELS` one row of the inventory is in.

    The order is the severity: a failed look says nothing about newer files, so
    it comes before a waiting one, and a waiting one before "aktualny", which
    needs the last look to have found nothing and nothing to be pending.
    """
    outcome = row["last_outcome"]
    if outcome is None:
        key = "niesprawdzany"
    elif outcome == "blad":
        key = "blad"
    elif outcome == "brak-u":
        key = "brak-u"
    elif row["waiting"]:
        key = "czeka"
    else:
        key = "aktualny"
    label, title, tone = SOURCE_STATE_LABELS[key]
    if key == "blad" and row["last_error"]:
        title = row["last_error"]
    return {"key": key, "label": label, "title": title, "tone": tone}


#: The unified-text states that describe nothing we hold, so a job running on
#: the act replaces them outright rather than standing beside them.  The same
#: rule `_NOTHING_YET` states for intervals, and for the same reason: telling
#: a person who has just pressed "pobierz tekst ujednolicony" that we have
#: none would be true of the row and false of the moment.
_NOTHING_HELD = ("brak",)


def _unified_state(row: Mapping[str, Any]) -> dict[str, Any]:
    """Which of `UNIFIED_STATE_LABELS` one act's current text is in.

    `row` is one row of `queries/unified_inventory.sql`; nothing is read that
    the row does not already carry, so this stays a page with one query.

    The order is the definition.  "Inny niż u źródła" is checked before
    "niekompletny" because it disqualifies the other: an incompleteness note
    was recorded against a file that is no longer the file at that address, so
    reporting the note would date the warning to the wrong document.

    A running job rides alongside rather than replacing what is known, exactly
    as `_interval_state` has it - an old reading is still a reading - except
    where there is nothing to stand: see `_NOTHING_HELD`.  And any job on the
    act counts, not only one that fetches this text, because every one of them
    can move the numbers on the row: a re-parse rewrites the checks, a rebuild
    rewrites the units.
    """
    job = ({"run_id": row["running_run_id"], "job": row["running_job"]}
           if row["running_run_id"] else None)
    if row["text_id"] is None:
        key = "brak"
    elif row["republished"]:
        key = "inny-niz-u-zrodla"
    elif row["incomplete"] or not row["units"]:
        key = "niekompletny"
    elif row["remote_sha256"] and row["remote_sha256"] == row["sha256"]:
        key = "zgodny"
    else:
        key = "pobrany"
    icon, label, title, tone = UNIFIED_STATE_LABELS[key]
    if key == "niekompletny" and row["incomplete_note"]:
        title = row["incomplete_note"]
    elif key == "niekompletny":
        # `incomplete` unset and no units is the other way into this state,
        # and it is a different sentence: the file parsed, and yielded
        # nothing.  Saying "nie udało się zbudować" over it would describe a
        # failure that was never recorded.
        title = ("Plik jest, ale nie odczytano z niego ani jednej jednostki "
                 "redakcyjnej.")
    elif key == "zgodny" and row["remote_checked_at"]:
        title = f"{title} Sprawdzano {row['remote_checked_at'][:16].replace('T', ' ')}."
    if job is not None and key in _NOTHING_HELD:
        return {"key": key, "icon": "", "tone": "derived", "job": job,
                "label": "trwa zadanie",
                "title": "Coś w tle właśnie pracuje przy tym akcie."}
    return {"key": key, "icon": icon, "label": label, "title": title,
            "tone": tone, "job": job}
