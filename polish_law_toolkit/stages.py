"""The path every text takes through the application, the same for every module.

A text a module holds - a tekst ujednolicony of an act, an EU regulation, a bill
in the legislative process, a tax agreement - goes through the same five steps, and a person
should be able to read where it stands without learning the module:

1. `znany`      - it is on the source's list;
2. `pobrany`    - we have its file or text;
3. `odczytany`  - it is split into units that can be read and searched;
4. `sprawdzony` - what we hold was checked against the source or the original;
5. `przejrzany` - nothing is left for a person to decide.

A module does not have all five: a step that does not exist for it is `na`
(shown as a dash, never as a gap).  Each module reports its texts through
`Module.stage_flows` and the core draws the answer (`_etapy.html`).  The steps
are fixed so that two modules never name the same step differently; what the
module may add is the `detail` of a step ("2 z 3 plików") and, for the step
a person must act on, the `todo` sentence.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import modules

#: The steps, in order, with the words a person reads.
STEPS = (
    ("znany", "Znany"),
    ("pobrany", "Pobrany"),
    ("odczytany", "Odczytany"),
    ("sprawdzony", "Sprawdzony"),
    ("przejrzany", "Przejrzany"),
)
LABELS = dict(STEPS)

DONE, PARTIAL, TODO, ERROR, HUMAN, NA = "done", "partial", "todo", "error", "human", "na"
#: What the state is called in a tooltip.
STATE_WORDS = {
    DONE: "zrobione", PARTIAL: "częściowo", TODO: "jeszcze nie", ERROR: "błąd",
    HUMAN: "czeka na Ciebie", NA: "nie dotyczy tego rodzaju tekstu",
}
#: The glyph each state is drawn with: readable without colour.
GLYPHS = {DONE: "●", PARTIAL: "◐", TODO: "○", ERROR: "✖", HUMAN: "☝", NA: "–"}


@dataclass(slots=True)
class Stage:
    key: str
    state: str
    #: "2 z 3 plików", "błąd: …": one short phrase.
    detail: str = ""
    #: What happens or what to do next, when the step is not done.
    todo: str = ""

    @property
    def label(self) -> str:
        return LABELS[self.key]


def complete(stages: list[Stage]) -> list[Stage]:
    """All five steps in order; one a module did not report is `na`."""
    given = {s.key: s for s in stages}
    return [given.get(key) or Stage(key, NA) for key, _ in STEPS]


def summary(stages: list[Stage]) -> dict:
    """Where the text stands in one line: the first step not done, and what comes next."""
    full = complete(stages)
    pending = next((s for s in full if s.state not in (DONE, NA)), None)
    if pending is None:
        return {"text": "Gotowy", "current": None, "level": "done", "next": ""}
    verb = {ERROR: "błąd na etapie", HUMAN: "czeka na Ciebie:", PARTIAL: "w trakcie:", TODO: "następny etap:"}[pending.state]
    return {"text": f"{verb} {pending.label.lower() if pending.state != HUMAN else pending.label}",
            "current": pending.key, "level": pending.state, "next": pending.todo}


def of(kind: str, db, ids: list) -> dict:
    """`{id: {"stages": [...five...], "summary": {...}}}` for the texts of one kind."""
    got = modules.stage_flows(kind, db, ids)
    return {i: {"stages": complete(got.get(i, [])), "summary": summary(got.get(i, []))}
            for i in ids}


def funnel(kind: str, db, ids: list) -> list[dict]:
    """How many texts are at each step: `[{"key", "label", "done", "of"}]`, for a page's heading."""
    flows = of(kind, db, ids)
    out = []
    for key, label in STEPS:
        applicable = [f for f in flows.values()
                      if next(s for s in f["stages"] if s.key == key).state != NA]
        out.append({"key": key, "label": label, "of": len(applicable),
                    "done": sum(1 for f in applicable
                                if next(s for s in f["stages"] if s.key == key).state == DONE)})
    return out


# --- who moves a text to each step, and whether that runs by itself -------------------------

AUTO, AFTER, BUTTON, YOU = "auto", "after", "button", "you"
#: The badge of each driver, and what it means, in the words of the schedule page.
DRIVERS = {
    AUTO: ("AUTOMAT", "Rusza sam, według rytmu. Ma nazwę, włącznik i zalecaną częstotliwość."),
    AFTER: ("PO POPRZEDNIM", "Dzieje się samo, gdy skończy się poprzedni etap. Nie ma własnego włącznika."),
    BUTTON: ("PRZYCISK", "Tylko po kliknięciu."),
    YOU: ("DECYDUJESZ TY", "Decyzja człowieka: rozstrzygnąć, potwierdzić, przejrzeć."),
    NA: ("NIE DOTYCZY", "Ten moduł nie ma tego etapu."),
}


def pipeline_of(module) -> list[dict]:
    """The five steps of one module with their driver, always all five and in order."""
    given = {step: (driver, plan, what) for step, driver, plan, what in module.pipeline}
    out = []
    for key, label in STEPS:
        driver, plan, what = given.get(key, (NA, "", ""))
        out.append({"key": key, "label": label, "driver": driver, "badge": DRIVERS[driver][0],
                    "tip": DRIVERS[driver][1], "plan": plan, "what": what or "—"})
    return out


def _counts(module, db) -> dict[str, tuple[int, int]]:
    """`{step: (done, of)}` over every text the module holds; empty if it cannot say."""
    if not module.stage_flows:
        return {}
    kind, spec = module.stage_flows[0]
    try:
        every = modules.load(spec.rsplit(":", 1)[0] + ":ids")(db)
        return {f["key"]: (f["done"], f["of"]) for f in funnel(kind, db, every)}
    except Exception:                                      # noqa: BLE001 - a number, not the page
        db.conn.rollback()
        return {}


#: Worst first: what the header and the module's heading report.
_SEVERITY = ("decide", "stop", "paused", "packages", "ok", "hand")


def overview(db, settings, only: str | None = None) -> list[dict]:
    """Every module that moves texts, its five steps and how far each runs by itself.

    Reads the schedule page's rows (`plans.view`) so the two never disagree: a step that
    an `auto` plan drives is "runs" when that plan's verdict is `ok`, "stoi" when it should
    and does not, and so on.  A module with a pipeline but no plan of its own for a step
    (`after`, `button`) is reported by the step before it.
    """
    from .plans import view

    rows = {r["key"]: r for r in view.rows(db, settings)}
    out = []
    for module in modules.active():
        if not module.pipeline or (only and module.name != only):
            continue
        steps = pipeline_of(module)
        counts = _counts(module, db) if only else {}
        levels = []
        autos = []
        for step in steps:
            row = rows.get(step["plan"])
            step["row"] = row
            step["count"] = counts.get(step["key"])
            level = row["verdict"]["level"] if row else None
            step["level"] = level
            if step["driver"] == AUTO and row is not None:
                levels.append(level)
                if row not in autos:
                    autos.append(row)
        worst = next((lv for lv in _SEVERITY if lv in levels), "ok")
        stopped = [r for r in autos if r["verdict"]["level"] in view.NOT_RUNNING]
        out.append({
            "name": module.name, "label": module.label, "steps": steps, "autos": autos,
            "level": worst, "stopped": stopped,
            #: Steps that move only on a click today: not a fault, but not "runs by itself" either.
            "buttons": [s for s in steps if s["driver"] == BUTTON],
            "link": next((r["link"] for r in autos if r["link"]), ""),
            "decision": next((r for r in autos if r["plan"].decision is not None), None),
        })
    return out


def not_running(db, settings) -> list[dict]:
    """The modules that should run by themselves and do not; the header's number."""
    return [m for m in overview(db, settings) if m["stopped"]]
