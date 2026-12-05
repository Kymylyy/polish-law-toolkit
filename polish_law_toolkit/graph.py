"""The import pipeline, expressed as a LangGraph state graph.

    resolve → fetch_metadata → select_rendition → download
            → extract → correct → parse → validate → persist → verify

Every node either enriches the state or sets ``error``; a conditional edge after
each node short-circuits to the end so a failure is reported with the stage it
happened in rather than as a stack trace.  Keeping the stages explicit also
means a run can be inspected step by step - ``import_act(..., on_stage=...)``
sees the state after every node.

``validate`` is the cheap guard that runs *before* anything is written;
``verify`` runs *after*, reading the database back and checking it against the
PDF (see :mod:`polish_law_toolkit.verify`).

``correct`` stands between reading the file and reading its structure, because
three of the four things a person can correct are decisions ``build_tree``
takes as it goes rather than results it hands back - see
:mod:`polish_law_toolkit.corrections`.  It resolves each stored correction onto the line
it concerns and records what the parser made of that fragment *this* time,
which is the whole of the history mechanism: it happens at every parse, and
nothing has to remember to write it.
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, Sequence, TypedDict

from langgraph.graph import END, START, StateGraph

from . import modules
from .visual.run import record as record_visual
from .db import Database
from .eli_client import TEXT_TYPE_LABELS, EliClient, EliError, TextRendition, sha256
from .ids import ActId, ActIdError, parse_act_id
from .corrections import anchor_of, locate, parser_read_of, read_row
from .parsing import build_tree
from .pdf import extract_document
from .diffing import assignments_to_lines, load_opened
from .verify import (Report, verify_against_history, verify_corrections,
                     verify_text)
from .identity.assign import Assignment, assign_nodes
from .identity.chain import expected_predecessor

#: How many editorial units an act must yield before we trust the parse.
MIN_UNITS = 5

#: A body this short with at least one article is a genuinely short act - the
#: 2006 financing acts of three church schools are one or two articles long -
#: and a thin structure there is the act, not a layout the parser missed.  The
#: guard exists for the long file that yields almost nothing; a long body keeps
#: it exactly as before.
SHORT_ACT_BODY_LINES = 40


class ImportState(TypedDict, total=False):
    # input
    requested: str
    #: One ELI rendition code, or a ladder of them tried in order.  See
    #: `EliClient.pick_rendition` and `versions.build.VERSION_RENDITION_ORDER`.
    preferred_text_type: str | Sequence[str] | None
    max_pages: int | None
    #: Bypass a cached copy and re-fetch, even where one is already on disk.
    #: An act's own `U` rendition sits at a fixed URL and file name but is not
    #: a fixed file - the Kancelaria republishes it after every change.
    refresh: bool
    #: When a text belongs to a *different* act from the one it was fetched
    #: under: a publication of its own can carry a text that is a version of
    #: another act, and that is where it has to be stored.
    attach_to: dict | None
    #: Where the resulting text sits among that act's dated versions, if
    #: anywhere (`Database.place_version`).
    version: dict | None
    #: Whether the stored text becomes the one the act opens at.  `None`
    #: leaves it to the placement: a plain rendition becomes primary, a
    #: dated version does not (`mark_in_force` decides that one
    #: from the dates).  Given only by a caller re-reading a text that
    #: already has a standing to keep - see `reprocess`.
    primary: bool | None
    # working state
    act: ActId
    metadata: dict
    renditions: list[TextRendition]
    rendition: TextRendition
    payload: bytes
    document: Any
    #: A PDF already read, to be used instead of reading it again.  The editor
    #: holds one while an operator works on an act, so applying their
    #: corrections costs a parse rather than a minute.  The file itself is
    #: still read from the cache and hashed, so `act_texts.sha256` goes on
    #: being the digest of the bytes actually stored.
    document_in_hand: Any
    #: `corrections.Placement` - what a person corrected about this file,
    #: matched to the lines it concerns.
    fixes: Any
    #: What the parser made of each corrected fragment on *this* pass, by
    #: correction id.  Written to `correction_readings` in `persist`.
    parser_reads: dict
    parsed: Any
    # output
    act_db_id: int
    text_db_id: int
    unit_count: int
    identity: Assignment
    report: Report
    stats: dict
    warnings: Annotated[list[str], operator.add]
    error: str | None
    failed_stage: str | None


def _record_readings(db: Database, state: Any, parsed: Any, text_id: int) -> None:
    """Write down what became of every correction this parse replayed.

    Both outcomes are recorded, and that is the point.  A correction that
    applied leaves a row saying the parser still read the fragment the way it
    did when somebody disagreed with it; one that lapsed leaves a row saying
    when it stopped matching and why.  Neither is a log line that can be lost:
    it is the history the queue reads back, and the `corrections` check counts.
    """
    placement = state.get("fixes")
    if placement is None:
        return
    reads = state.get("parser_reads") or {}
    declined = {id(fix): why for fix, why in parsed.lapsed}
    for fix, why in placement.lapsed:
        db.record_reading(fix.id, outcome="lapsed", text_id=text_id,
                          parser_read=reads.get(fix.id), why=why)
    for fix in placement.placed:
        why = declined.get(id(fix))
        db.record_reading(fix.id, outcome="lapsed" if why else "applied",
                          text_id=text_id, parser_read=reads.get(fix.id), why=why)


def _wording_read(root: Any, fix: Any) -> dict:
    """What the parser made of the unit a `unit_wording` correction overrides.

    Keyed the same way the correction is - on the wording itself - so where
    the parser has come to read the passage differently there is nothing to
    find, and the empty answer is the honest one: the correction no longer
    has a unit to override.
    """
    column = {"intro": "intro_text", "outro": "outro_text"}.get(fix.slot or "text", "text")
    for unit in root.walk():
        if anchor_of(getattr(unit, column, None)) == fix.anchor:
            return {"text": getattr(unit, column, None) or "", "goes_to": unit.citation}
    return {}


def _preceding_units(db: Database, act_id: int, text_id: int):
    """The version this one follows, so its provisions can be carried forward.

    The version immediately before this one among the dated versions, and its id - which
    is what gets recorded as `identified_against`, so a later check can tell a
    version reconciled against its true, current predecessor from one left
    stale by an import that arrived out of order (`polish_law_toolkit.identity.chain`).
    An act's earliest version has nothing before it and every provision is
    minted a fresh identity; a rendition not placed in time - the text as
    promulgated, say - reconciles against whatever the act's newest dated
    version is, so that even an act held as a single text has its provisions
    identified.
    """
    predecessor_id = expected_predecessor(db, act_id, text_id)
    if predecessor_id is None:
        return None, None
    return db.get_units(predecessor_id), predecessor_id


def _fail(stage: str, message: str) -> ImportState:
    return {"error": message, "failed_stage": stage}


def read_source_lines(db: Database, text_id: int):
    """The stored provenance, in the shape :mod:`polish_law_toolkit.diffing` expects."""
    from .diffing import SourceLine

    return [
        SourceLine(
            ordinal=row["ordinal"], page=row["page"], text=row["text"],
            role=row["role"], unit_id=row["unit_id"],
            opened_ids=load_opened(row["opened_ids"]),
            intended_unit_id=row["intended_unit_id"],
            x0=row["bbox_x0"], y0=row["bbox_y0"],
            x1=row["bbox_x1"], y1=row["bbox_y1"],
            kind=row["kind"],
            note_number=row["note_number"],
            refused_because=row["refused_because"] or "",
            set_aside_by=row["set_aside_by"] or "",
        )
        for row in db.get_source_lines(text_id)
    ]


#: The stages of one import, in the order they run.  Each is a method of
#: `ImportNodes` of the same name.
STAGE_ORDER = (
    "resolve", "fetch_metadata", "select_rendition", "download", "extract",
    "correct", "parse", "validate", "persist", "verify",
)


class ImportNodes:
    """The import pipeline's stages, each a method taking and returning state.

    One instance per compiled graph, holding the API client and the database
    the stages work against.  A stage either enriches the state or returns
    `_fail(...)`, and `route` stops the graph on the latter.
    """

    def __init__(self, client: EliClient, db: Database) -> None:
        self.client = client
        self.db = db

    def resolve(self, state: ImportState) -> ImportState:
        try:
            act = parse_act_id(state["requested"])
        except ActIdError as exc:
            return _fail("resolve", str(exc))
        return {"act": act}

    def fetch_metadata(self, state: ImportState) -> ImportState:
        # A module may know that an address stands for another act
        # (`Module.act_resolvers`), so an import asked for one works on that
        # act instead.  Only when the caller has not already said where the
        # text belongs: `attach_to` is passed precisely when the address asked
        # for *is* the one wanted, and redirecting would send it back round
        # the same act.
        try:
            if state.get("attach_to") is not None:
                return {"metadata": self.client.act_metadata(state["act"])}
            act, meta, redirected = modules.resolve_act(state["act"], self.client)
        except EliError as exc:
            return _fail("fetch_metadata", f"Could not read act metadata: {exc}")
        if redirected is None:
            return {"metadata": meta}
        return {"act": act, "metadata": meta, "warnings": [redirected]}

    def select_rendition(self, state: ImportState) -> ImportState:
        try:
            renditions = self.client.renditions(state["act"], state["metadata"])
            rendition = self.client.pick_rendition(renditions, state.get("preferred_text_type"))
        except EliError as exc:
            return _fail("select_rendition", str(exc))
        if not rendition.is_pdf:
            return _fail(
                "select_rendition",
                f"Rendition {rendition.text_type!r} is {rendition.file_name!r}, not a PDF. "
                "This importer reads the consolidated PDF text; "
                "pass --text-type ("
                + ", ".join(f"{code}={label}" for code, label in TEXT_TYPE_LABELS.items())
                + ") to choose a PDF rendition.",
            )
        warnings: list[str] = []
        # Not a shortcoming when the text asked for is the act's first: that
        # import wants the act *before* every later change, and `O`/`I` are the
        # renditions that have it, so without this the warning would fire on
        # every such import and say the opposite of what happened.
        wanted_original = (state.get("version") or {}).get("kind") == "original"
        if rendition.text_type not in ("U", "T") and not wanted_original:
            warnings.append(
                f"No consolidated text available; importing '{rendition.label}' "
                f"({rendition.text_type}), which does not include later changes."
            )
        # A ladder that had to descend is a weaker reading than one that did
        # not, and must not look the same afterwards: a publication's `U` is
        # the act by itself, while its `O` is the whole Dziennik Ustaw
        # printing with the publication's own text in front of it.
        wanted = state.get("preferred_text_type")
        if (not isinstance(wanted, str) and wanted
                and rendition.text_type != wanted[0]):
            warnings.append(
                f"Źródło nie publikuje wydania '{wanted[0]}' - "
                f"odczytano '{rendition.label}' ({rendition.text_type})."
            )
        return {"renditions": renditions, "rendition": rendition, "warnings": warnings}

    def download(self, state: ImportState) -> ImportState:
        try:
            payload, _path = self.client.download(
                state["act"], state["rendition"], refresh=state.get("refresh", False)
            )
        except EliError as exc:
            return _fail("download", f"Download failed: {exc}")
        return {"payload": payload}

    def _current_html(self, state: ImportState) -> bytes | None:
        """The service's HTML of this act, for a scan to be checked against.

        Asked only when a scan was read again (`pdf.reference`), and answered
        with `None` for an act that has none or when the service does not
        answer: the check is an improvement, never a reason for an import to
        fail.
        """
        try:
            renditions = self.client.renditions(state["act"], state["metadata"])
            html = next((r for r in renditions if r.text_type == "H"), None)
            if html is None:
                return None
            payload, _path = self.client.download(state["act"], html)
            return payload
        except Exception:
            return None

    def extract(self, state: ImportState) -> ImportState:
        held = state.get("document_in_hand")
        if held is not None:
            # Already read, by the editor, from the same cached file.  Skipping
            # the re-read is the only reason applying a correction is quick;
            # everything after this point is the ordinary import, so the two
            # cannot drift.
            return {"document": held}
        rendition = state.get("rendition")
        # `O`/`I` are the Dziennik Ustaw printing itself, which for an act old
        # enough to predate one-position-at-a-time renditions is the *whole
        # issue* of the journal - several acts long.  Narrowed to the pages
        # that carry this act's own position; see `pdf.layout.position_range`.
        # `U`/`T` are typeset by the Kancelaria Sejmu for one act alone and
        # carry no such running header at all, so this is a no-op for them.
        position = (state["act"].position
                   if rendition is not None and rendition.text_type in ("O", "I") else None)
        try:
            document = extract_document(
                state["payload"], max_pages=state.get("max_pages"), position=position,
                reference=lambda: self._current_html(state))
        except Exception as exc:  # pdfminer raises a wide range of errors
            return _fail("extract", f"Could not read the PDF: {exc}")
        if not document.body_lines:
            return _fail("extract", "The PDF yielded no body text (a scanned image?)")
        return {"document": document}

    def _correct(self, state: ImportState) -> ImportState:
        """Resolve what a person corrected onto the lines of this file.

        Two jobs, and the second is the one that is easy to forget.  It hands
        `parse` the corrections it should replay - and it writes down, for
        every one of them, what the parser made of that fragment on this pass.
        That record is how the queue can answer "how has this been read over
        time" without anybody having remembered to keep a note: it is written
        at every parse, by the pipeline, whether the correction still applies
        or not.

        Silent on an act nobody has corrected, and on an act's first import,
        where there is not yet an `acts` row to look corrections up against.
        """
        owner = state.get("attach_to") or state.get("metadata") or {}
        act = self.db.get_act(owner.get("ELI") or "") if owner.get("ELI") else None
        rendition = state.get("rendition")
        if act is None or rendition is None:
            return {}
        scope_key = f"{rendition.text_type}|{rendition.file_name}"
        rows = self.db.corrections_in_force(act["id"], "text", scope_key)
        if not rows:
            return {}
        stored = [read_row(row) for row in rows]
        placement = locate(stored, state["document"].lines)
        # Read the file once as the parser alone would read it, purely to see
        # what it makes of the corrected fragments now.  It costs one more
        # `build_tree` - the cheap half of reading a PDF, the extraction being
        # already done - and only on a text somebody has corrected, which is
        # exactly where the answer is worth having.  There is no other way to
        # get it: the corrected parse is, by construction, not the parser's
        # own reading of those lines.
        clean = build_tree(state["document"])
        names = {id(u): u.citation for u in clean.root.walk() if u.citation}
        by_index = {a.line_index: a for a in clean.assignments}
        reads: dict[Any, dict] = {}
        for index, group in placement.by_index.items():
            read = parser_read_of(state["document"].lines[index],
                                  by_index.get(index), names)
            for fix in group:
                reads[fix.id] = read
        for fix in placement.wording:
            reads[fix.id] = _wording_read(clean.root, fix)
        for fix, _why in placement.lapsed:
            reads.setdefault(fix.id, {})
        return {"fixes": placement, "parser_reads": reads}

    def correct(self, state: ImportState) -> ImportState:
        # Guarded like `parse`: an exception from locating the corrections or
        # from the extra `build_tree` used to leave `import_act` as a raw
        # exception instead of a result naming this stage, and the callers
        # (a sweep over the library) are written for results.
        try:
            return self._correct(state)
        except Exception as exc:  # noqa: BLE001
            return _fail("correct", f"Replaying the corrections failed: {exc}")

    def parse(self, state: ImportState) -> ImportState:
        try:
            parsed = build_tree(state["document"], fixes=state.get("fixes"))
        except Exception as exc:  # pragma: no cover - defensive
            return _fail("parse", f"Structural parsing failed: {exc}")
        return {"parsed": parsed, "warnings": list(parsed.warnings)}

    def validate(self, state: ImportState) -> ImportState:
        parsed = state["parsed"]
        total = parsed.stats.get("total_units", 0)
        counts = parsed.stats.get("unit_counts", {})
        short_act = (parsed.stats.get("body_lines", 0) <= SHORT_ACT_BODY_LINES
                     and counts.get("article", 0) >= 1)
        if total < MIN_UNITS and not short_act:
            return _fail(
                "validate",
                f"Only {total} editorial unit(s) recognised - refusing to store a "
                "structure this thin. The PDF layout is probably unsupported.",
            )
        warnings: list[str] = []
        if not counts.get("article") and not counts.get("paragraph"):
            warnings.append("No articles or paragraphs found; the act may use a layout we do not know.")
        return {"stats": parsed.stats, "warnings": warnings}

    def persist(self, state: ImportState) -> ImportState:
        """Write the text, its units and their provenance, then identify them.

        One transaction: a failure part-way through leaves nothing behind.
        The writes are `_store_text`; `_identify` then reconciles what was
        *stored* against the version before it, which is why it runs on the
        rows read back rather than on the parsed tree.
        """
        try:
            with self.db.conn:
                act_db_id, text_db_id, unit_ids, partial_note = self._store_text(state)
                identity = self._identify(state, act_db_id, text_db_id)
        except Exception as exc:  # pragma: no cover - defensive
            return _fail("persist", f"Writing to the database failed: {exc}")
        return {
            "act_db_id": act_db_id,
            "text_db_id": text_db_id,
            "unit_count": len(unit_ids),
            "identity": identity,
            "warnings": [partial_note] if partial_note else [],
        }

    def _store_text(self, state: ImportState) -> tuple[int, int, dict, str | None]:
        """The act, the text, its placement among the dated versions, its units, notes
        and line provenance.  Returns the row ids, the unit ids in tree order,
        and the note a partial read (`--max-pages`) carries."""
        document, parsed = state["document"], state["parsed"]
        rendition: TextRendition = state["rendition"]
        payload: bytes = state["payload"]
        placement = state.get("version") or {}
        # `--max-pages` reads only the first N pages, for smoke tests - but
        # `document.page_count` is always the PDF's true count (measured
        # before the truncation), so comparing the two is enough to know a
        # partial read happened, without threading a separate flag through.
        max_pages = state.get("max_pages")
        partial = max_pages is not None and max_pages < document.page_count
        partial_note = (
            f"wczytano {max_pages} z {document.page_count} stron (--max-pages)"
            if partial else None
        )
        act_db_id = self.db.upsert_act(state.get("attach_to") or state["metadata"])
        text_db_id = self.db.replace_text(
            act_db_id,
            text_type=rendition.text_type,
            text_type_label=rendition.label,
            file_name=rendition.file_name,
            source_url=rendition.url,
            source_format="pdf",
            sha256=sha256(payload),
            byte_size=len(payload),
            page_count=document.page_count,
            basis_note=document.margin_notes[0] if document.margin_notes else None,
            stats=parsed.stats,
            warnings=state.get("warnings", []),
            make_primary=(not placement if state.get("primary") is None
                          else bool(state["primary"])),
        )
        if placement:
            if partial:
                placement = {**placement, "incomplete": True,
                             "incomplete_note": partial_note}
            self.db.place_version(text_db_id, **placement)
        elif partial:
            # No placement to carry the flag on - a plain rendition import
            # (`text_type=O`, say) still needs to say it is partial, so it
            # is set directly.
            self.db.mark_incomplete(text_db_id, partial_note)
        unit_ids = self.db.insert_units(act_db_id, text_db_id, parsed.root)
        self.db.insert_footnotes(act_db_id, text_db_id, document.footnotes)
        self.db.insert_margin_notes(act_db_id, text_db_id, document.margin_notes)
        modules.emit(modules.TEXT_STORED, db=self.db, act_id=act_db_id,
                     text_id=text_db_id)
        # Provenance: which PDF line produced which unit.  Without it the act
        # can only be checked as a whole, never provision by provision.
        self.db.replace_source_lines(
            act_db_id, text_db_id,
            assignments_to_lines(document.lines, parsed.assignments, unit_ids),
        )
        return act_db_id, text_db_id, unit_ids, partial_note

    def _identify(self, state: ImportState, act_db_id: int, text_db_id: int) -> Assignment:
        """Which provision is which, across versions - and what this parse
        made of every correction it replayed."""
        # One row per correction per parse - written here rather than in
        # `correct` because only now is there a `text_id` to record it
        # against, and only now is it known which corrections the builder
        # had to decline.
        _record_readings(self.db, state, state["parsed"], text_db_id)
        # Done on the stored rows rather than on the parsed tree because it
        # reconciles what is *stored* against the version before it.
        previous_units, previous_text_id = _preceding_units(self.db, act_db_id, text_db_id)
        return assign_nodes(
            self.db, act_db_id, text_db_id, self.db.get_units(text_db_id),
            previous_units, previous_text_id,
        )

    def verify(self, state: ImportState) -> ImportState:
        """Check what was stored against the PDF, and record the result.

        Runs after `persist` so it reads the database back rather than the tree
        in memory - the point is to trust what is stored, not what was parsed.
        A failing report does not undo the import: an act you can open and
        inspect is more useful than one that silently went missing.
        """
        text_id, act_id = state["text_db_id"], state["act_db_id"]
        stored = self.db.get_text(text_id)
        # The act this rendition is a version *of*, which is not always the
        # act it was downloaded under: a text can be fetched from the address
        # of a publication and attached to the act it is for.  The basis-note
        # check compares against the statute, so it is read from the row.
        owner = self.db.get_act_by_id(act_id)
        try:
            report = verify_text(
                state["document"],
                self.db.get_units(text_id),
                stats=state["parsed"].stats,
                source_lines=read_source_lines(self.db, text_id),
                footnote_numbers=[f["number"] for f in self.db.get_footnotes(text_id)],
                footnotes=self.db.get_footnotes(text_id),
                margin_notes=[m["text"] for m in self.db.get_margin_notes(text_id)],
                approved=self.db.approved_fingerprints(act_id),
                rejected=self.db.rejected_fingerprints(act_id),
                # The parser this text was read with.  `verify_text` skips the
                # freshness check entirely when it is not passed, so an act
                # imported through the web interface - which is every act
                # nobody re-ran `polish_law_toolkit verify` over - never recorded the one
                # check that says the stored units are older than the reader
                # that produced them.  Written a moment ago by `replace_text`.
                parser_version=stored["parser_version"] if stored else None,
                basis_note=stored["basis_note"] if stored else None,
                own_eli=owner["eli"] if owner else None,
                as_original=bool(stored and stored["kind"] == "original"),
                # The file itself, read a second time by another engine - the
                # one check that does not trust `extract` to have seen it all.
                pdf_bytes=state.get("payload"),
                title=owner["title"] if owner else None,
            )
            # What only the act's *other* versions can answer: whether this
            # version's provisions are who the matcher says they are, and
            # whether it still carries the articles the version before it had.
            # Different questions from whether its wording matches the PDF, so
            # recorded alongside the PDF checks rather than folded in.
            report.checks.extend(verify_against_history(self.db, act_id, text_id, report.checks))
            report.checks.extend(verify_corrections(self.db, act_id, stored))
            with self.db.conn:
                self.db.replace_checks(act_id, text_id, report)
                self.db.replace_diffs(act_id, text_id, report.differences)
        except Exception as exc:  # pragma: no cover - defensive
            return {"warnings": [f"Verification could not be completed: {exc}"]}
        # After the report is stored, and on its own: the visual check is BETA
        # and soft, so whatever it does, the import and its verdict stand.
        warnings = list(report.warnings)
        if state.get("payload"):
            failure = record_visual(self.db, text_id, state["payload"],
                                    state["document"])
            if failure:
                warnings.append(failure)
        return {"report": report, "warnings": warnings}


def route(state: ImportState) -> str:
    return "stop" if state.get("error") else "go"


def build_import_graph(client: EliClient, db: Database):
    """Compile the import graph against a given API client and database."""
    nodes = ImportNodes(client, db)
    stages = [(name, getattr(nodes, name)) for name in STAGE_ORDER]
    graph = StateGraph(ImportState)
    for name, fn in stages:
        graph.add_node(name, fn)
    graph.add_edge(START, stages[0][0])
    for (name, _), (nxt, _) in zip(stages, stages[1:]):
        graph.add_conditional_edges(name, route, {"go": nxt, "stop": END})
    graph.add_edge(stages[-1][0], END)
    return graph.compile()


def import_act(
    requested: str,
    client: EliClient,
    db: Database,
    *,
    text_type: str | Sequence[str] | None = None,
    max_pages: int | None = None,
    on_stage=None,
    attach_to: dict | None = None,
    version: dict | None = None,
    refresh: bool = False,
    document: Any = None,
    primary: bool | None = None,
) -> ImportState:
    """Run one import end to end and record it in ``import_runs``.

    `attach_to` stores the text under a different act's metadata, and `version`
    places it among that act's dated versions - which is how a text fetched
    from another publication becomes a version of the act it is for.
    `refresh` bypasses the download cache - see `EliClient.download`.

    `text_type` is one ELI rendition code - a demand - or a sequence of them,
    tried in order; see `EliClient.pick_rendition`.  The run log records the
    request as it was made and, when the import got that far, the rendition
    that was actually read.

    `document` is a PDF somebody has already read - the editor holds one while
    an operator works - and skips the extraction stage alone.  The file is
    still fetched from the cache and hashed, so nothing downstream can tell the
    difference, and applying a correction goes through this same function
    rather than through a shortcut that could drift from it.

    `primary` overrides whether the stored text becomes the act's primary
    one; left `None`, a plain rendition does and a placed version does not.
    """
    app = build_import_graph(client, db)
    asked = text_type if isinstance(text_type, (str, type(None))) else "/".join(text_type)
    run_id = db.start_run(requested, None, asked)
    initial: ImportState = {
        "requested": requested,
        "preferred_text_type": text_type,
        "max_pages": max_pages,
        "attach_to": attach_to,
        "version": version,
        "primary": primary,
        "refresh": refresh,
        "document_in_hand": document,
        "warnings": [],
    }

    final: ImportState = dict(initial)  # type: ignore[assignment]
    try:
        for update in app.stream(initial, stream_mode="values"):
            final = update  # type: ignore[assignment]
            if on_stage:
                on_stage(final)

        eli = final["act"].eli if final.get("act") else None
        rendition = final.get("rendition")
        db.finish_run(
            run_id,
            "error" if final.get("error") else "ok",
            eli=eli,
            text_type=rendition.text_type if rendition else asked,
            error=final.get("error"),
            warnings=final.get("warnings", []),
            stats=final.get("stats", {}),
        )
    except Exception as exc:  # noqa: BLE001 - re-raised after the run is closed
        # An exception that is not an `EliError` is not turned into a result by
        # the stages; left alone it would leave this run 'running' for good,
        # and the status bar would keep showing it.  The connection is rolled
        # back first because PostgreSQL refuses every statement after a failed one.
        db.conn.rollback()
        db.finish_run(run_id, "error", error=f"{type(exc).__name__}: {exc}")
        raise
    return final
