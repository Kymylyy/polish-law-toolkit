"""What a module says about a kind of work it can start: a `Plan`.

The core does not know which jobs exist or how they are claimed - a module
does, and it already has the functions that claim and start them.  A plan is
the handle the core gets on them: a name a person reads, how the work starts
(`mode`), what it says about itself now (`state`) and, optionally, the three
things the schedule page does with it - start it, pause it, repeat it.

Three modes, shown the same way everywhere (`MODE_LABELS`):

* `auto`   - starts by itself according to the module's own rule (a timer on
  the data, a setting the person switched on);
* `manual` - starts only when a person clicks or types a command;
* `after`  - starts as the consequence of another job.

`mode` of a plan can change with a setting (a queue that fetches from a rationed source is manual until
switched to automatic), so the state carries the mode that holds now and the
plan's `mode` is only the default.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

AUTO, MANUAL, AFTER = "auto", "manual", "after"
MODES = (AUTO, MANUAL, AFTER)

#: The badge text of each mode, and what it means in a sentence for a tooltip.
MODE_LABELS = {
    AUTO: ("AUTO", "Rusza samo, według harmonogramu."),
    MANUAL: ("RĘCZNE", "Rusza tylko po kliknięciu albo poleceniu."),
    AFTER: ("PO ZDARZENIU", "Rusza jako następstwo innego zadania."),
}

#: States of a plan, in the words the table shows.
OFF, WAITS, READY, QUEUED, RUNNING, PAUSED = "off", "waits", "ready", "queued", "running", "paused"
STATE_LABELS = {
    OFF: "wyłączony", WAITS: "czeka", READY: "gotowy", QUEUED: "w kolejce",
    RUNNING: "trwa", PAUSED: "wstrzymany",
}


@dataclass(slots=True)
class Need:
    """One thing that has to hold for a plan to run by itself, and how to make it hold.

    Every module says the same thing the same way: a list of these, each with a
    tick or a cross, and for a cross the sentence that tells a person what to do
    and where.  The schedule page and the module's own page draw the list; the
    one-line verdict (`view.verdict`) is made from it.
    """

    label: str
    ok: bool
    #: What to do when `ok` is false, in a sentence ("Włącz pobieranie w ustawieniach modułu").
    how: str = ""
    #: Where it is done.
    link: str = ""


@dataclass(slots=True)
class Decision:
    """The one question a plan needs a person to answer before it can run by itself.

    Some work depends on which machine does it, not on a switch: a source may answer from
    some networks only and dislike two computers fetching at once, another may have a budget
    for the whole installation.  The core must not turn that on for everybody, so the plan
    asks once - "does this computer fetch?" - and both answers are a state that works:
    "fetches" runs the plan's automat, "only packages" leaves it off and says so without
    calling it a fault.
    """

    question: str
    explain: str
    #: What "yes" switches on, one line each, shown on the card before the click.
    yes_effects: tuple[str, ...]
    #: `(settings) -> bool`: the person has answered (either way).
    answered: Callable[[Any], bool]
    #: `(settings) -> bool`: the answer was "this computer fetches".
    fetches: Callable[[Any], bool]
    #: `(db, settings, fetch) -> None`: store the answer and, for "yes", switch on what it implies.
    apply: Callable[[Any, Any, bool], None]


@dataclass(slots=True)
class PlanState:
    """Where one plan stands now; everything is optional but `state`."""

    state: str = READY
    #: The mode that holds now (see the module docstring); `None` is the plan's own.
    mode: str | None = None
    #: Why it is not starting, in a sentence (`state` is `waits`, `off`, `paused`).
    why: str = ""
    #: When it last finished / started, ISO text as the database keeps it.
    last: str | None = None
    #: When it will next start, in words ("dziś 02:00", "przy najbliższym sprawdzeniu").
    next: str = ""
    #: The run in the queue or working, for a link.
    run_id: int | None = None
    #: One more line of figures ("w kolejce 120 aktów, budżet 340/600").
    note: str = ""


@dataclass(slots=True)
class Plan:
    #: Unique across modules: `<module>.<name>`.
    key: str
    title: str
    #: What the work is and what it costs, in a sentence or two.
    detail: str
    mode: str = MANUAL
    #: `(db, settings) -> PlanState`; must read the database only and never raise.
    state: Callable[[Any, Any], PlanState] | None = None
    #: `(settings, now) -> run id | None`: for an `auto` plan the module drives itself,
    #: asked by the core's thread at most every `every_s` seconds.
    tick: Callable[..., int | None] | None = None
    every_s: float = 300.0
    #: `(settings, manual) -> (run id | None, why not)`: claims and starts one run.
    #: What "uruchom teraz" and a repetition both call; `manual` lifts the window of hours.
    start: Callable[[Any, bool], tuple[int | None, str | None]] | None = None
    #: A person may ask for this plan to be repeated (`/harmonogram`).  Off unless the
    #: module says the work is safe to repeat unattended.
    cyclable: bool = False
    #: The module's own page of this work (budget, brake, log), linked from the table.
    link: str = ""
    #: Where the settings of the automatic running are, for a built-in `auto` plan.
    settings_link: str = ""
    #: `(db, settings) -> [Need]`: what has to hold for this plan to run by itself.  A plan
    #: that can never run by itself (an export, a rebuild) leaves it out and is shown as "tylko ręcznie".
    needs: Callable[[Any, Any], list[Need]] | None = None
    #: `(db, settings) -> None`: switches on what a person would otherwise have to - the
    #: settings, the repetition - so that the plan runs by itself.  One button, "Włącz automat".
    #: Never sets what is only the machine's to decide in the environment.
    enable: Callable[[Any, Any], None] | None = None
    #: How often it should run, in words ("co 24 godziny"), and the sentence that says why that
    #: often.  Shown beside the rhythm in force, so that a person can see whether it is the
    #: recommended one and why.  Empty for a plan with no rhythm of its own (a click, "zaraz po").
    rhythm: str = ""
    rhythm_why: str = ""
    #: The rhythm to give a repetition ("Włącz automat"), when `rhythm` is the module's to set;
    #: a cron text, see `plans.cron`.
    rhythm_cron: str = ""
    #: The question a person answers once instead of a switch (`Decision`); such a plan is left
    #: out of "Włącz wszystkie zalecane".
    decision: Decision | None = None
    #: A module of `control` functions `is_paused(db)` / `set_paused(db, bool)`, as spec.
    control: str = ""
    #: The work goes out to the network (a source's API, a website, a model).  The
    #: schedule does not start it while the installation is offline
    #: (`offline.is_offline`) and says so, instead of starting runs that cannot work.
    network: bool = False
    #: Filled in by the registry.
    module: str = ""
    module_label: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def badge(self) -> tuple[str, str]:
        return MODE_LABELS.get(self.mode, MODE_LABELS[MANUAL])


#: The core's own work, listed so the page says "by hand" about it too.  No state
#: and no start: the buttons are on the pages of the acts and of the packages.
CORE_PLANS = (
    Plan(key="core.import", title="Import i aktualizacja aktu",
         detail=("Pobiera akt z ELI wraz z kolejnymi wersjami, dzieli tekst na jednostki i sprawdza go. "
                 "Zlecasz go na stronie importu albo przy akcie."),
         mode=MANUAL, link="/importy", module="", module_label="Rdzeń"),
)


def declared() -> list[Plan]:
    """The plans of the core and of every module that is active, in module order."""
    from .. import modules

    out: list[Plan] = list(CORE_PLANS)
    seen: set[str] = {p.key for p in out}
    for module, spec in modules.contributions("schedules"):
        for plan in modules.load(spec):
            if plan.key in seen:
                raise RuntimeError(f"Plan {plan.key!r} jest ogłoszony dwa razy.")
            seen.add(plan.key)
            plan.module = module.name
            plan.module_label = module.label
            out.append(plan)
    return out


def get(key: str) -> Plan | None:
    return next((p for p in declared() if p.key == key), None)


def mark_scheduled(db, run_id: int, key: str, *, manual: bool = False) -> None:
    """Say on the run which plan started it, and whether a person or the schedule did."""
    db.merge_run_stats(run_id, {"plan": key} if manual else {"plan": key, "harmonogram": True})


def local_now() -> datetime:
    return datetime.now().astimezone().replace(tzinfo=None)
