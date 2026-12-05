"""Correcting what the parser made of a file, and the record of having done it.

One of the routers `create_app` mounts; `web/deps.py` says why they are built
by a factory rather than declared at module level.

Two pages.  `/poprawka` is where a correction is made: a frame of the file's
lines around the one in question, that line opened with the question "what is
wrong with it", and beside them the same fragment as the system holds it -
each of its texts correctable in place.  `/poprawki` is the record - what was
corrected, what the parser had read, which finding it was an answer to, and
how that fragment has been read at every parse since.

Recording a correction and carrying it into the stored text are kept apart on
purpose.  Recording is an INSERT and shows its effect at once, because the
editor re-parses the document it is already holding; carrying it in rebuilds
the whole edition and is a job.  Collapsing the two would make every keystroke
cost a minute, and - worse - would let the page claim the stored text says
something it does not yet say.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ... import corrections as C
from ...db.corrections import scope_key_of
from ...evidence import editing_window
from ...ids import parse_act_id
from ...parsing.builder import build_tree
from ...parsing.markers import marker_named, steps_named
from .. import documents
from ..deps import Deps
from ..navigation import CURRENT_EDITION, act_or_404, nav, safe_back, viewing

#: The buttons, and which kind of correction each records.  The value a button
#: carries is its own field, so an empty "Zaczyna przepis" box cannot be
#: mistaken for an empty "Brzmi" box - one removes a unit, the other would
#: blank a line.
BUTTONS = {
    "nalezy-do": "line_goes_to",
    "wrzutka": "line_interlude",
    "zaczyna": "line_opens",
    "nie-zaczyna": "line_opens",
    "brzmi": "line_text",
    "pomin": "line_skip",
    "czytaj": "line_skip",
    "tytul": "line_role",
    "tresc": "line_role",
    "brzmienie": "unit_wording",
}

#: The buttons that *are* their answer, with no box beside them.  Whatever
#: `wartosc` a form happens to carry is ignored for these.
FIXED_VALUE = {
    "nie-zaczyna": "",
    "pomin": C.SKIP,
    "czytaj": C.READ,
    "tytul": C.AS_HEADING,
    "tresc": C.AS_TEXT,
}


#: What the parser did with a line, as the editor says it.  Keys are
#: `parsing.model.ROLES`; a role missing here is shown by its own name.
ROLE_LABELS = {
    "heading": "nagłówek", "heading_title": "tytuł pod nagłówkiem",
    "title_block": "tytuł ustawy", "marker": "zaczyna przepis",
    "text": "dalszy ciąg", "reattached": "cofnięty z innego przepisu",
    "swallowed": "oznaczenie odrzucone", "preamble": "wstęp",
    "annex": "załącznik", "annex_header": "nagłówek załączników",
    "blank": "pusty", "orphan": "nigdzie",
    "footnote": "przypis", "margin": "adnotacja na marginesie",
    "running_head": "nagłówek lub stopka strony",
    "front_matter": "wstęp przed ustawą",
    "skipped": "pominięty ręcznie",
    "signature": "podpis pod ustawą",
}

#: The same, for "Parser uznał go za …" - the accusative, where the table's
#: nominative would read "uznał go za stopka".
ROLE_TAKEN_FOR = {
    "running_head": "nagłówek lub stopkę strony", "footnote": "przypis",
    "margin": "adnotację na marginesie", "front_matter": "wstęp przed ustawą",
    "title_block": "tytuł ustawy", "blank": "pusty wiersz",
    "signature": "podpis pod ustawą",
}

#: Roles of lines the parser read as not being the act's text at all.  They
#: are not orphans - nothing was lost - and the editor says what they were
#: taken for instead of calling them lines that "reached no unit".
OUTSIDE_THE_TEXT = C.OUTSIDE_THE_TEXT


def router(deps: Deps) -> APIRouter:
    settings = deps.settings
    templates = deps.templates
    get_db = deps.get_db

    router = APIRouter()

    def _page(request: Request, db, publisher: str, year: int, position: int, *,
              na: str | None, wydanie: str | None, jednostka: str | None,
              wiersz: int | None, z: str | None, odcisk: str | None,
              podglad: bool = False, blad: str | None = None,
              zakres: str | None = None, szukaj: str | None = None,
              zapisano: int | None = None):
        """Everything `poprawka.html` renders, for a GET and after a POST alike."""
        view = viewing(db, publisher, year, position, na, wydanie)
        act, text = view.act, view.text
        named = db.get_unit_by_path(text["id"], jednostka) if jednostka else None
        found = _found(db, text, szukaj) if szukaj else None
        if found and found["unit"] is not None and wiersz is None:
            named = found["unit"]
        if named is not None and wiersz is None:
            # A provision with no line - the reading view's ✏, a search that
            # named a citation - opens on the line that begins it.  Without
            # one the page used to be a reading view under a button that
            # promised an edit, with nothing open to type into.
            wiersz = _first_line_of(db, named)
        if found and found["lines"] and len(found["lines"]) == 1 and wiersz is None:
            wiersz = found["lines"][0]["ordinal"]
        if named is None and wiersz is None:
            # Nothing asked about.  The first lines of the file - the
            # Kancelaria's stamp, the title - are not a place anybody came to
            # correct, so the page offers the search and the ways in instead.
            window = {"unit": None, "article": None, "frame": None, "narrowed": False,
                      "citations": [], "lines": [], "subtree": [], "first_line": {}}
        else:
            window = editing_window(db, text["id"],
                                    unit_id=named["id"] if named else None,
                                    ordinal=wiersz, whole_article=zakres == "artykul")
        unit = window["unit"]
        scope_key = scope_key_of(text)
        rows = db.corrections_in_force(act["id"], "text", scope_key)
        stored = [C.read_row(row) for row in rows]
        waiting = [r for r in rows if not r["applied_at"] and not r["lapsed"]]
        frame = window["frame"]
        # What the frame looks like with everything recorded so far applied.
        # Read from the document the editor is holding, so this costs a parse
        # rather than a re-read of the file; `preview` says what it could not
        # do, which is the same refusal the save would have given.  Only
        # worth showing while something recorded has not reached the stored
        # text yet - after that the stored text *is* the preview.
        preview = _preview(act, text, stored if waiting else [],
                           frame["path"] if frame else None, podglad,
                           _stored_wording(db.get_subtree(frame["id"])) if frame else None)
        open_line = next((w for w in window["lines"] if w["here"]), None)
        saved = db.correction(zapisano) if zapisano else None
        here = request.url.path + ("?" + request.url.query if request.url.query else "")
        return templates.TemplateResponse(
            request, "poprawka.html",
            {
                "act": act, "text": text, "view": view,
                "nav": nav(db, view, "/poprawki"),
                "unit": unit, "article": window["article"], "frame": frame,
                "narrowed": window["narrowed"], "citations": window["citations"],
                "lines": window["lines"], "subtree": window["subtree"],
                "first_line": window["first_line"], "open_line": open_line,
                "role_labels": ROLE_LABELS, "role_taken_for": ROLE_TAKEN_FOR,
                "furniture": OUTSIDE_THE_TEXT,
                "wiersz": wiersz, "z": z, "odcisk": odcisk, "blad": blad,
                "zakres": zakres, "szukaj": szukaj, "found": found,
                "saved": saved if saved is not None and saved["act_id"] == act["id"] else None,
                "corrections": rows, "by_anchor": {r["anchor"]: r for r in rows},
                "preview": preview,
                "waiting": waiting,
                "lapsed": [r for r in rows if r["lapsed"]],
                "describe": C.describe, "read_row": C.read_row,
                "kind_labels": C.KIND_LABELS,
                "because_labels": C.because_labels(),
                "here": _without(here, *ONE_SHOT),
            },
        )

    def _preview(act, text, stored, path: str | None, asked: bool,
                 before: dict | None = None) -> dict:
        """The frame as it would read with the recorded corrections applied.

        Returns `{"subtree", "lapsed", "unavailable", "offered", "gone"}` -
        `gone` being the stored provisions of the frame the corrected reading
        no longer has, which a tree of what *is* there cannot show.  Reading a
        four-hundred-page PDF takes the better part of a minute, and paying it
        inside the request that merely opens the editor would make the first
        click look like a hang - so it is paid once, when asked for, and every
        press after that is a parse over the document already in hand.

        A document that cannot be read - a cache the file has gone from - is
        reported rather than quietly shown as "no changes", because "we could
        not look" and "nothing changed" are not the same answer.
        """
        empty = {"subtree": [], "lapsed": [], "unavailable": None, "offered": False,
                 "gone": []}
        if not stored:
            return empty
        held = documents.peek(text)
        if held is None and not asked:
            return {**empty, "offered": True}
        try:
            _payload, document = held or documents.read(
                settings, parse_act_id(act["eli"]), text)
        except Exception:  # noqa: BLE001 - a missing cache is not a crash
            # The exception's own text ("[Errno 2] No such file or directory")
            # is English and about paths; the reader needs what to do.
            return {**empty,
                    "unavailable": "Nie udało się otworzyć pliku PDF tego wydania, więc "
                                   "podglądu nie ma. Pobierz plik ponownie na karcie "
                                   "„Stan i działania”."}
        placement = C.locate(stored, document.lines)
        parsed = build_tree(document, fixes=placement)
        shown = None
        if path:
            # The frame itself where the corrected tree still has it; where a
            # correction removed it, the nearest unit above that survived -
            # so the preview shows the frame the table beside it is showing,
            # not the whole article it happens to sit in.
            around = [u for u in parsed.root.walk()
                      if u.path and (u.path == path or path.startswith(u.path + "/"))]
            shown = max(around, key=lambda u: len(u.path), default=None)
        kept = {u.citation for u in shown.walk()} if shown is not None else set()
        return {
            "subtree": [_shown(shown, before)] if shown is not None else [],
            "gone": [c for c in (before or {}) if c not in kept],
            "lapsed": [*placement.lapsed, *parsed.lapsed],
            "unavailable": None, "offered": False,
        }

    # ------------------------------------------------------------------ pages

    @router.get("/act/{publisher}/{year}/{position}/poprawka", response_class=HTMLResponse)
    def correction_view(request: Request, publisher: str, year: int, position: int,
                        jednostka: str | None = None, wiersz: int | None = None,
                        z: str | None = None, odcisk: str | None = None,
                        na: str | None = None, wydanie: str | None = None,
                        podglad: int = 0, blad: str | None = None,
                        zakres: str | None = None, szukaj: str | None = None,
                        zapisano: int | None = None):
        """A frame of the file's lines, with one of them open for correction.

        A frame rather than the provision, because a correction is most often
        a line that belongs next door, and a view built from one unit's own
        lines cannot show a line currently filed somewhere else - see
        `editing_window` for how large a frame is.  `zakres=artykul` widens it
        to the whole article.

        `wiersz` is which line is open; `z` and `odcisk` say which finding sent
        the operator here, and are written into whatever they record.
        `szukaj` finds a line by its words or a provision by its citation, for
        a visit that did not come from a finding.  `zapisano` is the
        correction just recorded, said back by name.
        """
        with get_db() as db:
            return _page(request, db, publisher, year, position,
                         na=na, wydanie=wydanie, jednostka=jednostka,
                         wiersz=wiersz, z=z, odcisk=odcisk,
                         podglad=bool(podglad), blad=blad,
                         zakres=zakres, szukaj=(szukaj or "").strip() or None,
                         zapisano=zapisano)

    @router.get("/act/{publisher}/{year}/{position}/poprawka/podglad",
                response_class=HTMLResponse)
    def correction_preview(request: Request, publisher: str, year: int, position: int,
                           jednostka: str | None = None, wiersz: int | None = None,
                           na: str | None = None, wydanie: str | None = None,
                           zakres: str | None = None):
        """The frame as it will read once the recorded corrections are carried in.

        Its own request, fetched by the editor after it has rendered, because
        the first one reads the file - the better part of a minute on a long
        act - and a page that waits that long before it shows anything looks
        like a hang.  Answers with the fragment alone; without the script the
        editor links here and the fragment is still readable on its own.
        """
        with get_db() as db:
            view = viewing(db, publisher, year, position, na, wydanie)
            act, text = view.act, view.text
            named = db.get_unit_by_path(text["id"], jednostka) if jednostka else None
            window = editing_window(db, text["id"],
                                    unit_id=named["id"] if named else None,
                                    ordinal=wiersz, whole_article=zakres == "artykul")
            rows = db.corrections_in_force(act["id"], "text", scope_key_of(text))
            frame = window["frame"]
            preview = _preview(act, text, [C.read_row(r) for r in rows],
                               frame["path"] if frame else None, True,
                               _stored_wording(db.get_subtree(frame["id"])) if frame else None)
            return templates.TemplateResponse(
                request, "_poprawka_podglad.html",
                {"preview": preview, "frame": frame, "subtree": window["subtree"],
                 "kind_labels": C.KIND_LABELS})

    @router.get("/act/{publisher}/{year}/{position}/poprawki", response_class=HTMLResponse)
    def corrections_view(request: Request, publisher: str, year: int, position: int,
                         na: str | None = None, wydanie: str | None = None,
                         stan: str | None = None):
        """Every correction on this act: what it says, and what became of it.

        Withdrawn and superseded rows are here too.  A correction somebody took
        back is part of what happened to this act, and a queue that showed only
        what is in force would be a picture of the present rather than a record.
        `stan` narrows the list to one of the states `STATES` names, with a
        count on each, because "which of these still need me" is the question
        the page is opened with.
        """
        with get_db() as db:
            view = viewing(db, publisher, year, position, na, wydanie)
            act = view.act
            rows = db.corrections_for_act(act["id"])
            texts = {scope_key_of(t): t for t in db.get_texts(act["id"])
                     if t["file_name"]}
            unified = db.unified_text(act["id"])
            readings = {r["id"]: db.correction_readings(r["id"]) for r in rows}
            states = {r["id"]: _state_of(r, readings[r["id"]]) for r in rows}
            counts = {key: sum(1 for s in states.values() if key in s) for key in STATES}
            shown = [r for r in rows if not stan or stan in states[r["id"]]]
            # A correction that stopped fitting is offered the line of today's file
            # that reads like the one it stood on (K21.1): a proposal, moved only when
            # a person presses the button.
            proposals: dict[int, dict] = {}
            lines_of: dict[int, list] = {}
            for r in shown:
                if not r["lapsed"] or r["withdrawn_at"] or r["scope"] != "text":
                    continue
                held = texts.get(r["scope_key"])
                if held is None:
                    continue
                if held["id"] not in lines_of:
                    lines_of[held["id"]] = list(db.get_source_lines(held["id"]))
                found = C.suggest_new_place(
                    C.read_row(r), [SimpleNamespace(text=ln["text"]) for ln in lines_of[held["id"]]])
                if found is not None:
                    row = lines_of[held["id"]][found[0]]
                    proposals[r["id"]] = {"ordinal": row["ordinal"], "page": row["page"],
                                          "text": row["text"], "ratio": found[1]}
            # The page of the file each correction stands on (K21.2), resolved from
            # its content anchor against today's lines, one pass per edition.
            sights = _sights(db, shown, texts, unified, lines_of)
            return templates.TemplateResponse(
                request, "poprawki.html",
                {
                    "proposals": proposals, "sights": sights,
                    "act": act, "text": view.text, "view": view,
                    "nav": nav(db, view, "/poprawki"),
                    "rows": shown, "all_rows": rows, "texts": texts,
                    "stan": stan, "states": STATES, "counts": counts,
                    "state_of": states,
                    "opens": {r["id"]: _editor_link(db, r, texts, unified) for r in rows},
                    "summary": db.correction_summary(act["id"]),
                    "readings": readings,
                    "describe": C.describe, "read_row": C.read_row,
                    "caught_up": C.caught_up,
                    "kind_labels": C.KIND_LABELS,
                    "because_labels": C.because_labels(),
                    "scope_labels": scope_labels(),
                },
            )

    # ------------------------------------------------------------- mutations

    @router.post("/act/{publisher}/{year}/{position}/poprawki/przenies")
    def move_correction(publisher: str, year: int, position: int,
                        poprawka: int = Form(...), wiersz: int = Form(...)):
        """Move a correction that stopped fitting onto the line proposed for it (K21.1).

        A new row, never an edit: the old one is withdrawn and the new one names no
        predecessor by anchor, so both stay on file with the reason they differ.
        """
        with get_db() as db:
            act, _text = act_or_404(db, publisher, year, position)
            old = next((r for r in db.corrections_for_act(act["id"]) if r["id"] == poprawka), None)
            if old is None or old["scope"] != "text":
                raise HTTPException(404, "Nie ma takiej poprawki.")
            held = next((t for t in db.get_texts(act["id"])
                         if t["file_name"] and scope_key_of(t) == old["scope_key"]), None)
            if held is None:
                raise HTTPException(404, "Nie ma pliku, na który wskazuje ta poprawka.")
            lines = list(db.get_source_lines(held["id"]))
            target = next((ln for ln in lines if ln["ordinal"] == wiersz), None)
            if target is None:
                raise HTTPException(404, "Nie ma takiego wiersza.")
            before = next((ln["text"] for ln in lines if ln["ordinal"] == wiersz - 1), "")
            after = next((ln["text"] for ln in lines if ln["ordinal"] == wiersz + 1), "")
            db.save_correction(
                act["id"], scope=old["scope"], scope_key=old["scope_key"], kind=old["kind"],
                anchor=C.anchor_of(target["text"]), value=old["value"],
                guard=C.guard_of(before, after), ordinal_hint=wiersz, slot=old["slot"],
                parser_read={"text": C.normalise(target["text"])}, citation=old["citation"],
                note=f"przeniesiona z poprawki nr {old['id']}, bo przestała pasować do pliku (K21.1)",
                author=old["author"])
            db.withdraw_correction(old["id"])
        return RedirectResponse(f"/act/{publisher}/{year}/{position}/poprawki", status_code=303)

    @router.post("/act/{publisher}/{year}/{position}/poprawka/zapisz")
    def save_correction(request: Request, publisher: str, year: int, position: int,
                        przycisk: str = Form(...), wiersz: int = Form(-1),
                        wartosc: str = Form(""), slot: str = Form("text"),
                        jednostka: str = Form(""), uwaga: str = Form(""),
                        z: str = Form(""), odcisk: str = Form(""),
                        powod: str = Form(""), na: str = Form(""),
                        wydanie: str = Form(""), inny_zakres: str = Form(""),
                        back: str = Form("")):
        """Record one thing the operator said about one line, or one unit.

        Checked before it is written, and refused by name rather than stored to
        fail later: a marker that is not a marker, a provision this version does
        not have, or a wording for a unit that is not there.  The refusal is the
        same sentence the page would have shown after the fact, which is the
        contract a module's own verdict routes already keep.

        `inny_zakres` (`scope|key`) corrects what a module holds instead of a
        version of this act (`Module.correction_scopes`), which says what it
        accepts there - a module that reads lines into something other than
        provisions has no tree to move anything around in - and that is
        checked rather than assumed.
        """
        kind = BUTTONS.get(przycisk)
        if kind is None:
            raise HTTPException(400, "Nieznana czynność — odśwież stronę edytora i spróbuj jeszcze raz.")
        value = FIXED_VALUE.get(przycisk, wartosc.strip())
        # The edition being corrected, from the form or - where a form did not
        # carry it - from the action's own query string, which `nav.url` puts
        # there on every form this page renders.  Two of the three forms used
        # to send neither, and a correction made while reading one edition was
        # silently recorded against the default one.
        na = na or request.query_params.get("na", "")
        wydanie = wydanie or request.query_params.get("wydanie", "")
        with get_db() as db:
            if inny_zakres:
                act, _primary = act_or_404(db, publisher, year, position)
                # A line of something a module holds, checked by the module
                # that has it.
                scope, _bar, scope_key = inny_zakres.partition("|")
                entry = scope_entry(scope)
                refusal, payload = (entry["check"](db, scope_key, kind, value, wiersz)
                                    if entry is not None else (NO_SUCH_SCOPE, {}))
            else:
                view = viewing(db, publisher, year, position, na or None, wydanie or None)
                act, text = view.act, view.text
                refusal, payload = _checked(db, text, kind, value, slot, wiersz, jednostka)
                scope, scope_key = "text", scope_key_of(text)
            if refusal:
                # What was typed goes back with the refusal, so the box it was
                # typed into is not found empty beside the sentence saying
                # what was wrong with it.
                return _back(back, refusal, wartosc=wartosc, przycisk=przycisk)
            made = db.save_correction(
                act["id"], scope=scope, scope_key=scope_key,
                kind=kind, anchor=payload["anchor"], guard=payload.get("guard"),
                ordinal_hint=payload.get("ordinal_hint"),
                slot=slot if kind == "unit_wording" else None,
                value=payload["value"], parser_read=payload["parser_read"],
                because_kind=z or None, because_fingerprint=odcisk or None,
                because_said=powod or None, citation=payload.get("citation"),
                note=uwaga.strip() or None,
            )
        return _back(back, None, zapisano=made)

    @router.post("/act/{publisher}/{year}/{position}/poprawka/cofnij")
    def withdraw(publisher: str, year: int, position: int,
                 poprawka: int = Form(...), back: str = Form("")):
        """Take a correction back.

        Sets a date; deletes nothing.  What was decided about this fragment,
        and that somebody changed their mind, both stay on file - see
        `db/corrections.py`.
        """
        with get_db() as db:
            act_or_404(db, publisher, year, position)
            db.withdraw_correction(poprawka)
        return _back(back, None)

    @router.post("/act/{publisher}/{year}/{position}/poprawka/zastosuj")
    def apply_corrections(publisher: str, year: int, position: int,
                          na: str = Form(""), wydanie: str = Form(""),
                          back: str = Form("")):
        """Read this edition again with everything recorded so far on it.

        A job, because it rebuilds the edition: its units, source lines, checks,
        differences and identity pairings are all written again.  One act, one
        downloader - a second request for an act already being worked on
        watches the run in progress rather than starting a second.
        """
        from ... import jobs

        with get_db() as db:
            view = viewing(db, publisher, year, position, na or None, wydanie or None)
            act, text = view.act, view.text
            reference = f"{publisher}/{year}/{position}"
            claim = db.claim_run(reference, act["eli"], None, kind="update",
                                 act_id=act["id"], job="poprawka",
                                 target=jobs.target_of(reference))
            if not claim.started:
                return deps.already_running(claim)
            jobs.start_correction_job(
                settings, claim.run_id, reference,
                text_type=text["text_type"], file_name=text["file_name"],
                variant="nanieś poprawki")
        return RedirectResponse(f"/importy/{claim.run_id}", status_code=303)

    return router


# --------------------------------------------------------------------------- #
# checking what was typed, before any of it is stored
# --------------------------------------------------------------------------- #

#: Said back to the operator, in the words the page uses.
NO_LINE = "Nie wskazano wiersza."
NO_SUCH_LINE = "Tego wiersza nie ma już w tym wydaniu."
NOT_A_MARKER = "„{value}” to nie oznaczenie przepisu — wpisz np. „pkt 2”."
NOT_A_PROVISION = "„{value}” nie jest przepisem tego wydania."
EMPTY_WORDING = "Brzmienie jest puste — wpisz treść albo cofnij poprawkę."
NO_UNIT = "Nie wskazano przepisu."


def _checked(db, text, kind: str, value: str, slot: str, ordinal: int,
             path: str) -> tuple[str | None, dict]:
    """Either the reason this cannot be recorded, or what to record.

    Everything that can be settled before writing is settled here, because a
    correction stored and found impossible at the next parse is a correction
    that looks accepted and is not.
    """
    if kind == "unit_wording":
        unit = db.get_unit_by_path(text["id"], path) if path else None
        if unit is None:
            return NO_UNIT, {}
        if not value:
            return EMPTY_WORDING, {}
        column = {"intro": "intro_text", "outro": "outro_text"}.get(slot, "text")
        was = unit[column] if column in unit.keys() else None
        return None, {
            "anchor": C.anchor_of(was), "value": value,
            "citation": unit["citation"],
            "parser_read": {"text": was or "", "goes_to": unit["citation"]},
        }

    if ordinal is None or ordinal < 0:
        return NO_LINE, {}
    rows = {r["ordinal"]: r for r in db.get_source_lines_in_spans(
        text["id"], [(ordinal - 1, ordinal + 1)])}
    line = rows.get(ordinal)
    if line is None:
        return NO_SUCH_LINE, {}
    units = {r["id"]: r for r in db.get_units(text["id"])}

    if kind == "line_opens" and value and marker_named(value) is None:
        return NOT_A_MARKER.format(value=value), {}
    citation = None
    if kind in ("line_goes_to", "line_interlude"):
        named = db.node_named(text["id"], value)
        if named is None or not steps_named(named["citation"] or ""):
            return NOT_A_PROVISION.format(value=value), {}
        if kind == "line_interlude":
            # Something has to be interrupted: a provision with no item yet has
            # no "between".  The builder refuses it too, but only at the next
            # parse, which is too late to say so beside the form.
            parents = {u["parent_id"] for u in units.values()}
            if not any(u["id"] in parents for u in units.values()
                       if u["citation"] == named["citation"]):
                return C.NO_ENUMERATION.format(value=value), {}
        # Stored as the citation, never as the path: the builder matches a
        # correction against the units it has open, and those it knows by
        # their markers.  One form in the database, whichever the operator
        # typed - the same normalising `node_named` already does for the
        # identity queue.
        citation = named["citation"]
        value = citation

    opened = [units[i] for i in _opened(line) if i in units]
    return None, {
        "anchor": C.anchor_of(line["text"]),
        "guard": C.guard_of(_text_of(rows.get(ordinal - 1)),
                            _text_of(rows.get(ordinal + 1))),
        "ordinal_hint": ordinal,
        "value": value,
        "citation": citation or (units[line["unit_id"]]["citation"]
                                 if line["unit_id"] in units else None),
        "parser_read": {
            "text": C.normalise(line["text"]),
            "opens": " ".join(u["citation"] or u["label"] or "" for u in opened).strip(),
            "goes_to": (units[line["unit_id"]]["citation"]
                        if line["unit_id"] in units else ""),
            "role": line["role"],
        },
    }


NO_SUCH_SCOPE = "Tej poprawki nie obsługuje żaden włączony moduł."


def scope_entry(scope: str):
    """What a correction outside a version of this act is checked and linked
    by - `{"check": ..., "link": ..., "label": ...}` - from whichever module
    offers the scope, or `None`."""
    from ... import modules

    for offered in modules.loaded("correction_scopes"):
        if scope in offered:
            return offered[scope]
    return None


def scope_labels() -> dict[str, str]:
    """What each scope a module offers is called, for the list of corrections."""
    from ... import modules

    return {scope: entry["label"] for offered in modules.loaded("correction_scopes")
            for scope, entry in offered.items()}


def _opened(line) -> list[int]:
    from ...diffing import load_opened

    return list(load_opened(line["opened_ids"]))


def _text_of(row) -> str:
    return (row["text"] or "") if row is not None else ""


#: Query parameters that describe the *last* press, not the page: carried back
#: once and dropped before the next, or a second save would still be saying
#: the first one's refusal.
ONE_SHOT = ("blad", "zapisano", "wartosc", "przycisk")


def _without(url: str, *names: str) -> str:
    """`url` with these query parameters removed, its fragment kept."""
    parts = urlsplit(url)
    kept = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if k not in names]
    return urlunsplit(parts._replace(query=urlencode(kept, quote_via=quote)))


def _back(back: str, refusal: str | None, **said: Any):
    """Back where the form was, carrying what the press said.

    The fragment survives - `#w3650` is what brings the reviewer back to the
    line they were on rather than to the top of a table four hundred rows
    long - and whatever the previous press said is dropped first.
    """
    parts = urlsplit(_without(safe_back(back, "/"), *ONE_SHOT))
    query = parse_qsl(parts.query, keep_blank_values=True)
    if refusal:
        query.append(("blad", refusal))
    query.extend((k, str(v)) for k, v in said.items() if v not in (None, ""))
    return RedirectResponse(urlunsplit(parts._replace(query=urlencode(query, quote_via=quote))),
                            status_code=303)


def _first_line_of(db, unit) -> int | None:
    """The line a provision begins on: the one that opened it, else its first."""
    from ...diffing import load_opened

    rows = db.get_source_lines_for_units([unit["id"]])
    for row in rows:
        if unit["id"] in load_opened(row["opened_ids"]):
            return row["ordinal"]
    return rows[0]["ordinal"] if rows else None


#: The queue's filters, in the words the page uses for a correction's state.
#: One correction can be in two at once - "działa" and "już niepotrzebna" -
#: because the second is a finding about the first rather than a state of
#: its own.
STATES = {
    "czeka": "czeka na przebudowę",
    "dziala": "działa",
    "przestala": "przestała pasować",
    "niepotrzebna": "już niepotrzebna",
    "cofnieta": "cofnięta",
}


def _state_of(row, readings) -> set[str]:
    if row["withdrawn_at"]:
        return {"cofnieta"}
    if row["lapsed"]:
        return {"przestala"}
    found = {"czeka"} if not row["applied_at"] else {"dziala"}
    latest = readings[-1] if readings else None
    if latest is not None and latest["parser_read"]:
        if C.caught_up(C.read_row(row), json.loads(latest["parser_read"])):
            found.add("niepotrzebna")
    return found


def _edition_params(text, unified) -> dict[str, Any]:
    """The query that names one edition of the act, as every view takes it."""
    if unified is not None and text["id"] == unified["id"]:
        return {"wydanie": CURRENT_EDITION}
    if text["kind"] is None:
        return {"wydanie": text["text_type"]}
    if text["valid_from"]:
        return {"na": text["valid_from"]}
    return {}


def _sights(db, rows, texts: dict, unified, lines_of: dict[int, list]) -> dict[int, dict]:
    """Where in the PDF each text correction stands today (K21.2).

    A correction keeps a content anchor, not a page, so the page is found the
    way the parser finds it: the anchor is matched against the lines of the
    edition's file as it is now (`corrections.locate`, once per edition, with
    the same neighbourhood and nearest-line rules).  A correction that does not
    match is given the sentence saying so instead of a guess, because a frame
    opened on the wrong page would look like evidence.  Lines are read once per
    edition and shared with the K21.1 proposals through `lines_of`.

    Each value is `{"text", "line", "params"}` for a line found, or
    `{"why": sentence}`; a correction with no entry has no line to show (a
    wording correction, or one on something a module holds).
    """
    by_edition: dict[int, list] = {}
    for r in rows:
        held = texts.get(r["scope_key"]) if r["scope"] == "text" else None
        if held is not None and r["kind"] != "unit_wording":
            by_edition.setdefault(held["id"], []).append((r, held))
    sights: dict[int, dict] = {}
    for text_id, group in by_edition.items():
        if text_id not in lines_of:
            lines_of[text_id] = list(db.get_source_lines(text_id))
        lines = lines_of[text_id]
        fixes = [C.read_row(r) for r, _ in group]
        placed = C.locate(fixes, [SimpleNamespace(text=ln["text"]) for ln in lines])
        where = {id(fix): index for index, found in placed.by_index.items() for fix in found}
        why = {id(fix): reason for fix, reason in placed.lapsed}
        for (r, held), fix in zip(group, fixes):
            index = where.get(id(fix))
            if index is None:
                sights[r["id"]] = {"why": why.get(id(fix)) or r["lapsed"]
                                   or "poprawka nie znalazła swojego wiersza w pliku"}
            else:
                sights[r["id"]] = {"text": held, "line": lines[index],
                                   "params": _edition_params(held, unified)}
    return sights


def _editor_link(db, row, texts: dict, unified) -> str | None:
    """Where "otwórz w edytorze" takes a correction: its own edition, its line.

    The edition the correction was made on, not the one the queue happens to
    be read on - they differ whenever an act has more than one - and the
    provision where the line alone cannot say, which is a wording correction:
    it has no line.  A correction of a line a module holds has no place in
    this editor at all, and goes to the page of the module that holds it.
    """
    entry = scope_entry(row["scope"])
    if entry is not None:
        return entry["link"](row["scope_key"])
    text = texts.get(row["scope_key"])
    if text is None:
        return None
    params: dict[str, Any] = _edition_params(text, unified)
    if row["kind"] == "unit_wording" and row["citation"]:
        named = db.node_named(text["id"], row["citation"])
        if named is not None:
            params["jednostka"] = named["path"]
    fragment = ""
    if row["ordinal_hint"] is not None:
        params["wiersz"] = row["ordinal_hint"]
        fragment = f"#w{row['ordinal_hint']}"
    return "/poprawka?" + urlencode(params) + fragment


#: How many lines a search lists before it asks for more words.
FOUND_LIMIT = 30


def _found(db, text, needle: str) -> dict:
    """What `szukaj` names: a provision by its citation, or lines by their words.

    A citation first, because "art. 15 ust. 1za" typed into the box means the
    provision and not every line quoting it; the words otherwise, case- and
    space-insensitively, because the PDF's line breaks fall anywhere.
    """
    unit = db.node_named(text["id"], needle)
    if unit is not None:
        unit = db.get_unit_by_path(text["id"], unit["path"])
        return {"unit": unit, "lines": [], "more": False}
    rows = db.find_source_lines(text["id"], needle, limit=FOUND_LIMIT + 1)
    return {"unit": None, "lines": rows[:FOUND_LIMIT], "more": len(rows) > FOUND_LIMIT}


def _shown(unit, before: dict | None = None) -> dict:
    """A parsed subtree as plain nesting, for the preview to render.

    Deliberately not the `Node` the stored pages use.  The preview's tree
    exists only in memory - it has no row ids, no history and nothing to
    approve - and giving it fake ones so that `_units.html` would accept it
    would be inventing exactly the identifiers this whole design refuses to
    write down before a person has agreed to the change.

    `before` is the stored text by citation.  Against it each node says
    whether the corrections make it `new` or `changed`, because a preview
    that looks like the tree beside it everywhere but one word asks the
    reviewer to find that word themselves.
    """
    wording = (unit.intro_text or "", unit.text or "", unit.outro_text or "")
    change = None
    if before is not None:
        was = before.get(unit.citation)
        if was is None:
            change = "new"
        elif _squashed(was) != _squashed(wording):
            change = "changed"
    return {
        "label": unit.label,
        "marker": unit.label_inline(),
        "citation": unit.citation,
        "heading": unit.heading,
        "intro": unit.intro_text,
        "text": unit.text,
        "outro": unit.outro_text,
        "corrected": unit.corrected,
        "change": change,
        "children": [_shown(child, before) for child in unit.children],
    }


def _squashed(wording) -> tuple[str, ...]:
    return tuple(" ".join((part or "").split()) for part in wording)


def _stored_wording(rows) -> dict:
    """The stored text of these units by citation, as `_shown` compares it."""
    return {r["citation"]: (r["intro_text"] or "", r["text"] or "", r["outro_text"] or "")
            for r in rows if r["citation"]}
