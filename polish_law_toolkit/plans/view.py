"""The schedule page's rows: every plan, with what it says about itself and its repetition."""

from __future__ import annotations

from datetime import datetime

from .. import modules
from . import cron, scheduler, spec

#: How the verdict is drawn: the level picks the colour of the line.
OK, STOP, PAUSED, HAND = "ok", "stop", "paused", "hand"
#: The module waits for the one question (`spec.Decision`), or was told this computer only reads packages.
DECIDE, PACKAGES = "decide", "packages"
#: The levels that count as "does not run by itself though it should": the header's number.
NOT_RUNNING = (STOP, PAUSED, DECIDE)


def _needs(plan: spec.Plan, db, settings) -> list[spec.Need]:
    if plan.needs is None:
        return []
    try:
        found = list(plan.needs(db, settings))
    except Exception as exc:                              # noqa: BLE001 - a line, not the page
        db.conn.rollback()
        return [spec.Need("Nie udało się sprawdzić warunków", False, how=type(exc).__name__)]
    if plan.control:
        found.append(_pause_need(plan, db))
    return found


def _pause_need(plan: spec.Plan, db) -> spec.Need:
    try:
        held = bool(modules.load(plan.control).is_paused(db))
    except Exception:                                     # noqa: BLE001
        db.conn.rollback()
        held = False
    return spec.Need("Nie wstrzymane przez Ciebie", not held, how="Kliknij „Wznów”.")


def verdict(plan: spec.Plan, state: spec.PlanState | None, mode: str, needs: list[spec.Need],
            settings=None) -> dict:
    """The one line every module answers the same way: does it run by itself, and if not, why.

    `level` is `ok` (it runs by itself), `stop` (it should and does not - something
    is missing), `paused` (a person held it) or `hand` (by design it starts on a click).
    `fix` says what to do next: `enable` (the button), `resume`, or `""`.
    """
    decision = plan.decision
    if decision is not None and settings is not None:
        if not decision.answered(settings):
            return {"level": DECIDE, "fix": "decide", "missing": [],
                    "text": f"Nie działa samo. Czeka na jedną decyzję: {decision.question.lower()}"}
        if not decision.fetches(settings):
            return {"level": PACKAGES, "fix": "", "missing": [],
                    "text": "Dostaje paczki. Ten komputer niczego nie pobiera, tak ustawiłeś; to poprawny stan."}
    missing = [n for n in needs if not n.ok]
    held = bool(state and state.state == spec.PAUSED)
    if held:
        return {"level": PAUSED, "text": "Wstrzymane przez Ciebie. Nic nie rusza, dopóki nie wznowisz.",
                "fix": "resume", "missing": missing}
    if missing:
        first = missing[0]
        return {"level": STOP, "text": f"Nie działa samo. Brakuje: {first.label.lower()}.",
                "fix": "enable" if plan.enable else "", "missing": missing}
    if state and state.state == spec.OFF:
        return {"level": STOP, "text": "Nie działa samo. " + (state.why or "Jest wyłączone."),
                "fix": "enable" if plan.enable else "", "missing": missing}
    if mode == spec.AUTO:
        if state and state.state == spec.RUNNING:
            return {"level": OK, "text": "Działa samo. Przebieg trwa teraz.", "fix": "", "missing": missing}
        wait = f" Teraz czeka: {state.why}." if state and state.state == spec.WAITS and state.why else ""
        return {"level": OK, "text": "Działa samo." + wait, "fix": "", "missing": missing}
    if mode == spec.AFTER:
        return {"level": OK, "text": "Rusza samo jako następstwo innego zadania.", "fix": "", "missing": missing}
    text = ("Rusza po kliknięciu. Możesz ustawić cykl, żeby ruszało samo."
            if plan.cyclable else "Tylko ręcznie: tak jest zaprojektowane, nic nie trzeba włączać.")
    return {"level": HAND, "text": text, "fix": "", "missing": missing}


def fmt(stamp: str | datetime | None) -> str:
    """A stored UTC stamp (or an aware / naive-local datetime) as local "dd.mm HH:MM"."""
    if not stamp:
        return "—"
    moment = datetime.fromisoformat(stamp) if isinstance(stamp, str) else stamp
    if moment.tzinfo is not None:
        moment = moment.astimezone().replace(tzinfo=None)
    today = datetime.now().date()
    prefix = "dziś" if moment.date() == today else moment.strftime("%d.%m")
    return f"{prefix} {moment:%H:%M}"


def rows(db, settings, only: str | None = None) -> list[dict]:
    """A row per plan, or just the one named `only` (a module's own page asks for its own)."""
    repeats = {r["plan_key"]: r for r in db.repeats()}
    out: list[dict] = []
    for plan in spec.declared():
        if only is not None and plan.key != only:
            continue
        try:
            state = plan.state(db, settings) if plan.state else None
        except Exception as exc:                          # noqa: BLE001 - a row, not the page
            db.conn.rollback()
            state = spec.PlanState(spec.WAITS, why=f"nie udało się odczytać stanu: {type(exc).__name__}")
        mode = (state.mode if state and state.mode else plan.mode)
        repeat = repeats.get(plan.key)
        info = None
        if repeat is not None:
            status = scheduler.repeat_status(repeat)
            info = {
                "rhythm": repeat["rhythm"], "words": cron.describe(repeat["rhythm"]),
                "window": repeat["time_window"], "enabled": bool(repeat["enabled"]),
                "next": fmt(status["next"]) if status["next"] else "—",
                "why": status["why"] or repeat["last_note"], "error": status["error"],
                "last": fmt(repeat["last_started_at"]),
            }
            switched_off = bool(state and state.state == spec.OFF)
            if switched_off and info["enabled"]:
                # The repetition cannot start anything until the plan is on; the
                # badge says how it starts once it can, and the row says why not.
                info["why"] = "czeka na włączenie: " + (state.why or "zadanie jest wyłączone")
                info["next"] = "po włączeniu"
            if info["enabled"] and not info["error"] and mode == spec.MANUAL and not switched_off:
                mode = spec.AUTO
        needs = _needs(plan, db, settings)
        label, tip = spec.MODE_LABELS[mode]
        paused = bool(state and state.state == spec.PAUSED)
        out.append({
            "plan": plan, "key": plan.key, "title": plan.title, "detail": plan.detail,
            "module": plan.module_label, "mode": mode, "mode_label": label, "mode_tip": tip,
            "from_manual": bool(info and info["enabled"] and plan.mode == spec.MANUAL
                                and mode == spec.AUTO),
            "state": state.state if state else None,
            "state_label": spec.STATE_LABELS.get(state.state, "") if state else "",
            "why": state.why if state else "", "note": state.note if state else "",
            "last": fmt(state.last) if state and state.last else "—",
            "next": state.next if state else "", "run_id": state.run_id if state else None,
            "link": plan.link, "settings_link": plan.settings_link,
            "can_start": plan.start is not None and (state is None or state.state != spec.RUNNING)
                         and not (state and state.state == spec.OFF),
            "can_pause": bool(plan.control), "paused": paused,
            "cyclable": plan.cyclable, "repeat": info,
            "needs": needs, "verdict": verdict(plan, state, mode, needs, settings),
            "can_enable": plan.enable is not None,
            "info_only": plan.state is None and plan.start is None,
        })
    order = {spec.AUTO: 0, spec.AFTER: 1, spec.MANUAL: 2}
    out.sort(key=lambda r: (order[r["mode"]], r["module"]))
    return out


def row_of(db, settings, key: str) -> dict | None:
    found = rows(db, settings, only=key)
    return found[0] if found else None


def summary(items: list[dict], settings, working: int) -> dict:
    return {
        "auto": sum(1 for r in items if r["mode"] == spec.AUTO and r["state"] != spec.OFF),
        "manual": sum(1 for r in items if r["mode"] == spec.MANUAL),
        "working": working,
        # What should run by itself and does not, or a person held: the one number to look at.
        "stopped": [r for r in items if r["verdict"]["level"] in NOT_RUNNING],
        "slots": max(1, int(getattr(settings, "parallel_jobs", 1) or 1)),
    }
