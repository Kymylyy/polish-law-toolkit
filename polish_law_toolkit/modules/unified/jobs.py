"""The sweep: look at every act's tekst ujednolicony, then read what is new.

One function, `sweep`, which the background job, the terminal command and the
schedule all run, so that none of them has a version of the loop that drifts.
Checking and reading are separate passes on purpose: the check is a download
and a digest, cheap enough to finish for the whole library, while a read is a
parse that can take minutes and needs memory the machine does not always have.
A publication that could not be read yet stays registered, with its file in
the archive, and the next sweep takes it up.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

from polish_law_toolkit import PARSER_VERSION, modules
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.eli_client import EliClient
from polish_law_toolkit.graph import import_act
from polish_law_toolkit.ids import eli_citation, parse_act_id
from polish_law_toolkit.jobs import runner
from polish_law_toolkit.jobs.runner import _act_id, _variant_stats
from polish_law_toolkit.kinds import UNIFIED_TEXT_TYPE
from polish_law_toolkit.memwatch import Brake, MemoryExhausted
from polish_law_toolkit.reprocess import reprocess_act
from polish_law_toolkit.modules.unified import check, read, registry

#: Between two acts, out of courtesy to the API: a sweep is a couple of
#: hundred downloads, and nobody asked it to finish in a minute.
PAUSE_S = 1.0


@dataclass
class SweepReport:
    checked: int = 0
    unchanged: int = 0
    new: int = 0
    returned: int = 0
    no_unified: int = 0
    read: int = 0
    deferred: int = 0
    failed: list[str] = field(default_factory=list)
    read_failed: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failed

    def stats(self) -> dict:
        return {
            "aktów sprawdzonych": self.checked,
            "bez zmian": self.unchanged,
            "nowych wersji": self.new,
            "powrotów do starszej": self.returned,
            "bez tekstu ujednoliconego u źródła": self.no_unified,
            "odczytanych": self.read,
            "odłożonych (brak pamięci)": self.deferred,
            "błędów": len(self.failed),
            **({"nieudane": self.failed} if self.failed else {}),
            **({"nieodczytane": self.read_failed} if self.read_failed else {}),
        }


def sweep(
    db: Database, client: EliClient, settings: Settings, references: Sequence[str] = (),
    *, run_id: int | None = None, read_new: bool = True, brake: Brake | None = None,
    pause: float = PAUSE_S, on_progress: Callable[[str], None] | None = None,
) -> SweepReport:
    """Check the acts named - every imported act when none is - and read what is new."""
    report = SweepReport()
    acts = _acts(db, references)
    for index, act in enumerate(acts, start=1):
        if on_progress:
            on_progress(f"{eli_citation(act['eli'])} ({index} z {len(acts)})")
        if index > 1 and pause:
            time.sleep(pause)
        outcome = check.check_act(db, client, act, settings, run_id)
        report.checked += 1
        if outcome.outcome == check.FAILED:
            report.failed.append(f"{outcome.eli}: {outcome.error}")
        elif outcome.outcome == check.NO_UNIFIED:
            report.no_unified += 1
        elif outcome.outcome == registry.UNCHANGED:
            report.unchanged += 1
        elif outcome.outcome == registry.NEW:
            report.new += 1
        elif outcome.outcome == registry.RETURNED:
            report.returned += 1
    if read_new:
        read_pending(db, client, settings, [a["id"] for a in acts], report,
                     brake=brake, on_progress=on_progress)
    return report


def read_pending(
    db: Database, client: EliClient, settings: Settings, act_ids: Sequence[int] | None,
    report: SweepReport, *, brake: Brake | None = None,
    on_progress: Callable[[str], None] | None = None,
) -> SweepReport:
    """Read the publications still waiting, as far as memory allows.

    The brake is consulted before each read.  When it gives up - the machine
    stayed short of memory for a minute - the rest are left waiting rather
    than failing: nothing is lost, the archive holds every file, and the next
    sweep starts from here.
    """
    brake = brake or Brake()
    waiting = db.pending_unified_reads(act_ids)
    for index, publication in enumerate(waiting, start=1):
        if on_progress:
            on_progress(f"odczyt {index}/{len(waiting)} — {publication['eli']} "
                        f"wersja {publication['ordinal']}")
        try:
            brake.checkpoint()
        except MemoryExhausted:
            report.deferred += len(waiting) - index + 1
            break
        try:
            text_id = read.read_publication(db, client, settings, publication)
        except Exception as exc:                      # noqa: BLE001 - this one's, not the rest's
            db.conn.rollback()
            db.link_unified_publication(int(publication["id"]), None,
                                        error=f"{type(exc).__name__}: {exc}")
            db.conn.commit()
            text_id = None
        if text_id is None:
            report.read_failed.append(f"{publication['eli']} wersja {publication['ordinal']}")
        else:
            report.read += 1
    return report


def _acts(db: Database, references: Sequence[str]) -> list:
    if not references:
        # The favorites first: a sweep that is stopped, or runs out of
        # memory, half way should have looked at the acts somebody
        # asked to be kept current before the rest.  `sorted` is stable, so
        # each group keeps `list_acts` order.
        favorites = db.unified_favorite_set()
        acts = [db.get_act(row["eli"]) for row in db.list_acts()]
        return sorted(acts, key=lambda act: act["eli"] not in favorites)
    acts = []
    for reference in references:
        act = db.get_act(parse_act_id(reference).eli)
        if act is None:
            raise LookupError(f"Nie ma w bazie aktu {reference}. Najpierw go zaimportuj.")
        acts.append(act)
    return acts


def check_body(settings: Settings, run_id: int, references: str | Sequence[str] = (), *,
               read_new: bool = True, variant: str | None = None):
    """The background job: `sprawdz_ujednolicone` and `sprawdz_ujednolicony`."""
    refs = [references] if isinstance(references, str) and references else list(references or ())

    def body(db: Database, client: EliClient) -> None:
        report = sweep(db, client, settings, refs, run_id=run_id, read_new=read_new,
                       on_progress=lambda note: db.update_run_progress(run_id, note))
        # `error` if any act would not answer: an act still unchecked is not an
        # `ok`, the same rule `sync_body` holds itself to.
        db.finish_run(
            run_id, "ok" if report.ok else "error",
            act_id=_only(db, refs),
            error="; ".join(report.failed) or None,
            stats={**_variant_stats(variant), **report.stats()})

    return body


def read_body(settings: Settings, run_id: int, references: str | Sequence[str] = (), *,
              variant: str | None = None):
    """The background job `odczytaj_ujednolicone`: only the waiting readings."""
    refs = [references] if isinstance(references, str) and references else list(references or ())

    def body(db: Database, client: EliClient) -> None:
        act_ids = [a["id"] for a in _acts(db, refs)] if refs else None
        report = read_pending(db, client, settings, act_ids, SweepReport(),
                              on_progress=lambda note: db.update_run_progress(run_id, note))
        db.finish_run(
            run_id, "error" if report.read_failed and not report.read else "ok",
            act_id=_only(db, refs),
            stats={**_variant_stats(variant), **report.stats()})

    return body


def _only(db: Database, refs: Sequence[str]) -> int | None:
    return _act_id(db, refs[0]) if len(refs) == 1 else None


#: What a whole-library run holds as its `import_runs.target`.  Two runs may
#: not hold one target at once (`idx_runs_one_per_target`), which is what keeps
#: three servers on one database - and the scheduler in each - from sweeping
#: the library three times over.
LIBRARY_TARGET = "sprawdzenie tekstów ujednoliconych"
READ_TARGET = "odczyt tekstów ujednoliconych"
#: A check of several named acts.  Not the library's target and not recorded
#: as the library's job: the scheduler reads "the last finished
#: `sprawdz_ujednolicone`" as a pass over everything, so `ujednolicone sprawdz
#: A B` filed under it would silence the next scheduled sweep for the whole
#: interval and hold `LIBRARY_TARGET` while it ran.
SELECTED_TARGET = "sprawdzenie wybranych tekstów ujednoliconych"
#: The target of a fetch of the texts a list from another machine named.  One
#: claim for the whole batch rather than one per act: it is a loop, run under
#: the queue like a sweep, and a second click must find the first.
FETCH_TARGET = "pobranie tekstów ujednoliconych z listy"


def claim(db: Database, references: Sequence[str] = (), *, reading: bool = False):
    """Claim the run for a check (or a reading) of these acts, or learn who has it.

    One act is claimed under its own address, so it can be checked while the
    library is not, and the library under a fixed name.  The result is the
    `RunClaim` of `Database.claim_run`: `started` false means somebody else
    holds the target and `run_id` is theirs.
    """
    if len(references) == 1:
        eli = parse_act_id(references[0]).eli
        job = "odczytaj_ujednolicone" if reading else "sprawdz_ujednolicony"
        stored = db.get_act(eli)
        return db.claim_run(eli, eli, "U", target=eli, kind="update", job=job,
                            act_id=int(stored["id"]) if stored else None)
    if len(references) > 1 and not reading:
        return db.claim_run(SELECTED_TARGET, None, "U", target=SELECTED_TARGET,
                            kind="update", job="sprawdz_ujednolicony")
    target = READ_TARGET if reading else LIBRARY_TARGET
    job = "odczytaj_ujednolicone" if reading else "sprawdz_ujednolicone"
    return db.claim_run(target, None, "U", target=target, kind="update", job=job)


def start_check_job(settings: Settings, run_id: int, references: Sequence[str] = (), *,
                    read_new: bool = True, priority: int | None = None) -> None:
    """Queue a check of the given acts, or of the whole library when none are named.

    Unless the caller says otherwise a check of named acts is an ordinary job
    and a hand-started sweep of the library is `LOW`: it is the long one and the
    one that can wait for somebody's click on a single act.  The schedule asks
    for `HIGH` (`schedule.tick`), because a sweep that keeps slipping behind
    other work is how the library goes stale.
    """
    from polish_law_toolkit.jobs import runner

    if priority is None:
        priority = runner.NORMAL if references else runner.LOW
    name = "sprawdz_ujednolicony" if len(references) == 1 else "sprawdz_ujednolicone"
    runner.start(settings, run_id, name, list(references), {"read_new": read_new},
                 priority=priority)


def start_read_job(settings: Settings, run_id: int, references: Sequence[str] = ()) -> None:
    from polish_law_toolkit.jobs import runner

    runner.start(settings, run_id, "odczytaj_ujednolicone", list(references), {})


#: The target of a re-reading of the held texts with today's parser.  Its own
#: rather than `READ_TARGET`'s: that one reads publications still waiting, this
#: one rebuilds texts already read, and neither should be reported as the other.
REPARSE_TARGET = "ponowny odczyt tekstów ujednoliconych"
#: The scopes of that re-reading, as the form posts them.
REPARSE_SCOPES = ("ulubione", "wszystkie")
#: The per-version stages `przetworz_tekst` redoes: read the PDF, pair its
#: provisions with the version before it, ask the checks again.  Nothing else
#: about the act is touched, so the module's own stages stay out of it.
REPARSE_STAGES = ("tekst", "tozsamosc", "kontrola")


@dataclass
class ReparseReport:
    reread: int = 0
    current: int = 0
    no_text: int = 0
    deferred: int = 0
    failed: list[str] = field(default_factory=list)

    def stats(self) -> dict:
        return {
            "odczytanych ponownie": self.reread,
            "już aktualnych (pominiętych)": self.current,
            "bez tekstu ujednoliconego": self.no_text,
            "odłożonych (brak pamięci)": self.deferred,
            "błędów": len(self.failed),
            **({"nieudane": self.failed} if self.failed else {}),
        }


def reparse_candidates(db: Database, scope: str, only: Sequence[str] | None = None) -> tuple[list, int, int]:
    """The acts whose own tekst ujednolicony was read by another parser than today's.

    Returns `(stale, current, without_text)`: the `(act, text)` pairs to read
    again, favorites first, and how many acts were passed over because their
    text already carries `PARSER_VERSION` or because they hold none.  A text
    with no stamp at all counts as stale - an artefact we cannot vouch for is
    one a re-read is right to replace (`reprocess.stale_stages` holds to the
    same rule).  Asking at all is what spares the second click: an act read by
    today's parser is not read again, however many times the button is pressed.
    """
    if scope not in REPARSE_SCOPES:
        raise ValueError(f"Nieznany zakres: {scope!r}")
    favorites = db.unified_favorite_set()
    acts = [db.get_act(row["eli"]) for row in db.list_acts()]
    if only is not None:
        # The acts a person ticked on the list: the same rule (only texts of another parser's
        # making are read), narrowed to them.
        wanted = set(only)
        acts = [act for act in acts if act["eli"] in wanted]
    if scope == "ulubione":
        acts = [act for act in acts if act["eli"] in favorites]
    acts.sort(key=lambda act: act["eli"] not in favorites)
    stale, current, without_text = [], 0, 0
    for act in acts:
        text = db.unified_text(act["id"])
        if text is None:
            without_text += 1
        elif text["parser_version"] == PARSER_VERSION:
            current += 1
        else:
            stale.append((act, text))
    return stale, current, without_text


def reparse(db: Database, client: EliClient, scope: str, *,
            only: Sequence[str] | None = None,
            brake: Brake | None = None,
            on_progress: Callable[[str], None] | None = None,
            on_stats: Callable[[dict], None] | None = None) -> ReparseReport:
    """Read the held tekst ujednolicony again, act by act, for those read by an older parser.

    Reads the stored PDF - nothing is downloaded - and commits after each act,
    so a run stopped halfway has finished the acts it finished.  The brake is
    consulted before every act, as in `read_pending`: when the machine stays
    short of memory the rest are left for a later click, not failed.
    """
    brake = brake or Brake()
    stale, current, without_text = reparse_candidates(db, scope, only)
    report = ReparseReport(current=current, no_text=without_text)
    for index, (act, text) in enumerate(stale, start=1):
        if on_progress:
            on_progress(f"{eli_citation(act['eli'])} ({index} z {len(stale)})")
        try:
            brake.checkpoint()
        except MemoryExhausted:
            report.deferred += len(stale) - index + 1
            break
        try:
            result = reprocess_act(db, client, int(act["id"]), stages=REPARSE_STAGES,
                                   only_text_id=int(text["id"]))
            db.conn.commit()
            problem = result.error or ("; ".join(
                f"{s.name}: {s.note}" for s in result.stages if s.status == "error"))
        except Exception as exc:                      # noqa: BLE001 - this act's, not the rest's
            db.conn.rollback()
            problem = f"{type(exc).__name__}: {exc}"
        if problem:
            report.failed.append(f"{act['eli']}: {problem}")
        else:
            report.reread += 1
        if on_stats:
            on_stats(report.stats())
    return report


def reparse_body(settings: Settings, run_id: int, reference: str = "", *,
                 scope: str = "wszystkie", only: Sequence[str] | None = None,
                 variant: str | None = None):
    """The background job `odczytaj_ponownie_ujednolicone`.

    `reference` is unused and present anyway: `jobs.worker` rebuilds every body
    from `(settings, run_id, reference, **options)`, and this one has no act to name.
    """

    def body(db: Database, client: EliClient) -> None:
        # The stages are written first, as `reprocess_text_body` does, so that
        # a run killed from the queue page is not described as having torn
        # stages it was never asked to do.
        db.merge_run_stats(run_id, {"etapy zlecone": list(REPARSE_STAGES), "zakres": scope,
                                    REPARSE_VERSION_KEY: PARSER_VERSION})
        report = reparse(
            db, client, scope, only=only,
            on_progress=lambda note: db.update_run_progress(run_id, note),
            on_stats=lambda stats: db.merge_run_stats(run_id, stats))
        db.finish_run(
            run_id, "error" if report.failed and not report.reread else "ok",
            error="; ".join(report.failed)[:1000] if report.failed and not report.reread else None,
            stats={**_variant_stats(variant), "zakres": scope, **report.stats()})

    return body


def claim_reparse(db: Database):
    """Claim the run of re-reading the library, or learn who holds it."""
    return db.claim_run(REPARSE_TARGET, None, "U", target=REPARSE_TARGET, kind="update",
                        job="odczytaj_ponownie_ujednolicone")


#: The key of a reparse run's stats that says which parser it was started for.  It is written
#: when the run begins, not when it ends, so that a run stopped halfway still counts as the
#: one re-reading this version gets (`reparse_once_on_start`).
REPARSE_VERSION_KEY = "wersja parsera"


def reparse_once_on_start(settings: Settings) -> int | None:
    """Start one re-reading of every text read by an older parser, unless this version had its turn.

    Returns the run's id, or `None` when nothing was started: the switch is off, no text is
    outdated, a reparse for `PARSER_VERSION` has been started before (finished, failed or
    stopped - those are for a person to repeat, not for every restart to retry), or another
    run holds the claim.  The re-reading itself already spares texts read by today's parser,
    so the check of the earlier run is what makes this once per version and not once per start.
    """
    if not int(settings.unified_reparse_on_start):
        return None
    marker = '%"' + REPARSE_VERSION_KEY + '": "' + PARSER_VERSION + '"%'
    with Database(settings.database_url) as db:
        if not db.count_outdated_unified_texts(PARSER_VERSION):
            return None
        if db.conn.execute("SELECT 1 FROM import_runs WHERE target = %s AND stats_json LIKE %s LIMIT 1",
                           (REPARSE_TARGET, marker)).fetchone():
            return None
        claim = claim_reparse(db)
    if not claim.started:
        return None
    start_reparse_job(settings, claim.run_id)
    return claim.run_id


def start_with_app(app, settings: Settings, *, interrupt_stale: bool = True) -> None:
    """The module's part of starting the server (`Module.on_startup`): the one re-reading per parser.

    Only a server does it (`interrupt_stale`, as for the other modules' threads); an app built
    inside a running process must not start work of its own.  A failure here is logged and
    leaves the server up: the button on `/ujednolicone` does the same work.
    """
    if not interrupt_stale:
        return
    try:
        reparse_once_on_start(settings)
    except Exception:                                  # noqa: BLE001 - start-up must not fail on this
        logging.getLogger(__name__).exception("Nie udało się zlecić ponownego odczytu tekstów ujednoliconych")


def start_reparse_job(settings: Settings, run_id: int, scope: str = "wszystkie",
                      only: Sequence[str] | None = None) -> None:
    runner.start(settings, run_id, "odczytaj_ponownie_ujednolicone", "",
                 {"scope": scope, **({"only": list(only)} if only is not None else {})},
                 priority=runner.LOW)


def unified_body(
    settings: Settings, run_id: int, reference: str, *, variant: str | None = None,
    refresh: bool = True,
):
    """Fetch the act's own tekst ujednolicony - one PDF, from its own address.

    The lightest of the four jobs, and the one the interface never had: the
    button that promised it ("Usuń i pobierz od nowa tekst ujednolicony tego
    aktu") ran another module's import instead, fetching every other text.  So
    the ordinary case - the Sejm has published a fresh consolidated text and we
    want it - could not be asked for at all.

    Re-fetching is inherently a rebuild: the Sejm reuses the file name when
    it republishes, so `replace_text` deletes the old rendition's units,
    checks and differences before writing the new ones, and everything
    downstream re-runs on the way through - units, source lines, provision
    identity against the preceding version, and verification against the
    PDF.  What a person decided survives it: `diff_approvals` and
    `link_approvals` are keyed by fingerprint rather than row id.

    The same file name is also why `refresh` defaults on here: the download
    cache is keyed by it, so without bypassing the cache "pobierz od nowa"
    re-parsed the copy already on disk and never saw the republished text -
    see `EliClient.download`.
    """

    def body(db: Database, client: EliClient) -> None:
        db.update_run_progress(run_id, "tekst ujednolicony", act_id=_act_id(db, reference))
        result = import_act(reference, client, db, text_type=UNIFIED_TEXT_TYPE,
                            refresh=refresh)
        if result.get("error"):
            db.finish_run(
                run_id, "error",
                error=f"{result.get('failed_stage')}: {result['error']}",
                stats=_variant_stats(variant),
            )
            return
        act = result["act"]
        act_id = _act_id(db, act.eli)
        # A plain import makes its text primary, which would leave the act
        # opening at this rendition even when reading a date.  `mark_in_force`
        # puts that back where the dates say it belongs; the current text is
        # reached through `_viewing`, not through `is_primary`.
        if act_id is not None:
            db.mark_in_force(act_id)
            db.conn.commit()
        # The button is as good a look at the source as the scheduled one.
        registry.note_fetch(db, client, act_id)
        db.finish_run(
            run_id, "ok", eli=act.eli, act_id=act_id,
            stats={**_variant_stats(variant),
                   "jednostek": result.get("unit_count", 0),
                   **({"ostrzeżenia": result["warnings"]} if result.get("warnings") else {})},
        )

    return body


def start_unified_job(
    settings: Settings, run_id: int, reference: str, *, variant: str | None = None,
    refresh: bool = True, options: Mapping[str, Any] | None = None,
) -> None:
    """Fetch the act's own current text, and - if asked - what the modules queue after it.

    The narrow counterpart of `start_full_import_job`: this is the one stage a
    check of the text is about, so somebody fetching just it should be able to
    ask for the check in the same click (`options`, as `Module.import_options`
    read them).
    """
    runner.start(settings, run_id, "ujednolicony", reference,
                 {"variant": variant, "refresh": refresh},
                 after=runner.follow_ups(settings, reference, options))


#: The bodies `jobs.worker` builds for this module's jobs, by the names
#: `jobs.labels.JOBS` and the forms use.  Read through the module's
#: descriptor, so the worker names none of them.
def _without_unified_text(client: EliClient, reference: str) -> str | None:
    """The reason the source offers no `U` for the act, or `None` when it does (or we cannot tell).

    The source's listing flags as having a consolidated text acts whose
    consolidated text is somebody else's publication (the 1944 land reform
    decree lists only `O` and `I`; its text lives in DU/1945/13).  Bulk
    fetching of the second wave asks for all of them, and every one that went
    through `import_act` left a run recorded as an error - a failure on the
    jobs page for what is a fact about the source, found a week later again.
    Looking at the metadata first costs the request the import would have made
    anyway and leaves no run behind.  Anything unexpected here falls through to
    the import itself, which reports it the way it always did.
    """
    try:
        act = parse_act_id(reference)
        _act, meta, _redirected = modules.resolve_act(act, client)
        renditions = client.renditions(_act, meta)
    except Exception:  # noqa: BLE001 - the import will say what is wrong
        return None
    if any(r.text_type == UNIFIED_TEXT_TYPE for r in renditions):
        return None
    have = ", ".join(sorted({r.text_type for r in renditions}) or ["none"])
    return f"select_rendition: ELI nie udostępnia tekstu ujednoliconego (U); są: {have}"


def fetch_one(db: Database, client: EliClient, reference: str) -> tuple[str | None, str | None]:
    """Fetch one act's own tekst ujednolicony; `(problem, failed stage)`, both `None` when it worked.

    Never raises: one act the source will not give must not end a loop over
    hundreds, and what the half-finished attempt wrote is rolled back first,
    because after an error PostgreSQL refuses every statement on the
    connection until it is.  The stage is what lets a caller tell "the source
    has no such text" (`select_rendition`) from a failure worth retrying.
    """
    absent = _without_unified_text(client, reference)
    if absent is not None:
        return absent, "select_rendition"
    try:
        result = import_act(reference, client, db, text_type=UNIFIED_TEXT_TYPE)
        if result.get("error"):
            db.conn.rollback()
            return f"{result.get('failed_stage')}: {result['error']}", result.get("failed_stage")
        act_id = _act_id(db, result["act"].eli)
        if act_id is not None:
            db.mark_in_force(act_id)
            db.conn.commit()
        registry.note_fetch(db, client, act_id)
    except Exception as exc:  # noqa: BLE001 - one act must not stop the rest
        db.conn.rollback()
        return f"{type(exc).__name__}: {exc}", None
    return None, None


def fetch_missing_body(settings: Settings, run_id: int, references: Sequence[str] = (), *,
                       variant: str | None = None):
    """The background job `pobierz_ujednolicone`: fetch each named act's text, one after another.

    What `ujednolicone import --pobierz` does at a terminal, as a run the
    interface can watch.  One act failing - the source is down for it, say -
    is recorded and the loop goes on, the principle `export.all_unified_body`
    and the sweep hold themselves to: two hundred acts must not be lost to the
    hundred and first.  The run is an `error` only when none arrived.
    """
    refs = list(references)

    def body(db: Database, client: EliClient) -> None:
        failed: list[str] = []
        for index, reference in enumerate(refs, start=1):
            db.update_run_progress(run_id, f"{index} z {len(refs)}: {reference}")
            problem, _stage = fetch_one(db, client, reference)
            if problem:
                failed.append(f"{reference}: {problem}")
            db.merge_run_stats(run_id, {"pobranych": index - len(failed),
                                        **({"nieudane": failed} if failed else {})})
            time.sleep(PAUSE_S)
        done = len(refs) - len(failed)
        db.finish_run(
            run_id, "ok" if done or not refs else "error",
            error="; ".join(failed)[:1000] if failed and not done else None,
            stats={**_variant_stats(variant), "aktów na liście": len(refs), "pobranych": done,
                   **({"nieudane": failed} if failed else {})})

    return body


def start_fetch_job(settings: Settings, run_id: int, references: Sequence[str]) -> None:
    runner.start(settings, run_id, "pobierz_ujednolicone", list(references), {})


JOBS = {
    "ujednolicony": unified_body,
    "sprawdz_ujednolicone": check_body,
    "sprawdz_ujednolicony": check_body,
    "odczytaj_ujednolicone": read_body,
    "odczytaj_ponownie_ujednolicone": reparse_body,
    "pobierz_ujednolicone": fetch_missing_body,
}
