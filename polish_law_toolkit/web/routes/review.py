"""Is the import right?  The checks, the differences, and approving them.

One of the routers `create_app` mounts; `web/deps.py` says why they are
built by a factory rather than declared at module level.
"""

from __future__ import annotations

import re
from urllib.parse import urlencode
from typing import Any

from fastapi import APIRouter, Form, Request
from fastapi import HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from ...diffing import (CHECK_KINDS, DIFF_GROUPS, EXPLAINED_GROUPS, GROUP_LABELS,
                        KIND_LABELS, WHY, group_of)
from ...diffing.kind_help import all_kind_explanations, all_kind_help
from ... import modules
from ...db import Database
from ...evidence import checks_with_items, numbering_evidence, orphan_lines
from ..deps import Deps
from ..navigation import act_or_404, nav, safe_back, text_extras, viewing
from ..paging import Page
from ...pdf.highlight import annotate_omitted, colour_of
from ..rendering import _diff_context, eksport
from .corrections import OUTSIDE_THE_TEXT, ROLE_LABELS
from .files import saved_pdf


#: The rules that set a line aside (K1.3b), as the view names them.
RULE_LABELS = {
    "furniture_repeat": "powtarza się przy krawędzi stron (mebel)",
    "running_head": "nagłówek bieżący strony", "running_foot": "stopka strony",
    "footnote_zone": "strefa przypisów", "margin_column": "kolumna not na marginesie",
    "small_at_edge": "drobny druk przy górnej krawędzi",
    "before_act": "przed początkiem ustawy", "after_act": "po końcu ustawy (następny akt tego numeru)", "outside_position": "inny akt tego numeru Dziennika",
    "": "reguła nieznana — wczytaj ponownie",
}


_DIGITS = re.compile(r"\d+")


def pattern_fingerprint(rule: str, pattern: str) -> str:
    """What a verdict on a set-aside pattern is keyed on (K1.3e): the rule and the
    shape, not the line - so it outlives the re-import that renumbers every line."""
    import hashlib
    return "pominiete:" + hashlib.sha256(f"{rule}{pattern}".encode()).hexdigest()[:32]


def _patterns(lines) -> list[dict]:
    """Lines that differ only in their digits, as one pattern (K1.3c).

    "Dziennik Ustaw – 12 – Poz. 86" and "Dziennik Ustaw – 13 – Poz. 86" are one
    thing printed six hundred times.  A pattern is listed once with how many
    times and on which pages, rarest first: a line that is *not* in the shape of
    its neighbours is the one most likely to be text and not furniture.
    """
    found: dict[str, dict] = {}
    for line in lines:
        key = _DIGITS.sub("#", (line["text"] or "").strip())
        group = found.setdefault(key, {"pattern": key, "count": 0, "pages": [], "first": line})
        group["count"] += 1
        if line["page"]:
            group["pages"].append(line["page"])
    return sorted(found.values(), key=lambda g: (g["count"], g["pattern"]))


def g_rule(line) -> str:
    """The rule that set a line aside, or empty when it was not recorded."""
    return (line["set_aside_by"] or "") if "set_aside_by" in line.keys() else ""


def _by_rule(lines) -> list[dict]:
    """Lines of one role, grouped by the rule that set them aside, biggest group last
    so a rare rule - the likelier mistake - stands first."""
    groups: dict[str, list] = {}
    for line in lines:
        groups.setdefault((line["set_aside_by"] or "") if "set_aside_by" in line.keys() else "", []).append(line)
    return [{"rule": r, "label": RULE_LABELS.get(r, r), "lines": ls}
            for r, ls in sorted(groups.items(), key=lambda kv: len(kv[1]))]


def omitted_lines(db, text_id: int) -> list:
    """The stored lines the page and the marked PDF both list: set aside, and
    worth a look (blank lines and the title block are not)."""
    shown = OUTSIDE_THE_TEXT - {"blank", "title_block"} | {"orphan"}
    return [line for line in db.get_source_lines(text_id) if line["role"] in shown]


def router(deps: Deps) -> APIRouter:
    settings = deps.settings
    templates = deps.templates
    get_db = deps.get_db
    router = APIRouter()

    @router.get("/act/{publisher}/{year}/{position}/pominiete", response_class=HTMLResponse)
    def skipped_view(request: Request, publisher: str, year: int, position: int,
                     rola: str | None = None, na: str | None = None,
                     wydanie: str | None = None):
        """What the import read and did not put into a provision, grouped by why.

        The completeness check says a number of lines went elsewhere; a number
        nobody can look at is one to take on trust.  Here every such line is
        listed under the role the parser gave it - running head, footnote, margin,
        front matter, signature, hand-skipped, nowhere - with its page and a link
        that opens the PDF on it, so 600 running heads can be passed over in one
        look and the single line that was not one stands out.
        """
        with get_db() as db:
            view = viewing(db, publisher, year, position, na, wydanie)
            text = view.text
            groups: dict[str, list] = {}
            omitted = omitted_lines(db, text["id"])
            for line in omitted:
                groups.setdefault(line["role"], []).append(line)
            # Acts imported before boxes were recorded cannot be marked in the PDF.
            unmarked = sum(1 for l in omitted if not l["page"] or l["bbox_x1"] is None)
            approved = db.approved_fingerprints(view.act["id"])
            ordered = sorted(groups.items(), key=lambda kv: (kv[0] != "orphan", -len(kv[1])))
            return templates.TemplateResponse(
                request, "pominiete.html",
                {"act": view.act, "text": text, "view": view, "nav": nav(db, view, "/pominiete", export_mode=eksport(request)),
                 "groups": [{"role": r, "label": ROLE_LABELS.get(r, r), "lines": ls,
                             "pages": sorted({l["page"] for l in ls if l["page"]}),
                             "rules": _by_rule(ls),
                             "patterns": [{**p, "fingerprint": pattern_fingerprint(g_rule(p["first"]), p["pattern"]),
                                           "approved": pattern_fingerprint(g_rule(p["first"]), p["pattern"]) in approved}
                                          for p in _patterns(ls)]}
                            for r, ls in ordered],
                 "rola": rola, "unmarked": unmarked,
                 "colours": {r: "#%02x%02x%02x" % tuple(round(c * 255) for c in colour_of(r))
                             for r, _ in ordered}},
            )

    @router.get("/act/{publisher}/{year}/{position}/pominiete/pdf")
    def skipped_pdf(publisher: str, year: int, position: int,
                    na: str | None = None, wydanie: str | None = None):
        """The version's own PDF with a box on every omitted line.

        Built from the saved copy and the stored lines, never a download.  Kept
        on disk under the hash of both, so a re-read (other lines) or a new file
        makes its own entry and an unchanged one is not rebuilt per click.
        """
        import hashlib

        with get_db() as db:
            view = viewing(db, publisher, year, position, na, wydanie)
            payload = saved_pdf(db, settings, view.act, view.text)
            if payload is None:
                raise HTTPException(
                    404, "Pliku PDF tej wersji nie ma na dysku - pobierz go jeszcze raz.")
            lines = omitted_lines(db, view.text["id"])
        key = hashlib.sha256(payload)
        for line in lines:
            key.update(repr((line["page"], line["bbox_x0"], line["bbox_y0"], line["bbox_x1"],
                             line["bbox_y1"], line["role"], line["set_aside_by"],
                             line["text"])).encode())
        cached = settings.root / "pominiete" / f"{key.hexdigest()}.pdf"
        if cached.exists():
            marked = cached.read_bytes()
        else:
            marked, _ = annotate_omitted(
                payload, lines, lambda l: ROLE_LABELS.get(l["role"], l["role"]) + " — "
                + RULE_LABELS.get(g_rule(l), g_rule(l)))
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_bytes(marked)
        name = (view.text["file_name"] or "akt.pdf").removesuffix(".pdf") + "-pominiete.pdf"
        return Response(content=marked, media_type="application/pdf", headers={
            "Content-Disposition": f'inline; filename="{name}"',
            "Cache-Control": "private, no-cache"})

    @router.post("/act/{publisher}/{year}/{position}/pominiete/zatwierdz")
    def approve_skipped(publisher: str, year: int, position: int,
                        fingerprint: str = Form(...), cofnij: str = Form(""),
                        na: str | None = Form(None), wydanie: str | None = None):
        """Settle a whole pattern of set-aside lines at once (K1.3e)."""
        with get_db() as db:
            act, _text = act_or_404(db, publisher, year, position)
            if cofnij:
                db.unapprove_diff(act["id"], fingerprint)
            else:
                db.approve_diffs(act["id"], [fingerprint], kind="pominiete",
                                 note="wzorzec pominiętych wierszy uznany za meble")
        query = urlencode({k: v for k, v in (("na", na), ("wydanie", wydanie)) if v})
        return RedirectResponse(f"/act/{publisher}/{year}/{position}/pominiete"
                                + (f"?{query}" if query else ""), status_code=303)

    @router.get("/act/{publisher}/{year}/{position}/cytaty", response_class=HTMLResponse)
    def quotations_view(request: Request, publisher: str, year: int, position: int,
                        na: str | None = None, wydanie: str | None = None):
        """Every citation that had to be broken, from its first line to its last (K10.1).

        A „…” the typesetting never closed hides every header after it, so the
        question is always the same: what stood between the opening and the
        break, and did any of it look like a provision?  Each run is shown with
        every line it covered, the headers it held back first, and the file open
        on its first line.
        """
        from ...graph import read_source_lines
        from ...parsing.markers import OwnArticleColumn
        from ...text import QuoteSpan

        with get_db() as db:
            view = viewing(db, publisher, year, position, na, wydanie)
            text = view.text
            lines = sorted(read_source_lines(db, text["id"]), key=lambda ln: ln.ordinal)
            span = QuoteSpan(OwnArticleColumn())
            open_at: dict[str, int] = {}
            inside: list = []
            runs = []
            for line in lines:
                if line.role in ("footnote", "margin", "running_head"):
                    continue
                before = len(span.healed_runs)
                span.step((line.text or "").strip(), page=line.page, x0=line.x0)
                if span.opened_before or (span.balance > 0 and not inside):
                    inside.append(line)
                if len(span.healed_runs) > before:
                    record = span.healed_runs[-1]
                    runs.append({"record": record, "lines": inside[:400],
                                 "first": inside[0] if inside else line, "broken": line})
                    inside = []
                elif span.balance == 0:
                    inside = []
            return templates.TemplateResponse(
                request, "cytaty.html",
                {"act": view.act, "text": text, "view": view, "nav": nav(db, view, "/cytaty", export_mode=eksport(request)),
                 "runs": runs, "left_open": span.left_open},
            )

    def _summary(db, view) -> dict[str, Any]:
        """What `/kontrola` says about one version before any single difference.

        The checks, the three counts of the differences and the two sides that
        were compared - and nothing that needs a card per finding.  Those are
        on `/roznice`; this page used to carry both, one under the other, and a
        reader who wanted to know whether the import was sound had to scroll
        past thirty checks to reach the counts, or past the counts to reach
        ninety-eight cards.
        """
        act, text = view.act, view.text
        extras: dict = {}
        for contribute in modules.loaded("check_page_extras"):
            extras.update(contribute(db, settings, text["id"], None))
        return {
            "act": act, "text": text, "view": view,
            "karty": _tabs(db.diff_verdicts(text["id"]), None)["karty"],
            "tab_labels": TAB_LABELS,
            "checks": checks_with_items(db, act["id"], text["id"]),
            # Which two things this page's verdicts are about.  A version
            # nobody published has no file, so for it these name the base
            # version it was built from and the interval its accuracy was
            # actually measured over - see `_zestawienie.html`.
            "unit_count": len(db.get_units(text["id"])),
            **text_extras(db, text, view),
            "kind_labels": KIND_LABELS, "kind_help": all_kind_help(),
            "kind_explain": all_kind_explanations(),
            # Whatever the modules add to the summary - a check they run on
            # request offers itself here, where a person decides it is worth
            # running again.
            **extras,
        }

    def _differences(db, view, *, kind: str | None, pending: int, jednostka: str | None,
                     karta: str | None, widok: str, strona: int, na_stronie: int,
                     export: bool) -> dict[str, Any]:
        """The differences of one version, a tab of them at a time, paged.

        `karta` narrows the list as well as the table of kinds above it: the
        tabs used to switch only the table, so "Wymaga uwagi (46)" sat over a
        list of all ninety-eight.  An export with no tab asked for gets every
        difference - it is handed to someone with no other way to reach a
        filtered view or a next page.
        """
        act, text = view.act, view.text
        # "orphan" is not a `kind` of difference: it is the finding
        # `orphan_lines` counts and had no view at all.  The lines are on
        # file with their page and their position on it, and the machinery
        # that opens a PDF at a passage already exists for differences -
        # so the same card is built from a source line instead.  Until
        # this, "47 wierszy poza jednostkami" was a number with no way
        # whatsoever to see which forty-seven.
        strays = orphan_lines(db, text["id"]) if kind == "orphan" else []
        # Like "orphan", not a `kind` of difference but a finding with no
        # view: `article_order` named two labels and could show nothing
        # else.  See `numbering_evidence`.
        breaks = (numbering_evidence(db, text["id"])
                  if kind == "article_order" else [])
        # Like the two above it: not a `kind` of difference but a
        # finding with a view of its own - the kinds a module gives one
        # (`Module.review_kinds`) and what it adds to this page
        # (`Module.check_page_extras`).
        extras: dict = {}
        for contribute in modules.loaded("check_page_extras"):
            extras.update(contribute(db, settings, text["id"], kind))
        every = db.get_diffs(text["id"])
        own_page_kinds = OWN_PAGE_KINDS + modules.review_kinds()
        diffs = ([] if kind in own_page_kinds
                 else db.get_diffs(text["id"], kind=kind) if kind else every)
        diffs_all = diffs
        tab = _chosen_tab(karta, kind, pending, diffs, export)
        if tab is not None and kind not in own_page_kinds:
            diffs = [d for d in diffs if _tab_of(d) == tab]
        if pending:
            diffs = [d for d in diffs if d["approved_at"] is None]
        if kind in CHECK_KINDS:
            # A view spanning several kinds lists them a group at a time,
            # so findings of one sort sit together and a wrong one stands
            # out against its neighbours - then in reading order within.
            diffs = sorted(diffs, key=lambda d: (group_of(d["kind"])[0], d["ordinal"]))
        units = {r["id"]: r for r in db.get_units(text["id"])}
        if jednostka:
            wanted = {u["id"] for u in units.values()
                      if u["path"] == jednostka}
            diffs = [d for d in diffs if d["unit_id"] in wanted]
        total = len(diffs)
        page = Page(total=total, number=strona, size=na_stronie)
        if not export:
            diffs = diffs[page.offset:page.offset + page.size]
        by_unit_rows = (db.get_diffs(text["id"], kind=kind) if kind else every)
        if tab is not None:
            by_unit_rows = [d for d in by_unit_rows if _tab_of(d) == tab]
        return {
            "act": act, "text": text, "view": view,
            "summary": every,
            **_tabs(every, tab),
            "why": WHY,
            "group_of": group_of,
            "group_labels": GROUP_LABELS,
            "checks": checks_with_items(db, act["id"], text["id"]),
            "unit_count": len(units),
            **text_extras(db, text, view),
            "diffs": diffs, "diff_total": total,
            "kind": kind, "pending_only": bool(pending),
            "own_page_kinds": own_page_kinds,
            "jednostka": jednostka, "page": page,
            "unit_named": units.get(next(
                (d["unit_id"] for d in diffs if d["unit_id"]), None)),
            "kind_labels": KIND_LABELS, "kind_help": all_kind_help(),
            "kind_explain": all_kind_explanations(),
            # What each source line was read as, in words: the stray
            # lines and the numbering evidence both used to print the
            # role's enum (`heading`, `text`) as it stood.
            "role_labels": ROLE_LABELS,
            "context": _diff_context(db, diffs, units, text["id"]),
            "strays": strays, "breaks": breaks,
            **extras,
            # How far one click reaches: an approval is keyed to the
            # content of a difference, so an identical one elsewhere
            # in the act is settled with it.
            "occurrences": db.diff_occurrences(act["id"]),
            # One defect, several checks (D-1): on a card, which *other*
            # kinds of finding stand on the same provision, so the page
            # shows one defect and says discreetly who else saw it.
            "also": _also_flagged(every if diffs else []),
            # A spot check of what the program explained itself (K2.6): a rule
            # nobody looks at can loosen unnoticed.  Twenty per kind, drawn with
            # a seed that is printed, so a second look sees the same twenty.
            "sample": (_explained_sample(diffs_all, text["id"])
                       if tab == "wyjasnione" and not kind else []),
            "sample_seed": text["id"],
            # One card per provision with every finding on it (K6.4, D-1): the
            # same defect lights several checks, and a person judges the
            # provision once.
            "widok": widok,
            "by_unit": _by_unit(by_unit_rows, pending) if widok == "przepis" else [],
        }

    @router.get("/act/{publisher}/{year}/{position}/kontrola", response_class=HTMLResponse)
    def review_view(request: Request, publisher: str, year: int, position: int,
                    na: str | None = None, wydanie: str | None = None,
                    export: bool = False, kind: str | None = None, pending: int = 0,
                    jednostka: str | None = None, karta: str | None = None,
                    widok: str = "", strona: int = 1, na_stronie: int = 25):
        """The summary of one version's kontrola: the checks and the counts.

        One version at a time, since each was read from its own PDF and has its
        own differences.  Without the date this is the version in force, which
        is what the act opens at.

        The differences themselves are on `/roznice`.  This address used to be
        that list, and every link that narrowed it - the ⚠ beside a provision,
        a check's "szczegóły", a bookmark - carried one of `LIST_PARAMS`; such
        an address is still asking for the list, so it is sent there.  Not in
        an export too: the export writes `/roznice` as a file of its own and
        points this page's links at it, so the summary is the summary there as
        well and carries no cards under it.
        """
        if any(p in request.query_params for p in LIST_PARAMS):
            path = request.url.path
            target = path[:-len("/kontrola")] + "/roznice"
            query = request.url.query
            return RedirectResponse(target + (f"?{query}" if query else ""), status_code=303)
        with get_db() as db:
            view = viewing(db, publisher, year, position, na, wydanie)
            context = _summary(db, view)
            return templates.TemplateResponse(
                request, "kontrola.html",
                {**context, "nav": nav(db, view, "/kontrola", export_mode=export),
                 "export_mode": export},
            )

    @router.get("/act/{publisher}/{year}/{position}/roznice", response_class=HTMLResponse)
    def differences_view(request: Request, publisher: str, year: int, position: int,
                         kind: str | None = None, pending: int = 0,
                         na: str | None = None, wydanie: str | None = None,
                         export: bool = False, jednostka: str | None = None,
                         karta: str | None = None, widok: str = "",
                         # Smaller than the usual page: each card carries a whole
                         # provision, its source lines and an embedded PDF.
                         strona: int = 1, na_stronie: int = 25):
        """Every difference between the PDF and the database, side by side.

        Paged, like every other review queue and unlike its own previous
        self, which cut the list off at two hundred cards and suggested
        narrowing the filter.  Two hundred cards is not a small page - each
        carries the whole containing provision, its source lines and an
        embedded PDF - and past them the evidence was simply unreachable,
        while "Zatwierdź wszystkie (3 400)" settled every one of them.

        `jednostka` narrows to one provision, which is what the ⚠ beside a
        provision in the reading view now asks for: the anchor it used to jump
        to only existed if that provision happened to fall in the first two
        hundred.
        """
        with get_db() as db:
            view = viewing(db, publisher, year, position, na, wydanie)
            context = _differences(
                db, view, kind=kind, pending=pending, jednostka=jednostka, karta=karta,
                widok=widok, strona=strona, na_stronie=na_stronie, export=export)
            return templates.TemplateResponse(
                request, "roznice.html",
                {**context, "nav": nav(db, view, "/roznice", export_mode=export),
                 "export_mode": export},
            )


    @router.post("/act/{publisher}/{year}/{position}/kontrola/approve")
    def approve(publisher: str, year: int, position: int,
                fingerprint: str = Form(""), kind: str = Form(""),
                note: str = Form(""), back: str = Form(""),
                na: str | None = Form(None), wydanie: str | None = None):
        """Record a judgement on one difference, or on a whole kind of them.

        `na` names the version the button was rendered on, and it has to:
        approving a *kind* collects the fingerprints of one `text_id`, and
        resolving the act through `primary_text` collected them from the
        version in force today instead - so "Zatwierdź wszystkie (N)" pressed
        on a 2015 version settled a different set of differences from
        the ones on screen, and the reader came back to an unchanged count.
        Read the same way `review_view` reads it, from the same `back` URL the
        form already carries.  `wydanie` (in the query, put there by `nav.url`)
        is read the same way, so the button on a rendition other than the
        current text settles that rendition's differences, not the current
        text's.
        """
        with get_db() as db:
            view = viewing(db, publisher, year, position, na, wydanie)
            act, text = view.act, view.text
            if kind:
                db.approve_kind(act["id"], text["id"], kind, note or None)
            elif fingerprint:
                db.approve_diffs(act["id"], [fingerprint], note=note or None)
        target = safe_back(back, f"/act/{publisher}/{year}/{position}/kontrola")
        return RedirectResponse(target, status_code=303)


    @router.post("/act/{publisher}/{year}/{position}/kontrola/unapprove")
    def unapprove(publisher: str, year: int, position: int,
                  fingerprint: str = Form(...), back: str = Form("")):
        with get_db() as db:
            act, _text = act_or_404(db, publisher, year, position)
            db.unapprove_diff(act["id"], fingerprint)
        target = safe_back(back, f"/act/{publisher}/{year}/{position}/kontrola")
        return RedirectResponse(target, status_code=303)


    @router.post("/act/{publisher}/{year}/{position}/kontrola/kontrola-zbadana")
    def approve_check(publisher: str, year: int, position: int,
                      fingerprint: str = Form(...), name: str = Form(""),
                      note: str = Form(""), back: str = Form("")):
        """Record that a person has looked into one failing check.

        Not "the check passes" - it does not, and the finding stays on the
        page.  It is the third state the report never had: examined.  Without
        it a version somebody had been through looked exactly like one nobody
        had opened, so twenty-one permanently red lines taught the reader to
        stop reading them - which is the opposite of what a check is for.
        """
        with get_db() as db:
            act, _text = act_or_404(db, publisher, year, position)
            db.approve_check(act["id"], fingerprint, name or None, note or None)
        target = safe_back(back, f"/act/{publisher}/{year}/{position}/kontrola")
        return RedirectResponse(target, status_code=303)


    @router.post("/act/{publisher}/{year}/{position}/kontrola/kontrola-cofnij")
    def unapprove_check(publisher: str, year: int, position: int,
                        fingerprint: str = Form(...), name: str = Form(""),
                        note: str = Form(""), back: str = Form("")):
        with get_db() as db:
            act, _text = act_or_404(db, publisher, year, position)
            db.unapprove_check(act["id"], fingerprint)
        target = safe_back(back, f"/act/{publisher}/{year}/{position}/kontrola")
        return RedirectResponse(target, status_code=303)

    return router


def _ocr_explained_view(db, act_id: int, items: list[dict], fingerprint: str | None) -> dict[str, Any]:
    """The OCR-based explanations for the template: grouped by reason, with the verdict.

    A handful of examples per reason are listed, the way every explained kind
    is sampled; the total says how many there are.  `approved` is the person's
    approval of exactly this list (`check_approvals`, keyed to its content), so
    a new OCR run with other words asks again.
    """
    by_reason: dict[str, list[dict]] = {}
    for item in items:
        by_reason.setdefault(item["why"], []).append(item)
    approved = db.approved_checks(act_id).get(fingerprint) if fingerprint else None
    return {
        "total": len(items), "fingerprint": fingerprint,
        "approved_at": approved["approved_at"] if approved else None,
        "groups": [{"why": why, "reason": rows[0]["reason"], "total": len(rows),
                    "pages": sorted({r["page"] for r in rows}), "examples": rows[:8]}
                   for why, rows in by_reason.items()],
    }


def _explained_sample(diffs, seed: int, per_kind: int = 20) -> list[dict]:
    """Up to `per_kind` explained differences of each kind, drawn reproducibly."""
    import random
    from ...diffing import EXPLAINED_BY_DEFAULT

    by_kind: dict[str, list] = {}
    for d in diffs:
        if d["kind"] in EXPLAINED_BY_DEFAULT:
            by_kind.setdefault(d["kind"], []).append(d)
    out = []
    for kind in sorted(by_kind):
        rows = by_kind[kind]
        drawn = random.Random(f"{seed}:{kind}").sample(rows, min(per_kind, len(rows)))
        out.append({"kind": kind, "total": len(rows), "rows": drawn})
    return out


def _by_unit(diffs, pending_only: bool) -> list[dict]:
    """The findings gathered under the provision they stand on, most findings first."""
    groups: dict[Any, list] = {}
    for d in diffs:
        if d["unit_id"] is None or (pending_only and d["approved_at"] is not None):
            continue
        groups.setdefault(d["unit_id"], []).append(d)
    cards = [{"unit_id": uid, "citation": rows[0]["citation"], "path": rows[0]["path"], "rows": rows}
             for uid, rows in groups.items()]
    return sorted(cards, key=lambda c: (-len(c["rows"]), c["citation"] or ""))


def _also_flagged(diffs) -> dict[Any, list[str]]:
    """`{unit_id: [kinds]}` for every provision that more than one kind of
    finding stands on."""
    kinds: dict[Any, list[str]] = {}
    for row in diffs:
        if row["unit_id"] is None:
            continue
        seen = kinds.setdefault(row["unit_id"], [])
        if row["kind"] not in seen:
            seen.append(row["kind"])
    return {unit: ks for unit, ks in kinds.items() if len(ks) > 1}


#: The three tabs of `/roznice`, in the order they stand.  By who has said
#: what about a difference, not by its kind: a kind the program explains is
#: still one a person may untick, and then it waits for that person like any
#: other; a kind that needs a person, once approved, has had one.  Sorting by
#: the kind's group put an approved finding under "Wymaga uwagi" for ever and
#: an unticked explanation under "Wyjaśnione", where nobody looks.
TABS = ("uwaga", "zatwierdzone", "wyjasnione")
TAB_LABELS = {"uwaga": "Wymaga uwagi",
              "zatwierdzone": "Zatwierdzone przez użytkownika",
              "wyjasnione": "Wyjaśnione przez program"}

#: `kind=` values that render a view of their own rather than narrowing the
#: list - findings that are not differences, so no tab can hold them.  The
#: modules add theirs (`Module.review_kinds`, `own_page_kinds`).
OWN_PAGE_KINDS = ("orphan", "article_order")

#: What narrows the list of differences.  `/kontrola` was once that list, so
#: an address carrying any of these is asking for `/roznice`.
LIST_PARAMS = ("kind", "karta", "jednostka", "widok", "pending", "strona", "na_stronie")


#: Kinds the program explains (`diffing.EXPLAINED_GROUPS`).  Not all of them
#: are ticked: the typesetting group's explanation is the kind itself
#: (`diffing.WHY`) and it never gets an approval row, so an unapproved one is
#: still explained.  What a person has unticked (`diff_rejections`) is an
#: objection instead, and waits for a person.
_EXPLAINED_KINDS = frozenset(
    kind for group_id, _heading, kinds in DIFF_GROUPS if group_id in EXPLAINED_GROUPS
    for kind in kinds)


def _tab_of(row) -> str:
    """Which tab one difference stands on - see `TABS`."""
    if row["approved_at"] is None:
        explained = row["kind"] in _EXPLAINED_KINDS and not row["rejected"]
        return "wyjasnione" if explained else "uwaga"
    return "wyjasnione" if row["note"] == Database.EXPLAINED_NOTE else "zatwierdzone"


def _chosen_tab(karta: str | None, kind: str | None, pending: int, diffs,
                export: bool) -> str | None:
    """The tab a request means, `None` for every difference at once.

    Asked for by name, that one.  A check's "szczegóły" names a kind and no
    tab, and landing on "Wymaga uwagi" when every finding of that kind was
    explained long ago would show an empty page under a link that promised
    twenty-three - so the first tab that has any of them.  An export with no
    tab is the whole list (see `_differences`).
    """
    if karta in TABS:
        return karta
    if export:
        return None
    if pending:
        return "uwaga"
    if kind and kind not in OWN_PAGE_KINDS + modules.review_kinds():
        held = {_tab_of(d) for d in diffs}
        return next((t for t in TABS if t in held), "uwaga")
    return "uwaga"


def _kind_rows(diffs) -> list[dict[str, Any]]:
    """`{kind, total, pending}` per kind, as `diff_summary` gives them, from rows in hand.

    Counted here rather than asked of the database, so that a tab's table is
    made of exactly the differences its list shows.
    """
    rows: dict[str, dict[str, Any]] = {}
    for d in diffs:
        row = rows.setdefault(d["kind"], {"kind": d["kind"], "total": 0, "pending": 0})
        row["total"] += 1
        row["pending"] += d["approved_at"] is None
    return sorted(rows.values(), key=lambda r: (-r["pending"], -r["total"]))


def _tabs(diffs, tab: str | None) -> dict[str, Any]:
    """The differences split three ways (Z3, Z8) - see `TABS` - each with its
    own count, never mixed, and the table of kinds for the tab shown.

    `diffs` need only carry `kind`, `approved_at` and `note`
    (`Database.diff_verdicts` is enough).  What the OCR alone explained
    (K18.1) is not here: it is not a difference of the import, and lives on
    the OCR tab with its own approval.  `tab=None` tables every difference, as
    an export does."""
    by_tab: dict[str, list] = {t: [] for t in TABS}
    for d in diffs:
        by_tab[_tab_of(d)].append(d)
    shown = by_tab[tab] if tab is not None else list(diffs)
    counts = {t: len(rows) for t, rows in by_tab.items()}
    return {"summary_groups": _summary_groups(_kind_rows(shown)),
            "karta": tab, "karty": counts, "tab_labels": TAB_LABELS}


def _summary_groups(summary) -> list[dict[str, Any]]:
    """The per-kind summary rows gathered into `DIFF_GROUPS`, in their order.

    Each group carries its own totals and the `kind=` value that reaches all
    of it (`grupa:<id>`), so the review page can offer a whole group - every
    line kept at a page's edge, say - to be looked through and settled at
    once, beside the rows of the kinds inside it.
    """
    groups: dict[str, dict[str, Any]] = {}
    for row in summary:
        position, group_id, heading = group_of(row["kind"])
        group = groups.setdefault(group_id, {
            "position": position, "id": group_id, "heading": heading,
            "filter": f"grupa:{group_id}" if group_id != "inne" else None,
            "total": 0, "pending": 0, "rows": []})
        group["total"] += row["total"]
        group["pending"] += row["pending"] or 0
        group["rows"].append(row)
    return sorted(groups.values(), key=lambda g: g["position"])
