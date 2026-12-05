"""The bulk fetching on the schedule page: one plan, automatic."""

from __future__ import annotations

from polish_law_toolkit.plans import helpers, spec

from . import budget, catalog, control, jobs, schedule, seed


def state(db, settings) -> spec.PlanState:
    last = db.harvest_get(control.LAST_BATCH)
    note = (f"Budżet: {budget.allowance(db, settings).left} żądań w tej godzinie; "
            f"jedna porcja to najwyżej {settings.harvest_batch} aktów albo {settings.harvest_batch_seconds} s.")
    return helpers.queue_state(
        db, target=jobs.TARGET, control=control, mode=spec.AUTO,
        why=schedule.why_not(db, settings), next_text=schedule.next_batch(db, settings),
        last=last, note=note)


def needs(db, settings) -> list[spec.Need]:
    asked = seed.needs_decision(db, catalog.providers())
    return [spec.Need(
        "Zdecydowane, czy dotychczasowe akty mają być ulubione", not asked,
        how="Pytanie „Oznaczyć dotychczasowe akty jako ulubione?” czeka w zakładce Pobieranie masowe; "
            "bez odpowiedzi kolejka nie rusza.", link="/pobieranie")]


def start(settings, manual):
    # The schedule's own rule applies to a start it makes; a person's click does not wait for it.
    return helpers.start_batch(settings, "harvest.pobieranie", jobs, manual=manual)


def tick(settings):
    return schedule.tick(settings)


PLANS = (
    spec.Plan(
        key="harvest.pobieranie", title="Pobieranie masowe i sprawdzanie aktów",
        network=True,
        detail=("Przechodzi po katalogu aktów i pobiera brakujące teksty oraz sprawdza u źródła, "
                "czy się zmieniły (ulubione częściej). Jedna porcja pobiera ograniczoną liczbę "
                "aktów, z przerwami, w oknie godzin i w granicach budżetu żądań."),
        mode=spec.AUTO, state=state, needs=needs, tick=tick, every_s=schedule.TICK_SECONDS, start=start,
        rhythm="ciągle, w godzinach i budżecie żądań",
        rhythm_why=("Pierwsze pobranie całego zbioru to tysiące żądań; budżet godzinowy i okno nocne chronią "
                    "serwer Sejmu, a po dociągnięciu zbioru kolejka tylko odświeża katalog."),
        link="/pobieranie", settings_link="/pobieranie", control="polish_law_toolkit.modules.harvest.control"),
)
