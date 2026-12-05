"""Everything the state-and-actions page needs, gathered once.

`/stan` is its own tab, and two pages assembling the same nine values from the
same act would drift within a month.

**Nothing here queries `act_summary`.**  `nav()` already fetched that row to
build `completeness`, and `page_nav.summary` is it; asking a second time would
cost a join over every version of the act to answer a question already
answered.  The same goes for `bases_have`, which comes off `view.versions` -
`viewing()` loaded those rows before this function was called.

The five queries this *does* make are act-scoped counts, not act-scoped
scans: `failed_stages` reads the run log, `stage_versions` groups six columns,
and the other three are `COUNT(*)`.  Nothing accumulates; the machine this
runs on has about a gigabyte of headroom and the library does not fit in it.
"""

from __future__ import annotations

from typing import Any

from .material import material_groups


def visual_panel(db, act_id: int) -> dict[str, Any]:
    """The visual check (BETA) of this act: what exists, by which script.

    Not a `provenance` stage - `docs/proces-importu.md` §15 - so it is
    assembled here from `page_visual` and compared with `VISUAL_VERSION`
    rather than read from `stage_versions`.
    """
    from ...visual import VISUAL_VERSION, ocr
    from ...visual.act import state_of

    rows = [{**row, "state": state_of(row)} for row in db.visual_summary(act_id)]
    # Pages the import measured and left to be read: how many, and whether any
    # run is going to do it - after a restart there is none.
    pending = sum(r["ocr_pending"] or 0 for r in rows)
    return {"rows": rows, "current": VISUAL_VERSION,
            "ocr_available": ocr.available(),
            "ocr_why": "" if ocr.available() else ocr.why_unavailable,
            "pending": pending,
            "queued": pending > 0 and db.visual_run_waiting(act_id),
            "needs_run": any(r["state"] != "aktualna" for r in rows)}


def state_panel(db, view, page_nav) -> dict[str, Any]:
    """The `/stan` page's context, from one act row plus five counts.

    `page_nav` is the `Nav` the route already built - passed in rather than
    rebuilt, because `summary` on it is the expensive part and it is already
    paid for.
    """
    from ... import modules

    act_id = view.act["id"]
    stan_groups, stan_footer = material_groups(
        page_nav.summary, db.failed_stages(act_id))
    extras: dict[str, Any] = {}
    # What a module's own section of the page needs beyond its cards
    # (`Module.state_extras`).
    for provide in modules.loaded("state_extras"):
        extras.update(provide(db, view, page_nav))
    return {
        **extras,
        "stan_groups": stan_groups,
        "stan_footer": stan_footer,
        # Which script produced each artefact, for the "Przetwarzanie od nowa"
        # section.  This used to hang off `/kontrola`, where every other
        # control records a human judgement rather than starting a job.
        "etapy_aktu": db.stage_versions(act_id),
        "wizualna": visual_panel(db, act_id),
    }
