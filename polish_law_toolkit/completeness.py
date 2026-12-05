"""What an act is missing, in one place.

The application is an importer *and* the tool a person verifies the import
with, and both halves depend on the same question: what does this act consist
of, and how much of it do we actually hold?  That question was being answered
in four places at once - a hundred and sixty lines of SQL in
``Database.list_acts``, a card builder in ``web.app``, a helper counting
the publications it lists, and arithmetic in a Jinja template - and only ever
*shown* on two pages.  So a reader could open an act three publications out of
date and see nothing to say so.

This module is the single answer, computed from one row of
``Database.act_summary``.  It is a pure function over a mapping: no database,
no network, so the page that shows a gap and the page that offers to fill it
cannot disagree about whether there is one.

Three severities, and the distinction between the first two is the point:

``brak``
    Something is missing that makes an answer *wrong* rather than merely
    thinner.  No base version at all, a published text we do not hold, a
    version that could not be built completely.  These are the ones a reader
    has to be stopped by.

``nieaktualne``
    We do not know whether anything is missing, because nothing has been
    reconciled against the API - or the reconciliation is old, or what it last
    brought back already says the ELI record moved after the day we read the
    text.  Not the same as "complete", and emphatically not the same as
    ``brak``: on the day this ships every act is in this state, and painting
    them all red would teach the reader to ignore the colour before it ever
    meant anything.

One thing this module will not do, anywhere: say that an act is up to date.
``change_date`` is only as fresh as the last reconciliation, and the digest
comparison has been made only on the files somebody pointed ``verify
--refresh`` at.  A finding here is a fact; the *absence* of one is never a
claim, and no label or detail below may be phrased as though it were.

``uwaga``
    Work outstanding rather than material missing: whatever a module has
    left for a person to settle, differences nobody has approved.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Mapping

from .rows import as_date, get as _get
from .words import plural

#: How long a reconciliation with the ELI API stays fresh.  The Sejm announces
#: a consolidated text a handful of times a year per act, so a week is well
#: inside the resolution of the thing being watched - long enough that the
#: notice is not permanent furniture, short enough to catch a new publication
#: before somebody reads the act as though it were current.
STALE_AFTER_DAYS = 7

#: And before running every stage, as the "Pobierz wszystko" card does.
CONFIRM_EVERYTHING = ("Uruchomić wszystkie etapy? Dla dużych ustaw to godziny "
                      "pracy w tle. Postęp widać na stronie importu.")

#: The order gaps are shown in: what is missing first, then what is unchecked,
#: then what is merely outstanding.
_SEVERITY_ORDER = {"brak": 0, "nieaktualne": 1, "uwaga": 2}

#: The gaps that are about whether what we hold is still *current*, as against
#: whether it is *complete*.  The act list's last column answers one question -
#: "should this be fetched again?" - and that question is a subset of `gaps`,
#: not a second computation of it.  Put the arithmetic in the template and the
#: list and the act's own pages start disagreeing about the same act, which is
#: the thing this module exists to prevent.
REFRESH_KEYS = frozenset({"eli", "zmieniony", "wznowiony"})


@dataclass(frozen=True, slots=True)
class Gap:
    """One thing this act has not got, and what filling it would take."""

    key: str
    label: str
    #: What is wrong *because* of it - not a restatement of the label.  A
    #: reader deciding whether to care needs the consequence, not the noun.
    detail: str
    severity: str
    #: The field to post to ``/act/.../aktualizuj`` to fill it, where there is
    #: one.  Empty for a gap nothing on that endpoint can close.
    action_field: str = ""
    action_value: str = "1"
    action_label: str = ""
    #: Further form fields the action needs, beyond `action_field`: where a
    #: plain run would skip what is already on file and so do nothing at all -
    #: and a button that does nothing is worse than no button.
    action_extra: tuple[tuple[str, str], ...] = ()
    #: What to ask before the action runs, where it deletes something or runs
    #: for hours.  The strip on every act page offers the first gap's button,
    #: and that button used to rebuild what a module had built, or start the
    #: whole import, on one click - while the very same action on `/stan`'s
    #: cards asked first.  Carried on the gap so both places ask the same.
    confirm: str = ""


@dataclass(frozen=True, slots=True)
class Segment:
    """One artefact's state, for the front page's readiness bar."""

    key: str
    label: str
    state: str          # ok | warn | empty
    detail: str


@dataclass(frozen=True, slots=True)
class Completeness:
    gaps: tuple[Gap, ...]
    segments: tuple[Segment, ...]
    checked_at: str | None
    stale: bool

    @property
    def complete(self) -> bool:
        return not self.gaps

    @property
    def blocking(self) -> tuple[Gap, ...]:
        """The gaps that make an answer wrong rather than thin."""
        return tuple(g for g in self.gaps if g.severity == "brak")

    @property
    def missing_documents(self) -> int:
        """How many documents the API names that we have not fetched."""
        return self._documents

    _documents: int = 0
    #: When any of this act's files was last compared against what the source
    #: is serving, or `None` where none ever was.  Not a gap: a warning on
    #: every act in the database is furniture.  Carried as a fact so the one
    #: place that asks about freshness can say "nie sprawdzano" out loud
    #: instead of leaving silence to be read as a clean bill.
    remote_checked_at: str | None = None

    @property
    def refresh_gaps(self) -> tuple[Gap, ...]:
        """The gaps that say this act should be fetched from ELI again."""
        return tuple(g for g in self.gaps if g.key in REFRESH_KEYS)

    @property
    def needs_refresh(self) -> bool:
        return bool(self.refresh_gaps)

    @property
    def worst(self) -> str:
        """The strongest severity present, for a one-word summary."""
        for level in ("brak", "nieaktualne", "uwaga"):
            if any(g.severity == level for g in self.gaps):
                return level
        return "ok"


def count(row: Mapping[str, Any], key: str) -> int:
    """A figure of the summary row, 0 where the row does not carry it - the
    column belongs to a module that is not here, or the row predates it."""
    try:
        value = row[key]
    except (KeyError, IndexError):
        return 0
    return int(value or 0)


_int = count


def is_stale(checked_at: str | None, today: date | None = None) -> bool:
    """Whether a reconciliation is old enough to stop standing for anything.

    A stamp we cannot read counts as no stamp at all, which `as_date` does not
    say on its own: it answers "what day is this" and returns `None` for both
    "never" and "unreadable", while the only safe reading of either here is
    that nobody has looked.
    """
    when = as_date(checked_at)
    if when is None:
        return True
    reference = today or datetime.now(timezone.utc).date()
    return (reference - when).days > STALE_AFTER_DAYS


def has_base(row: Mapping[str, Any]) -> bool:
    """Whether the act has any text at all a change could be applied to."""
    return bool(_get(row, "unified_text_id") or _get(row, "original_text_id")
                or count(row, "official_have"))


def record_moved(row: Mapping[str, Any]) -> date | None:
    """The day the ELI record was edited, where that is after our own text.

    `change_date` is the API's own note of when *it* last edited this act's
    entry - explicitly not a legal date, which `versions.build` refuses it as
    and rightly.  It is, however, a perfectly good statement about *our*
    freshness: if the entry was edited after the day we read the act's
    current text, what we hold is behind something, even though the field
    does not say what.

    Compared on the day alone (see `rows.as_date`) and strictly.  An edit on
    the same day as our fetch is almost always the publication we have just
    downloaded, so reporting it would make this fire after every successful
    import - which is how a signal becomes furniture.
    """
    changed_on = as_date(_get(row, "change_date"))
    anchor = (as_date(_get(row, "unified_parsed_at"))
              or as_date(_get(row, "latest_parsed_at")))
    return changed_on if changed_on and anchor and changed_on > anchor else None


@dataclass(frozen=True, slots=True)
class Findings:
    """What one part of the application finds missing from an act.

    The core finds what is about the core's own tables; a module finds what
    is about its own (`Module.completeness`), and `assess` puts the lot
    together.  The numbers beside each gap and segment are where it stands
    among everybody's - the order a reader has always seen them in, which
    an arrangement by module would otherwise scramble.
    """

    gaps: tuple[tuple[int, Gap], ...] = ()
    segments: tuple[tuple[int, Segment], ...] = ()
    #: Documents the source names that we have not fetched.
    documents: int = 0
    #: When the act was last reconciled with the source, by whichever part
    #: reconciles it - `None` where nothing here does.
    checked_at: str | None = None
    stale: bool = False


def _core(row: Mapping[str, Any]) -> Findings:
    """The gaps about the text itself and its checks."""
    gaps: list[tuple[int, Gap]] = []
    if not has_base(row):
        gaps.append((0, Gap(
            key="tekst", label="brak tekstu aktu",
            detail="Nie ma żadnego tekstu podstawowego, więc nie da się ani "
                   "przeczytać aktu, ani zastosować do niego żadnej zmiany.",
            severity="brak", action_field="wszystko",
            action_label="pobierz wszystko",
            confirm=CONFIRM_EVERYTHING)))

    if not count(row, "checks_total"):
        gaps.append((90, Gap(
            key="kontrola", label="nie sprawdzono importu",
            detail="Nie ma zapisanego wyniku kontroli — co nie znaczy, że import "
                   "jest poprawny, tylko że nikt tego nie sprawdzał.",
            severity="uwaga", action_field="", action_label="")))
    elif count(row, "checks_failed") or count(row, "diffs_pending"):
        gaps.append((90, Gap(
            key="kontrola",
            label=(plural(count(row, "checks_failed"), "kontrola z uwagami",
                          "kontrole z uwagami", "kontroli z uwagami")
                   if count(row, "checks_failed") else
                   plural(count(row, "diffs_pending"), "różnica do przejrzenia",
                          "różnice do przejrzenia", "różnic do przejrzenia")),
            detail=("Kontrole odczytu, które zgłosiły problem, a których nikt "
                    "jeszcze nie przejrzał."
                    if count(row, "checks_failed") else
                    "Różnice wobec PDF-u, których nikt jeszcze nie zatwierdził."),
            severity="uwaga", action_field="", action_label="")))

    # Unlike everything else here this is not an inference but a measured
    # mismatch: the bytes we read are not the bytes the source serves now.
    # `brak`, therefore - every check and every difference stored against such
    # a text describes a file that has been withdrawn.
    republished = count(row, "texts_republished")
    if republished:
        # Which button closes it differs by what the file is: the tekst
        # ujednolicony is re-fetched by the `ujednolicony` job, any other text
        # by its module's own, which says so with a gap under this key
        # (`assess` takes the module's over the core's).
        only_unified = republished == count(row, "republished_unified")
        gaps.append((100, Gap(
            key="wznowiony",
            label=plural(republished, "plik inny niż u źródła",
                         "pliki inne niż u źródła",
                         "plików innych niż u źródła"),
            detail="Kancelaria opublikowała je ponownie: to, co mamy, nie "
                   "jest już tym, co udostępnia ELI. Cytaty, kontrole i "
                   "różnice na tych stronach opisują plik wycofany.",
            severity="brak",
            action_field="ujednolicony" if only_unified else "",
            action_label="pobierz plik ponownie" if only_unified else "")))

    def state(ok: bool, some: bool) -> str:
        return "ok" if ok else ("warn" if some else "empty")

    has_text = bool(_get(row, "unified_text_id") or _get(row, "original_text_id"))
    checks_total = count(row, "checks_total")
    checks_failed = count(row, "checks_failed")
    diffs_pending = count(row, "diffs_pending")
    segments = (
        (0, Segment("tekst", "Tekst", state(has_text, has_text),
                    "pobrany" if has_text else "nie pobrano")),
        # A file the source has withdrawn takes this out of the green whatever
        # the checks say: an import verified against a PDF nobody serves any
        # more has been verified against the wrong document.
        (40, Segment("kontrola", "Kontrola",
                     state(bool(checks_total) and not checks_failed
                           and not diffs_pending and not republished,
                           bool(checks_total)),
                     ("nie sprawdzono" if not checks_total else
                      (plural(checks_failed, "kontrola nieudana",
                              "kontrole nieudane", "kontroli nieudanych")
                       if checks_failed else
                       (plural(diffs_pending, "różnica do przeglądu",
                               "różnice do przeglądu", "różnic do przeglądu")
                        if diffs_pending else "zaliczona")))
                     + (" · plik zmieniony u źródła" if republished else ""))),
    )
    return Findings(gaps=tuple(gaps), segments=segments)


def assess(row: Mapping[str, Any], today: date | None = None) -> Completeness:
    """What is missing from one act, from a row of ``Database.act_summary``.

    The core's findings and every module's (`Module.completeness`), in the
    order each says it stands in, then by severity.
    """
    from . import modules

    found = [_core(row)] + [contribute(row, today)
                            for contribute in modules.loaded("completeness")]
    # A module's gap under a key the core already used replaces it: the core
    # says what is wrong, the module that owns the texts knows the button.
    by_key: dict[str, tuple[int, Gap]] = {}
    for pair in (pair for f in found for pair in f.gaps):
        by_key[pair[1].key] = pair
    gaps = [gap for _order, gap in sorted(by_key.values(), key=lambda pair: pair[0])]
    gaps.sort(key=lambda g: _SEVERITY_ORDER.get(g.severity, 9))
    segments = tuple(segment for _order, segment in sorted(
        (pair for f in found for pair in f.segments), key=lambda pair: pair[0]))
    return Completeness(
        gaps=tuple(gaps),
        segments=segments,
        checked_at=next((f.checked_at for f in found if f.checked_at), None),
        stale=any(f.stale for f in found),
        _documents=sum(f.documents for f in found),
        remote_checked_at=_get(row, "remote_checked_at"),
    )


def held_of(have: int, expected: int, checked_at: str | None,
             forms: tuple[str, str, str], of_forms: tuple[str, str], *,
             none: str) -> str:
    """"3 z 5 tekstów" - where the 5 is a figure worth printing.

    `expected` is the API relation, stored when a text is imported, and stays
    0 on an act nobody has compared with ELI.  Set against what we hold it
    read "3 z 0 tekstów" - a count of our own files over a number
    nobody looked up, printed as though it were one.  So: the fraction only
    where `expected` is known and not smaller than what we hold; the bare
    count otherwise, saying that ELI was not asked where it was not.  `none`
    is what an act holding nothing and expecting nothing is said to have.
    """
    if expected and expected >= have:
        return f"{have} z {expected} {of_forms[0] if expected == 1 else of_forms[1]}"
    if not have:
        return none
    held = plural(have, *forms)
    return held if checked_at else f"{held} · liczby w ELI nie sprawdzono"
