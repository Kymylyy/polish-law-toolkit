"""The modules this installation has, found by looking at the directory.

The package is a core and modules (docs/plan-modularyzacji.md): `unified`, the
tekst ujednolicony as the source serves it, and the modules that add one whole
feature each, which the core must be whole without.  The point of the split is
that a module's directory can be left out - of a published copy, of an installation - and the
rest neither breaks nor needs editing.  So the core never names a module.  It
asks this registry what is there and takes what each module offers.

**Found, not listed.**  A module is a directory under `polish_law_toolkit/modules/` with
a `module.py` that defines `MODULE`.  Nothing anywhere says which modules
exist; deleting the directory is the whole of removing one.

**Everything a module offers is a string until it is used.**  `MODULE` names
its routers, mixins, jobs and hooks as `"package.module:attribute"`, and this
registry imports them only when something asks.  Discovering the modules
therefore imports nothing but their descriptors, which is what lets `db`
compose `Database` from them at import time without an import cycle.

**`POLISH_LAW_TOOLKIT_MODULY` narrows what is found.**  `POLISH_LAW_TOOLKIT_MODULY=unified`
makes this process behave as though every other module's directory were
absent; an empty value leaves only the core.  It exists for the test suite -
which must prove that the public copy, without the modules it leaves out, works - and for
previewing that copy.  It is read from the environment and nowhere else,
because it decides how `Database` is composed, and that happens before any
settings exist.

**Present is not active.**  Which installed module is *switched on* is a
different question, answered by the database and the modules panel (§5.3 of
the plan, `modules/state.py`).  This registry asks it through a *state
source* a process installs once it knows its database (`use_state`): the
server, the worker and the command line do; a process that installs none -
a pure function under test, a script - sees every module present as active.
Two kinds of extension point follow from that.  What is wired in once, at
start - `Database`'s mixins, the routers, the commands, the job bodies - is
taken from every module *present*, so that switching a module on needs no
restart; what is asked at run time - a stage, a card, a tab, a listener - is
taken from the modules *active* now, so that switching one off takes effect
on the next request.
"""

from __future__ import annotations

import importlib
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterator

#: The environment variable that narrows discovery; see the module docstring.
ENV = "POLISH_LAW_TOOLKIT_MODULY"

_HERE = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Area:
    """A place in the interface where law is read: one pill in the bar.

    `key` is the short name the templates and the page's tint call it by
    (`obszar-<key>`).  Areas of different modules sharing a `group`
    (`(key, label)`) are drawn as one pill, led to the area of the lowest
    `order` and lit on the pages of each - the tekst ujednolicony and the history
    of its versions are two views of the same law.  `prefixes` are the
    paths whose pages belong to it, `accent` its colours `(accent, soft,
    accent in the dark theme, soft in the dark theme)` as `#rrggbb`; without
    them the page keeps the core's accent.  `badge` is `"package.module:fn"`,
    `fn(status) -> [(text, title)]` over the page's status strip
    (`web.status`), for the counters drawn beside the pill.
    """

    order: int
    path: str
    key: str
    label: str = ""
    title: str = ""
    prefixes: tuple[str, ...] = ()
    group: tuple[str, str] | None = None
    accent: tuple[str, str, str, str] | None = None
    badge: str = ""
    #: What the front page (`/`) shows on this area's card: a `tag` (what kind of
    #: text it is), a `blurb`, a `summary` (`"package.module:fn"`, `fn(db) -> str`,
    #: the numbers in one line) and `links`, `(label, path)` pairs.  Without a
    #: `blurb` the area has no card and appears under "Inne obszary" by its label.
    #: Regular expressions over the path for pages that belong to this area but
    #: sit under another area's prefix, such as an act's tab that another module
    #: adds.  Tried before any `prefixes`, so the more specific claim wins.
    patterns: tuple[str, ...] = ()
    tag: str = ""
    blurb: str = ""
    summary: str = ""
    links: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Tool:
    """An entry of the "Narzędzia" menu: something that fetches, exports or
    serves data rather than a place to read.  The menu is the same on every
    page.  `prefixes` light the menu up on the tool's own pages; `area` is
    the key of the area whose tint those pages wear and whose returns
    (`web.navigation.safe_back`) they accept, for a tool that works on the
    pages of one area (the model's, on the act's).
    """

    order: int
    path: str
    label: str
    title: str = ""
    prefixes: tuple[str, ...] = ()
    area: str = ""


#: What a module's code is licensed under.  The licence is a property of the module, not of
#: the whole repository: the core and the public modules are Apache 2.0 (`LICENSE`, `COPYRIGHTS.md`),
#: the private ones are not licensed to anyone (all rights reserved), and the page that explains
#: the program says which of the modules in *this* installation is which.
APACHE = "Apache-2.0"
RESERVED = "all-rights-reserved"
LICENSE_LABELS = {APACHE: "Apache 2.0", RESERVED: "wszelkie prawa zastrzeżone"}


def licence_entries() -> list[dict]:
    """The core and every active module with the licence each one carries.

    One list for the footer and for `/licencje`, so that the two cannot say
    different things.  `text` is the file a module keeps next to its code
    (`LICENSE`) - the core's is the one at the root of the tree - read where
    it exists; a copy of the program installed without the file simply has no
    text to show, and the page then links the licence's own address.
    """
    package = Path(__file__).resolve().parent
    root = package.parent.parent

    def read(path: Path) -> str:
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return ""

    entries = [{"key": "rdzen", "label": "Rdzeń", "description": "Pobieranie, odczyt, baza i interfejs, na których stoją moduły.",
                "license": APACHE, "license_label": LICENSE_LABELS[APACHE], "text": read(root / "LICENSE")}]
    for module in active():
        entries.append({"key": module.name, "label": module.label, "description": module.description,
                        "license": module.license, "license_label": LICENSE_LABELS.get(module.license, module.license),
                        "text": read(package / module.name / "LICENSE")})
    return entries


@dataclass(frozen=True)
class Module:
    """What one module is, and what it adds to the core.

    Every field after `tables` is a tuple of `"package.module:attribute"`
    strings (or, for `routers`, `(order, "package.module")` pairs, and for
    `listeners`, `(event, spec)`), resolved by `load` when the core first
    needs them - all but `areas`, `tools`, `home`, `header_links`, `settings_pages`, `task_tabs`,
    `fragments`, `review_kinds`, `area_prefixes` and `shared_text_paths`, which
    are plain data.  An empty tuple is the
    ordinary case: a module adds only what it has.
    """

    name: str
    #: How the panel and the interface name it, in Polish.
    label: str
    description: str
    #: Part of the basic installation: a fresh database gets its schema from
    #: `migrate` without anybody asking (§5.1 of the plan).
    base: bool = False
    #: Modules this one cannot work without.
    requires: tuple[str, ...] = ()
    #: Modules this one can join up with when they are present - a module that
    #: reads with an external service uses it where that module is there, and
    #: is whole without it.  Code that does the joining lives in *this* module.
    enhances: tuple[str, ...] = ()
    #: The revision of this module's own history that the last revision of the
    #: old single history amounts to, for a database made before the split: it
    #: is stamped with it, and nothing is created (`db/schema.py:transition`).
    legacy_stamp: str = ""
    #: The licence of this module's code: `APACHE` (the default) or `RESERVED`.
    license: str = APACHE
    #: The tables this module's history creates, by name - for the panel's
    #: list of what "usuń dane modułu" would take away (§6.1 of the plan).
    tables: tuple[str, ...] = ()

    #: `(order, "package.module")`: a module whose `router(deps)` returns an
    #: `APIRouter`.  `order` places it among the core's own, because Starlette
    #: matches routes in the order they were mounted (`tests/test_surface.py`).
    routers: tuple[tuple[int, str], ...] = ()
    #: Mixin classes `Database` is composed of.
    db_mixins: tuple[str, ...] = ()
    #: Mappings of job name to body factory, for `jobs.worker`.
    jobs: tuple[str, ...] = ()
    #: Modules whose public names `polish_law_toolkit.jobs` offers as its own - the
    #: `start_*_job` functions the routes and the suite call through it.
    job_api: tuple[str, ...] = ()
    #: Functions `register(sub)` that add commands to the CLI's subparsers.
    cli: tuple[str, ...] = ()
    #: Names of commands among `cli` that run even while this module is not
    #: active.  A command that installs the module - a container's first start -
    #: would otherwise be turned away by the very gate it exists to open
    #: (`cli._module_refusal`).
    cli_without_gate: tuple[str, ...] = ()
    #: `(event, "package.module:function")`: called by `emit(event, ...)`.
    listeners: tuple[tuple[str, str], ...] = ()
    #: Functions `start(app, settings, *, interrupt_stale)` run by
    #: `create_app`; each may register its own shutdown handler.
    on_startup: tuple[str, ...] = ()
    #: Functions returning a dict of Jinja globals.
    jinja_globals: tuple[str, ...] = ()
    #: Functions `(db, settings, *, probe) -> dict` merged into what the
    #: status strip shows (`web.status.page_status`).
    status: tuple[str, ...] = ()
    #: Stages of the whole import (`stages.Stage` objects).
    import_stages: tuple[str, ...] = ()
    #: Functions run after every stage of a whole import, in module order.
    import_epilogue: tuple[str, ...] = ()
    #: Sequences of `reprocess.RedoStage`: the stages of this module that
    #: `reprocess` can redo.
    reprocess_stages: tuple[str, ...] = ()
    #: Sequences of `provenance.Stage`: where this module's stages sign their
    #: work, for `provenance.STAGES`.
    provenance_stages: tuple[str, ...] = ()
    #: Functions `(settings, db, run) -> None` that tidy what a killed job of
    #: this module left behind (`jobs.aftermath`).
    aftermath: tuple[str, ...] = ()
    #: Dataclasses whose fields join `config.Settings` (`config._compose`),
    #: with `ENV_FOR`, `STORED_FIELDS` and `NUMERIC_FIELDS` as class
    #: attributes where the settings page may show or write them.
    settings: tuple[str, ...] = ()
    #: Functions `() -> bool`: the environment of this process keeps the
    #: module off, whatever `app_modules` says for every server on the
    #: database (an environment variable of the module's own, §5.5 of the plan).
    pinned_off: tuple[str, ...] = ()
    #: Functions `(db, text, view) -> dict` whose result is added to the
    #: context of the pages of one text (`web/routes/act.py`).
    text_extras: tuple[str, ...] = ()
    #: Functions `(db, text_id) -> dict`: marks beside the provisions of one
    #: text on the reading pages, by name (`web.navigation.unit_marks`).
    unit_marks: tuple[str, ...] = ()
    #: Mappings of field name to handler `(deps, publisher, year, position,
    #: value) -> response` for `POST /act/.../aktualizuj`: a field that starts
    #: work of the module's own, handled before the core claims the act.
    update_fields: tuple[str, ...] = ()
    #: Functions `(posted) -> UpdateAction | None`: which work of the module's
    #: a posted `POST /act/.../aktualizuj` form asks for, claimed and run by
    #: the core like its own.  Asked in module order, after the core's fields.
    update_actions: tuple[str, ...] = ()
    #: Functions `(db, text, approved) -> Report | None`: the checks of a text
    #: this module built and so has no file to compare with, or `None` for a
    #: text that is not its own (`verify` of one stored text).
    fileless_checks: tuple[str, ...] = ()
    #: Functions `(db, act, command) -> list[str]`: what this module has to say
    #: after a command that looked at one act's stored texts (`"reparse"`,
    #: `"verify"`), one line each.
    cli_notes: tuple[str, ...] = ()
    #: Names of jobs of this module after which no page can be waiting to be
    #: read - the ones that only write files out - so the check of pages that
    #: follows the others is not queued behind them (`jobs.runner`).
    no_follow_up: tuple[str, ...] = ()
    #: Names of jobs of this module that concern distinct acts and nothing
    #: else, so that they may share the queue with each other and with the
    #: core's single-act jobs (`jobs.runner.PARALLEL_JOBS`) instead of taking
    #: every place at once.
    shared_jobs: tuple[str, ...] = ()
    #: Names of jobs of this module that make requests to the outside (a
    #: source's API, a website, a model).  While the installation is offline
    #: (`offline.is_offline`) the queue does not start them and the schedule
    #: does not ask for them.  A job not named here is taken to work on what
    #: is stored.
    network_jobs: tuple[str, ...] = ()
    #: The module keeps the documents its providers offer (`fetch_providers`)
    #: current on a schedule of its own, so the providers' own timers - a
    #: sweep of everything twice a day - step aside while it is active
    #: (`fetching_is_scheduled`): two schedules would check every act twice.
    schedules_fetching: bool = False
    #: Sequences of `plans.spec.Plan`: the kinds of work this module starts on
    #: its own, by hand or as an aftermath, which `/harmonogram` lists and the
    #: core's one scheduler thread asks (`plans/`).  A module that starts
    #: nothing on a schedule declares none.
    schedules: tuple[str, ...] = ()
    #: Functions `(record: eli_client.RequestRecord) -> None`, called after
    #: every request the client makes to the source.  They must be quick and
    #: must not raise (a failing observer is ignored): a module that keeps a
    #: budget of requests counts them here.
    request_observers: tuple[str, ...] = ()
    #: Functions `(app, deps, settings) -> None` that declare a middleware in
    #: front of the whole application: who may come in at all (login).  Called
    #: after the core's own middleware, so each stands outermost and nothing
    #: else - not even the status strip's queries - runs for a request it
    #: turns away.  The core has no accounts of its own: what it knows of a
    #: signed-in person is `web/person.py`, which the gate fills.
    request_gates: tuple[str, ...] = ()
    #: Objects offering one kind of document for bulk fetching and keeping
    #: current (`fetch.Provider`): the module says how to tell whether a
    #: document is held, how to fetch it and how to check it, and a module
    #: that schedules bulk work calls them without importing the module.
    fetch_providers: tuple[str, ...] = ()
    #: Columns of `act_texts` the module adds, which `Database.place_version`
    #: writes with the placement of a text and `unplace_version` clears.  Other
    #: modules' and the core's code never name them: `placement_of` hands them
    #: on by name, from whichever module declared them.
    placement_columns: tuple[str, ...] = ()
    #: Functions `(text) -> str | None`: the address a stored text's file was
    #: downloaded from, where that is not the act's own (`source_act`).
    source_addresses: tuple[str, ...] = ()
    #: Functions `(act, client) -> (act, metadata, note | None) | None`:
    #: which act an import asked for really means, where a module knows that
    #: an address stands for another act (`modules.resolve_act`), and the
    #: sentence that says so.
    act_resolvers: tuple[str, ...] = ()
    #: An `Area` the interface can be in (`web.navigation`).
    areas: tuple[str, ...] = ()
    #: Functions returning a dict added to the context of `/objasnienia`,
    #: the glossary - a module explains its own vocabulary there.
    glossary: tuple[str, ...] = ()
    #: Functions `(db, act_id, digest) -> bytes | None`: a stored text's own
    #: PDF where the module keeps one (`web/routes/files.py` asks them before
    #: the download cache, which holds only the newest file of a name).
    stored_pdf: tuple[str, ...] = ()
    #: `parcel.ParcelSpec` objects: what a package of processed acts
    #: (the module that makes and reads them) needs to know about this module's tables beyond what
    #: the foreign keys say - columns that hold another row's id without
    #: declaring it, tables that belong to an act by a rule of their own, the
    #: directory of files the module keeps and the columns that name them.
    parcel: tuple[str, ...] = ()
    #: `(priority, path, area, title)`: the module's own area of the
    #: interface - a link in the bar on every page while it is on, and where
    #: the front page sends a reader (the lowest priority among the active
    #: modules wins).  `area` is the short name the templates call it by
    #: (`obszar`), `title` the link's tooltip.
    home: tuple[tuple[int, str, str, str], ...] = ()
    #: `(label, path)`: where one act's own page of this module is, offered
    #: from the tekst ujednolicony's area as the way over to it - `path`
    #: follows the act's address (`modules.act_switch`).
    act_switch: tuple[str, str] | None = None
    #: Functions `(path) -> str | None`: where one of the act's own pages
    #: (`/act/...`) is served by this module's area instead, for an
    #: installation in which no module active owns the act's own area (`os`).
    #: Without one, a search result or a link to a provision lands in pages
    #: built for a module nobody installed (`modules.act_page_elsewhere`).
    act_fallback: tuple[str, ...] = ()
    #: The page of this module's area where acts are imported - the form there
    #: is the one a failed import goes back to, rather than the front page,
    #: when the form did not say where it was (`modules.import_page`).
    import_page: str = ""
    #: `(order, href, label, title, areas)`: links this module adds to the
    #: bar, among the core's own (`web/routes/home.py:header_links`), on the
    #: pages of the `areas` named - `""` is every page outside an area.  An
    #: area is another module's place to read one thing, and a link that
    #: belongs to none of its work only leads the reader out of it.
    header_links: tuple[tuple[int, str, str, str, tuple[str, ...]], ...] = ()
    #: Path prefixes, after an act's own address, of this module's handlers
    #: about one text that the tekst-ujednolicony area serves under its own
    #: address as well (`unified/web/unified_act.py`).
    shared_text_paths: tuple[str, ...] = ()
    #: `(path prefix, area)`: pages of this module that belong to an area of
    #: the interface the core knows, for the header's tint
    #: (`web/navigation.py:area_of`), the way `header_links` names areas.
    area_prefixes: tuple[tuple[str, str], ...] = ()
    #: The places this module has in the bar (`Area`) and its entries in the
    #: "Narzędzia" menu (`Tool`).  They replace `home`, `header_links` and
    #: `area_prefixes`, which are still read for one more version (see
    #: `declared_areas`) so that a module written to the public guide keeps
    #: working.
    areas: tuple[Area, ...] = ()
    tools: tuple[Tool, ...] = ()
    #: `(order, path, label)`: this module's tab of the settings, beside the
    #: core's "Moduły" (`web/routes/home.py:settings_tabs`).
    settings_pages: tuple[tuple[int, str, str], ...] = ()
    #: `(order, path, label)` or `(order, path, label, hint)`: this module's tab of the "Zadania"
    #: area, between the core's
    #: "Automaty" (order 20) and "Rytm i limity" (order 90).  For work a person starts and
    #: watches - a queue, a download - rather than something configured once: the settings'
    #: tabs (`settings_pages`) are the wrong home for it, and a second entry in the menu is one
    #: more place to look.  Without the module the tab is not there.  The hint is the few words
    #: the bar shows under the name, so a newcomer knows what the tab is for before opening it.
    task_tabs: tuple[tuple, ...] = ()
    #: Functions `() -> None` stopping a thread the module starts with the
    #: server - for the test suite, which builds many apps and must not let
    #: one's thread outlive its test.
    stop_threads: tuple[str, ...] = ()
    #: SQL for the act summary's select list (`db/read.py:_act_summary_sql`):
    #: the columns about this module's tables, so the core's statement never
    #: names them.
    summary_columns: tuple[str, ...] = ()
    #: Functions `(row, today) -> completeness.Findings`: what this module
    #: finds missing from an act, from one row of the act summary.
    completeness: tuple[str, ...] = ()
    #: SQL conditions on a stored text, with `{t}` for the alias of
    #: `act_texts`: which texts this module owns.  Hidden from the core's
    #: reading and its search while the module is off, deleted with "usuń
    #: dane modułu" (§5.4 and §6.2 of the plan).
    owned_texts: tuple[str, ...] = ()
    #: Functions `(db) -> str | None`: a reason this module may not be
    #: switched off now, beyond a job of its own in the queue - answers a
    #: module is still waiting for from an external service.
    disable_blockers: tuple[str, ...] = ()
    #: Functions `(row) -> [(order, web.cards.MaterialCard)]`: this module's
    #: cards on the page of what an act is made of (`/stan`), from one row of the act summary.
    material_cards: tuple[str, ...] = ()
    #: `web.navigation.ActViews`: this module's tabs and review queues on an
    #: act's own pages, and their badges.
    act_views: tuple[str, ...] = ()
    #: Functions `(db, view, nav) -> dict` added to the context of `/stan`,
    #: for this module's own section of that page.
    state_extras: tuple[str, ...] = ()
    #: Functions `(db, text_id) -> verify.Check | None`: a check this module
    #: assembles on read, beside the stored ones (`evidence.checks_with_items`).
    soft_checks: tuple[str, ...] = ()
    #: Functions `(db, settings, text_id, kind) -> dict` added to the context
    #: of `/kontrola`.
    check_page_extras: tuple[str, ...] = ()
    #: Mappings `scope -> {"check": check(db, key, kind, value, ordinal),
    #: "link": key -> where the correction is opened, "label": its name}`:
    #: corrections of material outside a version of the act that this module
    #: holds.
    correction_scopes: tuple[str, ...] = ()
    #: Functions `(settings, reference, options) -> callable | None`: work to
    #: queue once an import has finished (`jobs.runner.follow_ups`).
    after_import: tuple[str, ...] = ()
    #: Task objects of the module that runs work at an external service: a
    #: kind of work another module sends there, so the first can resume it and
    #: sweep up what it left behind.
    remote_tasks: tuple[str, ...] = ()
    #: Functions `(db) -> rows`: work this module sent to an external service
    #: that has not come back yet, by run - for the status strip and the
    #: module's own page.
    remote_waiting: tuple[str, ...] = ()
    #: Functions `(db) -> rows`: what came back from that service wrong, by kind.
    remote_errors: tuple[str, ...] = ()
    #: `(slot, "template.html")`: a fragment of markup this module puts into a
    #: slot a core template offers, through `fragments(slot)` and
    #: `{% include %}`.  The core names the slots - `status_chips`,
    #: `queue_notes`, `import_form`, `check_summary`, `check_link`,
    #: `differences_view`, `difference_notes`, `glossary_terms`,
    #: `glossary_notes`, `glossary_marks`, `glossary_sections`,
    #: `glossary_text_kinds`, `glossary_toc`, `run_figure_rows`,
    #: `run_figure_notes`, `head_styles`, `version_bar`, `review_cards`,
    #: `review_groups`, `review_by_version`, `mark_links`, `text_notices`,
    #: `unit_links`, `edition_notes`, `state_intro`, `state_steps`, `state_main`,
    #: `state_sections`, `act_strip`, `built_summary`, `no_file_notes`, `unlisted_texts` - and knows
    #: nothing of what is put in them; the template is looked up among the
    #: module's own (`web/templates/`) and gets the page's context.
    fragments: tuple[tuple[str, str], ...] = ()
    #: Names of kinds of finding that have a view of their own on the review
    #: pages rather than a place among the differences (`web/routes/review.py`).
    review_kinds: tuple[str, ...] = ()
    #: Modules of plain data (no imports from the package, so they load while
    #: the core's vocabularies are still being built) whose optional attributes
    #: add to what the core names in words: `JOBS`, `KINDS`, `FROM_VARIANT`
    #: (`jobs.labels`), `RUN_ERRORS`, `CHECK_LABELS`, `CHECK_HELP`
    #: (`verify.labels`).  Taken from every module present, because a run or a
    #: check recorded while the module was on must still be named when it is off.
    vocabulary: tuple[str, ...] = ()
    #: Functions `(settings) -> dict` added to the context of the page with the
    #: import form, for the fragments of its `import_form` slot
    #: (`import_form_context`).  Never asks an external service: a page render
    #: must not wait on one.
    import_form: tuple[str, ...] = ()
    #: Functions `(form, settings) -> (options, notes)`: what this module
    #: reads from the import form (a mapping of the posted fields) as options
    #: for `after_import`, under its own key, and what to record on the
    #: import's run about a request it cannot honour; two empty dicts where the
    #: form asked nothing of it (`import_options`).
    import_options: tuple[str, ...] = ()
    #: Functions `(db) -> set of act addresses`: the acts this module marks as
    #: favorites.  The core and other modules ask `modules.favorites(db)`, which
    #: takes it from the modules active, so none of them has to know which
    #: module keeps favorites or whether it is there.
    favorites: tuple[str, ...] = ()
    #: `(kind, "package.module:function")`: how this module reports the stage of
    #: each text it holds, in the one shape the core draws (`polish_law_toolkit.stages`).
    #: The function is `(db, ids) -> {id: [Stage]}`; the core never learns what the
    #: module's tables are called.
    stage_flows: tuple[tuple[str, str], ...] = ()
    #: `(step, driver, plan key, what)`: who moves a text of this module to each of the five
    #: steps (`polish_law_toolkit.stages.STEPS`), the same answer in every module.  `driver`
    #: is `auto` (a plan of its own runs it by itself: `plan key` names it), `after` (it happens
    #: by itself when the step before it ends), `button` (only when someone clicks), `you`
    #: (a decision of a person) or `na` (this module has no such step).  A step left out is `na`.
    #: `what` is a phrase for the person ("Kolejka pobierania: teksty").  `plan key` may name
    #: a plan for `after` and `button` too, so that the page can say whether it is switched on.
    pipeline: tuple[tuple[str, str, str, str], ...] = ()
    #: `(name, kind, contract)`: what other modules may add to this module's
    #: own pages and work (`modules/hooks.py`).  `kind` is `"data"`, `"slot"`
    #: or `"event"`, `contract` the `"package.module"` of the plain-data file
    #: that describes what a contribution gets and answers, or `None`.  Addressed
    #: as `<this module>.<name>`.
    hook_points: tuple[tuple[str, str, str | None], ...] = ()
    #: `("<owner>.<name>", "package.module:function")` - or, for a slot, the
    #: name of one of this module's own templates: what this module adds to a
    #: point another module offers.  The owner must be in `requires` or
    #: `enhances`; a contribution to an owner that is not here is never loaded.
    contributes: tuple[tuple[str, str], ...] = ()
    #: Regular expressions of the paths this module writes to that belong to the
    #: machinery - they fetch, import, run, plan or stop something - and so are an
    #: administrator's alone (`web/machinery.py`).  A new control of that kind is
    #: covered by adding its path here, not by remembering to ask in the route.
    machinery: tuple[str, ...] = ()

def _wanted() -> set[str] | None:
    raw = os.environ.get(ENV)
    if raw is None:
        return None
    return {part.strip() for part in raw.split(",") if part.strip()}


#: Directories that have a `module.py` this process could not use, by name,
#: with the reason in words: it did not import, it names itself otherwise than
#: its directory, or what it requires is not here.  Filled by `present()`.
#: One module's fault must not stop the others - least of all `moduly lista`
#: and `migrate`, the commands one repairs it with.
_broken: dict[str, str] = {}


def broken() -> dict[str, str]:
    """The modules that were found and could not be used, with why."""
    present()
    return dict(_broken)


def _drop_unsupported(found: dict[str, Module]) -> None:
    changed = True
    while changed:
        changed = False
        for module in list(found.values()):
            missing = [name for name in module.requires if name not in found]
            if missing:
                _broken[module.name] = (
                    f"Moduł {module.name!r} wymaga {', '.join(missing)}, a tego "
                    "modułu nie ma albo jest uszkodzony.")
                del found[module.name]
                changed = True


@lru_cache(maxsize=1)
def present() -> tuple[Module, ...]:
    """Every module whose directory is here, in dependency order.

    A module comes after everything it requires or enhances, so a listener
    or a stage of a module that builds on another runs after that other's.
    Among modules with no order between them, by name, so the order is the
    same on every machine.
    """
    wanted = _wanted()
    found: dict[str, Module] = {}
    _broken.clear()
    for path in sorted(_HERE.iterdir()):
        if not (path / "module.py").is_file():
            continue
        if wanted is not None and path.name not in wanted:
            continue
        try:
            module = importlib.import_module(f"{__name__}.{path.name}.module").MODULE
        except Exception as exc:                   # noqa: BLE001 - kept, and said where it is read
            _broken[path.name] = f"{type(exc).__name__}: {exc}"
            continue
        if module.name != path.name:
            _broken[path.name] = (
                f"Moduł w katalogu {path.name!r} nazywa się {module.name!r}; "
                "nazwa modułu to nazwa jego katalogu.")
            continue
        found[module.name] = module
    # A module whose `requires` is not here cannot stand, and neither can one
    # that requires it: dropped one by one until the set holds together.
    _drop_unsupported(found)
    # Contributions that name a point nobody offers, or an owner the module
    # does not say it leans on (`hooks.check`), are a module's mistake: it is
    # left out with the others that do not hold together, and said - and so,
    # once more, is every module that requires one left out here.
    from .hooks import check

    for name, why in check(found).items():
        _broken[name] = why
        del found[name]
    _drop_unsupported(found)
    ordered: list[Module] = []

    def visit(module: Module, path: tuple[str, ...]) -> None:
        if module in ordered:
            return
        if module.name in path:
            raise RuntimeError(f"Zależności modułów tworzą cykl: {' -> '.join(path)}")
        for name in sorted(module.requires + module.enhances):
            # `enhances` is a preference about order, not a need: two modules may enhance each
            # other (one offers a point on its page, the other adds to it and also adds to the
            # first's), and the one reached second then simply comes first.  Only `requires`
            # that comes back round is a cycle.
            if name in found and not (name in path and name not in module.requires):
                visit(found[name], path + (module.name,))
        ordered.append(module)

    for name in sorted(found):
        visit(found[name], ())
    return tuple(ordered)


def template_dirs() -> list[Path]:
    """Each module present's own templates (`web/templates/` in its directory).

    Every module present, not only the active ones: the loader is built once,
    with the application, and a module switched on later must find its pages.
    """
    return [path for module in present()
            if (path := _HERE / module.name / "web" / "templates").is_dir()]


def names() -> tuple[str, ...]:
    return tuple(module.name for module in present())


def has(name: str) -> bool:
    return name in names()


def get(name: str) -> Module | None:
    return next((m for m in present() if m.name == name), None)


def load(spec: str) -> Any:
    """`"package.module:attribute"` -> the attribute; `"package.module"` -> the module."""
    module_name, _, attribute = spec.partition(":")
    module = importlib.import_module(module_name)
    return getattr(module, attribute) if attribute else module


#: The extension points wired in once, when a process starts: taken from
#: every module present whatever its state, because they cannot be unwired
#: without a restart.  A request reaching a router of a module that is not
#: active is turned away by its gate (`web/gate.py`) instead.
WIRED_AT_START = frozenset({
    "db_mixins", "routers", "cli", "jobs", "job_api", "jinja_globals",
    "on_startup", "aftermath", "settings", "pinned_off", "stop_threads",
    "vocabulary", "shared_text_paths", "placement_columns", "source_addresses", "request_gates",
    "no_follow_up", "shared_jobs", "network_jobs", "parcel",
})

#: `() -> set of names | None`: the modules switched on, as the database says.
#: `None` - no source, or a source that cannot answer - means every module
#: present.
_state_source: Callable[[], set[str] | None] | None = None


def use_state(source: Callable[[], set[str] | None] | None) -> None:
    """Install the process's state source - or remove it, with `None`."""
    global _state_source
    _state_source = source


def active() -> tuple[Module, ...]:
    """Every module present and switched on, in dependency order.

    A module whose `requires` is not active is not active either: it would
    be a module without what it stands on.  One that only `enhances` another
    stays - it loses the integration and nothing else.
    """
    found = tuple(module for module in present() if not is_pinned_off(module))
    switched_on = _state_source() if _state_source is not None else None
    if switched_on is None:
        return found
    on: list[Module] = []
    for module in found:
        if module.name in switched_on and all(
                name in {m.name for m in on} for name in module.requires):
            on.append(module)
    return tuple(on)


def is_pinned_off(module: Module) -> bool:
    """Whether this process's environment keeps `module` off (`Module.pinned_off`)."""
    return any(load(spec)() for spec in module.pinned_off)


def fetching_is_scheduled() -> bool:
    """Whether an active module keeps the providers' documents current itself."""
    return any(module.schedules_fetching for module in active())


def is_active(name: str) -> bool:
    return any(module.name == name for module in active())


def hidden_texts(alias: str = "t") -> str:
    """` AND ...` keeping out the stored texts of modules present but off.

    A module switched off leaves its texts in `act_texts` - the texts it placed
    or built - and the core's reading and search would go
    on finding them.  Empty when every module present is active, which is the
    ordinary case and leaves the core's SQL exactly as it was.  `COALESCE`
    because a text whose `kind` is NULL makes `kind IN (...)` NULL, and `NOT
    NULL` would keep out the very texts the condition does not name.
    """
    if _state_source is None:
        return ""
    on = {module.name for module in active()}
    conditions = [load(spec).format(t=alias) for module in present()
                  if module.name not in on for spec in module.owned_texts]
    if not conditions:
        return ""
    return " AND NOT COALESCE(" + " OR ".join(f"({c})" for c in conditions) + ", FALSE)"


def contributions(point: str) -> Iterator[tuple[Module, Any]]:
    """Every entry of one extension point, with the module that offers it.

    The entries are what `Module` declares - strings, or `(x, string)` pairs -
    unresolved: a caller loads what it needs when it needs it, so asking
    which modules have routers does not import any of them.  From every
    module present for a point in `WIRED_AT_START`, from every module active
    for the rest.
    """
    for module in (present() if point in WIRED_AT_START else active()):
        for entry in getattr(module, point):
            yield module, entry


def fragments(slot: str) -> list[str]:
    """The templates the modules active put into one slot of a core template.

    Asked on every render (a template's `{% for f in fragments('slot') %}`), so
    that switching a module off takes its markup off the next page; the
    templates themselves are found among every module's present
    (`template_dirs`).
    """
    return [template for module in active() for name, template in module.fragments
            if name == slot]


def import_form_context(settings: Any) -> dict[str, Any]:
    """What the modules active add to the page that carries the import form."""
    out: dict[str, Any] = {}
    for _module, spec in contributions("import_form"):
        out.update(load(spec)(settings))
    return out


def import_options(form: Any, settings: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """What the modules active read from the posted import form.

    The options, merged, for `after_import`; and the notes, for the run.
    """
    options: dict[str, Any] = {}
    notes: dict[str, Any] = {}
    for _module, spec in contributions("import_options"):
        got_options, got_notes = load(spec)(form, settings)
        options.update(got_options)
        notes.update(got_notes)
    return options, notes


@dataclass(frozen=True)
class UpdateAction:
    """One piece of work a module starts from the update form.

    `field` is the job's own name (what the claim, the cards and
    `jobs.labels.JOBS` key on), `variant` the sentence the run log keeps and
    `start` the function `(settings, run_id, reference, variant) -> None` that
    puts it on the queue.
    """

    field: str
    variant: str
    start: Callable[..., Any]


def update_action(posted: Any) -> UpdateAction | None:
    """The first work a module active reads out of a posted update form."""
    for _module, spec in contributions("update_actions"):
        found = load(spec)(posted)
        if found is not None:
            return found
    return None


def cli_notes(db: Any, act: Any, command: str) -> list[str]:
    """What the modules active add to a command's report on one act."""
    return [line for _module, spec in contributions("cli_notes")
            for line in load(spec)(db, act, command)]


def resolve_act(act: Any, client: Any) -> tuple[Any, dict, str | None]:
    """The act to work on, its metadata, and a sentence saying what was
    imported where that is not what was asked for.

    The first module active that recognises the address answers; with none, the
    act is the one asked for and the sentence is `None`.  Raises `EliError`
    like the client call it wraps.
    """
    from ..ids import ActId, parse_act_id

    act = act if isinstance(act, ActId) else parse_act_id(act)
    for _module, spec in contributions("act_resolvers"):
        found = load(spec)(act, client)
        if found is not None:
            return found
    return act, client.act_metadata(act), None


def vocabulary_dict(attribute: str) -> dict[str, Any]:
    """One mapping of plain data, merged from the `vocabulary` of every module.

    From every module present rather than active, like the vocabulary itself:
    a run recorded while the module was on is still named when it is off.
    """
    merged: dict[str, Any] = {}
    for _module, spec in contributions("vocabulary"):
        merged.update(getattr(load(spec), attribute, {}))
    return merged


def dormant_keys(attribute: str) -> frozenset[str]:
    """The keys of one vocabulary mapping that only a module not active names.

    The vocabulary is read from every module present, so that a text, a run or
    a check recorded while a module was on is still called by its name when it
    is off.  A page that *lists* what exists - the glossary, the legend - must
    not list those: a module that is switched off has nothing to explain.
    """
    named_by_active = {key for module, spec in contributions("vocabulary")
                       if module in active() for key in getattr(load(spec), attribute, {})}
    named = {key for _module, spec in contributions("vocabulary")
             for key in getattr(load(spec), attribute, {})}
    return frozenset(named - named_by_active)


def vocabulary_tuple(attribute: str) -> tuple[Any, ...]:
    """One sequence of plain data, concatenated from the `vocabulary` of every
    module present (see `vocabulary_dict` for why present rather than active)."""
    gathered: list[Any] = []
    for _module, spec in contributions("vocabulary"):
        gathered.extend(getattr(load(spec), attribute, ()))
    return tuple(gathered)


def import_page() -> str:
    """Where an import returns to when its form did not say: the page a module
    active names for it (`Module.import_page`), the front page otherwise."""
    return next((module.import_page for module in active() if module.import_page), "/")


def declared_areas() -> list[Area]:
    """Every area of the modules active, by `order`: those declared as `Area`,
    and the legacy `home` entries (with the prefixes `area_prefixes` names
    for them) turned into the same thing."""
    found: list[Area] = []
    for module in active():
        found.extend(module.areas)
        for order, path, key, title in module.home:
            found.append(Area(
                order=order, path=path, key=key, label=module.label, title=title,
                prefixes=tuple(prefix for prefix, area in module.area_prefixes
                               if area == key)))
    return sorted(found, key=lambda area: area.order)


def declared_tools() -> list[Tool]:
    """Every entry of the "Narzędzia" menu, by `order`: the declared `Tool`s
    and the legacy `header_links`.  Of those, an entry the module showed in
    the pages of one area only is a tool for the whole menu now, since a
    menu that changes with the page is one nobody learns."""
    found: list[Tool] = []
    for module in active():
        found.extend(module.tools)
        found.extend(Tool(order=order, path=href, label=label, title=title)
                     for order, href, label, title, _shown_in in module.header_links)
    return sorted(found, key=lambda tool: tool.order)


def area_keys() -> set[str]:
    """The keys of the areas of the modules active."""
    return {area.key for area in declared_areas()}


def act_switch() -> tuple[str, str] | None:
    """Where another module active has a page of this act to offer from the
    tekst ujednolicony's area, as `(label, path)`, or `None` where none does -
    a link to a page behind a closed gate is a link to an error."""
    return next((module.act_switch for module in active() if module.act_switch), None)


def act_page_elsewhere(path: str) -> str | None:
    """Where the act page `path` is read when no module active owns the act's
    own area, or `None` where one does or nobody offers another place.

    The act's own pages (`/act/...`) are the core's, and with a module that dates
    versions they are where a reader works on the act's history.  Without it they are
    a second copy of the tekst ujednolicony's pages with tabs about stages and
    downloads that do not exist - and every search result led there.
    """
    if "os" in area_keys():
        return None
    for _module, spec in contributions("act_fallback"):
        target = load(spec)(path)
        if target:
            return target
    return None


def no_follow_up() -> frozenset[str]:
    """The jobs the modules present say need no page check after them."""
    return frozenset(name for _module, name in contributions("no_follow_up"))


def shared_jobs() -> frozenset[str]:
    """The jobs the modules present say may share the queue (`Module.shared_jobs`)."""
    return frozenset(name for _module, name in contributions("shared_jobs"))


def network_jobs() -> frozenset[str]:
    """The jobs the modules present say make requests to the outside (`Module.network_jobs`)."""
    return frozenset(name for _module, name in contributions("network_jobs"))


def placement_columns() -> tuple[str, ...]:
    """The columns the modules present add to a text's placement."""
    return tuple(column for _module, column in contributions("placement_columns"))


def placement_of(text: Any) -> dict[str, Any] | None:
    """What `place_version` was given for a stored text, to give it again.

    `None` for a text that was never placed.  A re-read of a stored file puts
    the text back exactly where it stood, and the core does not know what the
    modules record beside the date: each column they declared is carried over
    by name.
    """
    if text["kind"] is None:
        return None
    keys = set(text.keys())
    return {
        "kind": text["kind"], "valid_from": text["valid_from"],
        "incomplete": bool(text["incomplete"]),
        "incomplete_note": text["incomplete_note"],
        **{column: text[column] for column in placement_columns() if column in keys},
    }


def source_act(text: Any, fallback: Any) -> Any:
    """Which act's address a stored text's file was downloaded under.

    Its own act's, unless a module knows the file came from somewhere else:
    that is where the download cache keeps it, and where a reader of the file
    has to look.
    """
    from ..ids import ActIdError, parse_act_id

    for _module, spec in contributions("source_addresses"):
        address = load(spec)(text)
        if address:
            try:
                return parse_act_id(address)
            except ActIdError:
                continue
    return fallback


def fileless_report(db: Any, text: Any, approved: Any) -> Any:
    """The checks of a text no file stands behind, from the module that built it.

    `None` where no module active claims the text.
    """
    for _module, spec in contributions("fileless_checks"):
        found = load(spec)(db, text, approved)
        if found is not None:
            return found
    return None


def update_field_handlers() -> dict[str, Callable[..., Any]]:
    """`Module.update_fields` of every module active, merged."""
    return {field: handler for _module, spec in contributions("update_fields")
            for field, handler in load(spec).items()}


def review_kinds() -> tuple[str, ...]:
    """The kinds of finding the modules active give a review view of their own."""
    return tuple(kind for module in active() for kind in module.review_kinds)


def favorites(db: Any) -> set[str]:
    """The acts marked as favorites by the modules active; empty where none keeps them."""
    return {eli for _module, spec in contributions("favorites") for eli in load(spec)(db)}


def stage_flows(kind: str, db: Any, ids: list) -> dict:
    """`{id: [Stage]}` for the texts of one kind, from the module that holds them; `{}` if none is active."""
    for _module, (name, spec) in contributions("stage_flows"):
        if name == kind:
            return load(spec)(db, list(ids))
    return {}


def loaded(point: str) -> list[Any]:
    """Every entry of an extension point whose entries are plain specs, resolved."""
    return [load(spec) for _module, spec in contributions(point)]


def emit(event: str, **payload: Any) -> None:
    """Tell every module listening for `event` that it happened.

    The core announces facts - a text was saved - and does not know who cares.
    A listener that raises takes the caller down with it, deliberately: an
    event the core announces is part of the work that announced it, not a
    notification it can afford to lose.
    """
    for _module, (name, spec) in contributions("listeners"):
        if name == event:
            load(spec)(**payload)


#: Announced, with `db`, `client`, `act_id` and `text_type`, whenever a text
#: fetched from the act's own address has been stored - by the CLI, a form, a
#: job or a stage of the whole import.  `unified` keeps its register of what
#: the source serves by listening.
TEXT_FETCHED = "text_fetched"

#: Announced, with `db`, `act_id` and `text_id`, when a parsed text's units,
#: footnotes and margin notes have been written - inside the import's own
#: transaction, before it commits.  A module may compare
#: the notes with what it holds.
TEXT_STORED = "text_stored"

#: Announced, with `db`, `act_id` and `fields` (the names posted with a true
#: value), when `POST /act/.../aktualizuj` has claimed the act and before any
#: job starts - the one moment a module can undo something the job is about
#: to rebuild, such as a module's clearing job, which throws its verdicts
#: away before a rebuild, inside the claim so a refused run loses nothing.
UPDATE_CLAIMED = "update_claimed"


def reset() -> None:
    """Forget what was found - for a test that changes `POLISH_LAW_TOOLKIT_MODULY`."""
    present.cache_clear()
