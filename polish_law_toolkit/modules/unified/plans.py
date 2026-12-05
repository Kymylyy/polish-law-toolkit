"""The sweep of the source on the schedule page: one plan, automatic."""

from __future__ import annotations

from polish_law_toolkit.db import Database
from polish_law_toolkit.plans import helpers, spec

from . import jobs, schedule


def state(db, settings) -> spec.PlanState:
    current = schedule.schedule_state(db, settings)
    running = db.running_run_for_target(jobs.LIBRARY_TARGET, None)
    run_id = int(running["id"]) if running is not None else None
    if current.delegated:
        return spec.PlanState(
            spec.WAITS, spec.AFTER, why="sprawdzaniem zajmuje się pobieranie masowe",
            last=current.last_finished_at, next="według pobierania masowego", run_id=run_id)
    if not current.enabled:
        return spec.PlanState(
            spec.OFF, spec.MANUAL, why="harmonogram wyłączony (POLISH_LAW_TOOLKIT_SPRAWDZAJ_U_CO_GODZIN=0)",
            last=current.last_finished_at, next="po kliknięciu", run_id=run_id)
    if running is not None:
        return spec.PlanState(spec.RUNNING, spec.AUTO, last=current.last_finished_at,
                              run_id=run_id, next="po zakończeniu bieżącego")
    when = current.next_due.astimezone().strftime("%d.%m %H:%M") if current.next_due else "—"
    if current.overdue:
        return spec.PlanState(spec.READY, spec.AUTO, last=current.last_finished_at,
                              next="przy najbliższym sprawdzeniu (zaległe)")
    return spec.PlanState(spec.WAITS, spec.AUTO, why=f"następne sprawdzenie o {when}",
                          last=current.last_finished_at, next=when)


def needs(db, settings) -> list[spec.Need]:
    current = schedule.schedule_state(db, settings)
    return [spec.Need(
        "Harmonogram sprawdzania włączony", current.enabled or current.delegated,
        how="Ustaw POLISH_LAW_TOOLKIT_SPRAWDZAJ_U_CO_GODZIN na liczbę godzin (np. 12) i uruchom serwer ponownie; "
            "to ustawienie komputera, nie przycisk.")]


def start(settings, manual):
    from polish_law_toolkit.jobs import runner

    with Database(settings.database_url) as db:
        claim = jobs.claim(db)
        if not claim.started:
            return None, "sprawdzanie już trwa"
        run_id = claim.run_id
        spec.mark_scheduled(db, run_id, "unified.sprawdzanie", manual=manual)
        db.conn.commit()
    try:
        jobs.start_check_job(settings, run_id, priority=runner.HIGH)
    except Exception as exc:                      # noqa: BLE001 - release the claim
        # As in `schedule.tick`: claimed and never started would hold the
        # library's target, and every later sweep, until the server restarted.
        with Database(settings.database_url) as db:
            db.conn.rollback()
            db.finish_run(run_id, "error", error=f"{type(exc).__name__}: {exc}")
        return None, f"nie udało się uruchomić: {type(exc).__name__}: {exc}"
    return run_id, None


PLANS = (
    spec.Plan(
        key="unified.sprawdzanie", title="Sprawdzanie tekstów ujednoliconych u źródła",
        network=True,
        detail=("Pobiera PDF tekstu ujednoliconego każdego aktu, porównuje go z zapisanym i odczytuje "
                "nowy. Rusza, gdy od poprzedniego przebiegu minął ustawiony odstęp (domyślnie 12 godzin)."),
        mode=spec.AUTO, state=state, needs=needs, tick=schedule.tick, every_s=600.0, start=start,
        rhythm="co 12 godzin",
        rhythm_why=("Tekst ujednolicony zmienia się, gdy wejdzie zmiana w ustawie. Dwa razy na dobę wyłapie zmianę "
                    "w ciągu pół dnia i nie obciąża Sejmu."),
        link="/ujednolicone"),
)
