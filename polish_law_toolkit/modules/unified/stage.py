"""The first stage of the whole import: the act as it reads today.

One PDF and about a minute, which is why it runs before every other stage of
`full_import.import_everything`: the act can be read almost at once, and the long stages of the other modules fill in behind it.  The stage stores the text
under the act's own address and announces the fetch, which is what this
module's register of what the source serves listens for
(`registry.on_text_fetched`).
"""

from __future__ import annotations

from polish_law_toolkit import modules
from polish_law_toolkit.full_import import (ABSENT_AT_SOURCE, ImportContext, ImportStage,
                                  StageResult)
from polish_law_toolkit.kinds import UNIFIED_TEXT_TYPE


def _run(ctx: ImportContext) -> None:
    from polish_law_toolkit.graph import import_act

    state = import_act(ctx.act.eli, ctx.client, ctx.db, text_type=UNIFIED_TEXT_TYPE,
                       refresh=ctx.refresh)
    if state.get("error"):
        # `ABSENT_AT_SOURCE` marks the case the source publishes no tekst
        # ujednolicony for the act.  The stage still ends `error` (the bulk
        # download tells a text the source does not have from one it failed to
        # fetch by that, and tries again in a week), but the import does not
        # count it as a failure: the act has only its original text, which is
        # a fact about the act - `check.py` calls it `NO_UNIFIED` - and no
        # reason for a red run or an exit code of 1.
        absent = (state.get("failed_stage") == "select_rendition"
                  and "not available" in str(state["error"]))
        ctx.finish(StageResult(
            "ujednolicony", "error", f"{state.get('failed_stage')}: {state['error']}",
            {ABSENT_AT_SOURCE: 1} if absent else {}))
    else:
        ctx.finish(StageResult("ujednolicony", "ok", "",
                               {"jednostek": state.get("unit_count", 0)}))
    ctx.db.conn.commit()
    if not state.get("error"):
        # A fetch is a sighting: the source was just asked, and answered with
        # this PDF.
        modules.emit(modules.TEXT_FETCHED, db=ctx.db, client=ctx.client,
                     act_id=ctx.act_id(), text_type=UNIFIED_TEXT_TYPE)


STAGE = ImportStage("ujednolicony", "Tekst ujednolicony", "jeden PDF, zwykle 1–3 minuty",
                    10, _run, text=True, needs_act=False,
                    retry="ujednolicony")
