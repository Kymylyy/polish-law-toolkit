"""Fixtures every test file may use, and the path setup that lets it.

The shared *data* lives in `helpers/`, not here: a constant or a builder is
not a fixture, and putting it behind one only makes it harder to call from a
loop.  What stays here is what pytest has to own - the autouse guards against
a developer's own environment and the network, and the four session-scoped PDF
excerpts, which are expensive enough to be worth parsing once.

`helpers.pdf` is re-exported so that `from conftest import build, line` -
which some twenty files say - keeps meaning what it always did.
"""

from __future__ import annotations

import sys
from pathlib import Path


import pytest

# The repository root, for `polish_law_toolkit`, and `tests/`, for `helpers` and for the
# test files that borrow from one another (`from test_pipeline import ...`).
# This file stands at the root rather than in `tests/` so that the tests a
# module keeps in its own directory (`polish_law_toolkit/modules/<name>/tests/`,
# docs/plan-modularyzacji.md §3) get the same fixtures as the core's.
sys.path.insert(0, str(Path(__file__).resolve().parent / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
# And each module's own tests, for the tests of one module that borrow a
# fixture from a file of another part (`from test_web import client`).
for _tests in sorted((Path(__file__).resolve().parent / "polish_law_toolkit" / "modules").glob("*/tests")):
    sys.path.append(str(_tests))

from helpers.pdf import (FIXTURES, LADDER, build, find,  # noqa: E402,F401
                         line, numbered)
from polish_law_toolkit.parsing import build_tree  # noqa: E402
from polish_law_toolkit.pdf import extract_document  # noqa: E402
from polish_law_toolkit.pdf.layout import PdfDocument  # noqa: E402

try:
    from helpers import marking  # noqa: E402
except ImportError:      # a published copy does not carry it
    marking = None


def pytest_configure(config):
    """Load what the full tree adds to a run, and what the modules bring.

    Two optional things, both absent from a published copy and neither
    needed there.  `helpers.marking` marks every test with its part, so that
    `-m unified` runs the suite a part at a time (docs/plan-modularyzacji.md).
    And a module's tests directory may hold `plugin_*.py` files - fixtures
    its tests rely on in every test, which a `conftest.py` there could not
    offer (a second `conftest` would shadow this one's `from conftest import`).
    """
    if marking is not None:
        marking.register(config)
    modules = Path(__file__).resolve().parent / "polish_law_toolkit" / "modules"
    for plugin in sorted(modules.glob("*/tests/plugin_*.py")):
        config.pluginmanager.import_plugin(plugin.stem)


def pytest_collection_modifyitems(config, items):
    if marking is not None:
        marking.mark(items)


@pytest.fixture(autouse=True)
def interface_in_polish(monkeypatch):
    """The tests read Polish pages.  A published copy greets a newcomer in English
    (`i18n.SHIPPED_LANGUAGE`), so the language is pinned here, in the source tree and
    in the copy alike; the tests of the choice itself set their own."""
    monkeypatch.setenv("POLISH_LAW_TOOLKIT_LANGUAGE", "pl")


@pytest.fixture(autouse=True)
def jobs_in_process(monkeypatch):
    """Run job bodies on a thread of this process, not in a child.

    A mode, not a mock.  In the server every job is a child process, because
    that is the only way to kill one; here it would be a five-second
    interpreter start per job, and - far worse - a process that cannot see
    `monkeypatch.setattr(acts.whole, "import_everything", ...)`, which is how
    most of these tests say what the job should find.  `runner.start` still
    goes through `threading.Thread`, so `_inline_threads` keeps working too.

    The price is stated plainly: nothing the suite runs this way can be killed,
    so the kill itself is tested against the spawn seam rather than through it.
    """
    from polish_law_toolkit.jobs import runner

    monkeypatch.setattr(runner, "IN_PROCESS", True)


@pytest.fixture(autouse=True)
def stop_watcher_after():
    """Never let a module's background thread outlive its own test.

    `create_app` starts whatever a module present asks it to
    (`Module.stop_threads` is the other end of that), but the thread is a
    process-wide singleton, and a bare `TestClient(app)` (most callers here)
    never fires the shutdown event that would stop it.  Left alone, the
    *first* test to start one would leave it polling its own already-deleted
    `tmp_path` database for the rest of the run.
    """
    yield
    _stop_module_threads()


def _stop_module_threads() -> None:
    """Whatever thread a module present started with an app, such as the schedule
    of looking at the source (`Module.stop_threads`).  Asked of the registry,
    so a copy without a module has nothing to stop."""
    from polish_law_toolkit import modules

    for stop in modules.loaded("stop_threads"):
        stop()
    from polish_law_toolkit.plans import scheduler

    scheduler.stop_scheduler()


@pytest.fixture(autouse=True)
def module_states_forgotten():
    """Every test starts with every module present active.

    `create_app` makes the registry follow the database's module states
    (`modules/state.py`); left installed, that would carry one test's
    database - and whatever it switched off - into the next.
    """
    yield
    from polish_law_toolkit import modules

    modules.use_state(None)


@pytest.fixture(autouse=True)
def abandoned_runs_forgotten():
    """A run stopped while no thread worked on it must not be abandoned for the next test.

    `jobs.runner._abandoned` holds the numbers of runs the stop button asked a
    thread to give up, and only that thread takes a number out.  A stop
    pressed on a run nobody was working on leaves its number there, and the
    database of the next test numbers its first run from 1 again: the job
    starts, finds itself abandoned and returns without finishing the run, so
    a test that did nothing wrong fails for the one before it.
    """
    yield
    from polish_law_toolkit.jobs import runner

    runner._abandoned.clear()


@pytest.fixture(autouse=True)
def no_plan_thread(monkeypatch):
    """Keep the scheduler's thread out of every test that builds an app.

    `create_app` starts it for a real server; left running it would claim a run
    and go to the source the first time a test waited long enough.  The tests
    of the plans call `tick` themselves.
    """
    from polish_law_toolkit.plans import scheduler

    monkeypatch.setattr(scheduler, "start_scheduler", lambda *a, **k: None)


@pytest.fixture(autouse=True)
def no_schedule(monkeypatch):
    """Keep the twice-a-day sweep of the source out of every test.

    `create_app` starts the scheduler whenever `unified_check_hours` is
    positive, which is its default; it would claim a run and fetch the
    library the first time a test built an app.  The tests of the schedule
    itself pass `Settings(unified_check_hours=12)` and call `tick` directly.
    """
    monkeypatch.setenv("POLISH_LAW_TOOLKIT_SPRAWDZAJ_U_CO_GODZIN", "0")


@pytest.fixture(autouse=True)
def no_reparse_on_start(monkeypatch):
    """Keep the re-reading a server starts for an outdated parser out of every test.

    `create_app` would claim a run and read the stored texts of any test that left one
    stamped by another version; the tests of that start pass `unified_reparse_on_start=1`.
    """
    monkeypatch.setenv("POLISH_LAW_TOOLKIT_ODCZYT_PONOWNY_PRZY_STARCIE", "0")


@pytest.fixture(autouse=True)
def no_tesseract(monkeypatch):
    """Keep a machine's own Tesseract out of the suite.

    The import leaves every page `w_kolejce` when Tesseract is there, and the
    queued job then reads them at ~1.5 s a page, so a developer with the binary
    installed would see every test that imports an excerpt take seconds longer
    and one without it would not - a suite whose speed depends on what is
    installed.  The OCR tests say
    `monkeypatch.setattr(tesseract, "available", ...)` themselves, or are
    marked `slow` and skipped without the binary.
    """
    from polish_law_toolkit.visual import ocr

    monkeypatch.setattr(ocr, "available", lambda: False)


class NetworkInTest(RuntimeError):
    """A test reached for the network.

    A `RuntimeError` rather than an `OSError` on purpose: `EliClient._request`
    retries every `OSError` with a backoff and then reports it as an ordinary
    `EliError`, which a test expecting a failed download would accept - so a
    stub that forgot to override `_request` would pass, slowly, for the wrong
    reason.  Nothing in the import path catches this one short of a stage
    boundary, where it is at least named.
    """


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Refuse every name lookup and every internet socket connection.

    The suite is offline by construction - fixtures serve the PDFs, stubs the
    API - and this is what keeps it so when a stub is incomplete.  Unix
    sockets stay open, and nothing here reaches a child process: the one
    `slow` test that starts a real worker talks to it over a pipe.
    `TestClient` calls the app in process and opens no socket at all.
    """
    import socket

    def refuse(*args, **kwargs):
        raise NetworkInTest(f"a test tried to reach the network: {args[1:] or args}")

    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex
    # Windows has no `socket.AF_UNIX` before Python 3.13, and there anyio's
    # blocking portal (what `TestClient` is built on) makes its wake-up pair
    # over loopback instead: `socket.socketpair` connects 127.0.0.1 to itself.
    # Neither reaches anything outside the machine, so both stay open; without
    # this every `TestClient` test failed on Windows with an `AttributeError`.
    unix = getattr(socket, "AF_UNIX", None)

    def local(sock, address) -> bool:
        if unix is not None and sock.family == unix:
            return True
        host = address[0] if isinstance(address, tuple) and address else None
        return host in ("127.0.0.1", "::1", "localhost")

    def connect(self, address, *rest):
        if local(self, address):
            return real_connect(self, address, *rest)
        refuse(self, address)

    def connect_ex(self, address, *rest):
        if local(self, address):
            return real_connect_ex(self, address, *rest)
        refuse(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "gethostbyname", refuse)


def _load(name: str) -> tuple[PdfDocument, object]:
    doc = extract_document((FIXTURES / name).read_bytes())
    return doc, build_tree(doc)


@pytest.fixture(scope="session")
def cit():
    return _load("cit_excerpt.pdf")


@pytest.fixture(scope="session")
def kpc():
    return _load("kpc_excerpt.pdf")


@pytest.fixture(scope="session")
def vat():
    return _load("vat_excerpt.pdf")


@pytest.fixture(scope="session")
def gloge():
    """Pages 1, 36, 37 of the Global Minimum Tax act (DU/2024/1685).

    Page 1 carries real footnotes (1-2, in a normal text face); page 36 a
    stacked formula with no bar (art. 26); page 37 a fraction with a drawn bar
    (art. 27 ust. 1) - the case that used to leave a dangling `" ."` in the
    stored text and contaminate whatever footnote happened to be open.
    """
    return _load("gloge_excerpt.pdf")


# --------------------------------------------------------------- PostgreSQL
#
# What a test sees is the address `postgresql+psycopg://sejm@127.0.0.1:5432/
# sejm_test_lazy`, which exists nowhere: it is a placeholder in the environment
# that `engine.rewrite_url` turns, on first use, into a database made for this
# run.  Two things follow.  A test of the parser, which never opens a
# connection, does not wait for a server.  And no test can reach the database
# the application uses - not through `Settings`, which reads the placeholder,
# and not by naming a path, which `Connection.path_resolver` maps to a test
# database too.
#
# The run's database is cloned from a template that the migrations made, so
# what the suite tests is the schema Alembic builds and not a second copy of
# it.  After each test that opened a connection the database is emptied,
# because the code under test commits.

import os  # noqa: E402
import threading  # noqa: E402

from helpers import postgres as pg  # noqa: E402
from polish_law_toolkit.config import setting_from_environment  # noqa: E402
from polish_law_toolkit.db import engine as _engine  # noqa: E402
from polish_law_toolkit.db.connection import Connection  # noqa: E402

SENTINEL = "postgresql+psycopg://sejm@127.0.0.1:5432/sejm_test_lazy"


class _Run:
    """The databases of one pytest run, made when first asked for."""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.url: str | None = None          # the run's database
        self.template: str | None = None     # its name
        self.server: str | None = None       # an address on the server, for admin
        self.names: list[str] = []           # everything to drop at the end
        self.paths: dict[str, str] = {}      # per test: path -> database url
        self.extras: list[str] = []          # per test: extra databases (urls)
        self.counter = 0

    def ensure(self) -> str:
        with self.lock:
            if self.url is not None:
                return self.url
            server = setting_from_environment("POLISH_LAW_TOOLKIT_TEST_DATABASE_URL")
            if not server:
                raise RuntimeError(
                    "POLISH_LAW_TOOLKIT_TEST_DATABASE_URL is not set; the tests that touch "
                    "the database need it (see .env.example).  It is an error "
                    "and not a skip: a run that skips thousands of tests exits 0.")
            production = setting_from_environment("POLISH_LAW_TOOLKIT_DATABASE_URL")
            if production and (pg.make_url(production).database
                               == pg.make_url(server).database):
                raise RuntimeError(
                    "POLISH_LAW_TOOLKIT_TEST_DATABASE_URL names the same database as "
                    "POLISH_LAW_TOOLKIT_DATABASE_URL; the suite empties its database.")
            self.server = server
            pg.sweep_orphans(server)
            template = pg.unique_name("tpl")
            pg.create_database(server, template)
            self.names.append(template)
            pg.migrate(pg.with_database(server, template))
            self.template = template
            run = pg.unique_name("run")
            pg.create_database(server, run, template=template)
            self.names.append(run)
            self.url = pg.with_database(server, run)
            return self.url

    # -- hooks installed on the application
    def rewrite(self, url: str) -> str:
        return self.ensure() if url == SENTINEL else url

    def resolve_path(self, path) -> str:
        key = os.fspath(path)
        with self.lock:
            if key in self.paths:
                return self.paths[key]
            if not self.paths:
                self.paths[key] = SENTINEL
            else:
                # A second database in one test (`old.sqlite3` beside `new`):
                # its own, cloned from the template.
                self.ensure()
                self.counter += 1
                name = pg.unique_name(f"x{self.counter}")
                pg.create_database(self.server, name, template=self.template)
                self.names.append(name)
                url = pg.with_database(self.server, name)
                self.extras.append(url)
                self.paths[key] = url
            return self.paths[key]

    # -- around a test
    def end_test(self) -> None:
        _stop_module_threads()
        with self.lock:
            for url in self.extras:
                _engine.forget_engine(url)
                pg.drop_database(self.server, pg.make_url(url).database)
            self.extras.clear()
            self.paths.clear()
            if self.url is not None:
                pg.end_stray_sessions(self.url)
                pg.empty(self.url)

    def shutdown(self) -> None:
        _engine.dispose_engines()
        if self.server:
            for name in reversed(self.names):
                pg.drop_database(self.server, name)


_RUN = _Run()
os.environ["POLISH_LAW_TOOLKIT_DATABASE_URL"] = SENTINEL
# Few and quick to give up: a connection a test forgot to close should fail the
# suite in seconds, not leave it waiting out the application's thirty.
os.environ.update(POLISH_LAW_TOOLKIT_POOL_SIZE="3", POLISH_LAW_TOOLKIT_POOL_OVERFLOW="3",
                  POLISH_LAW_TOOLKIT_POOL_TIMEOUT="10")


@pytest.fixture(autouse=True, scope="session")
def postgres_for_the_suite():
    _engine.rewrite_url = _RUN.rewrite
    Connection.path_resolver = staticmethod(_RUN.resolve_path)
    yield _RUN
    _engine.rewrite_url = None
    Connection.path_resolver = None
    _RUN.shutdown()


@pytest.fixture(autouse=True)
def database_emptied_after(postgres_for_the_suite):
    before = Connection.opened
    yield
    if Connection.opened != before:
        _RUN.end_test()


@pytest.fixture
def blank_database(postgres_for_the_suite):
    """Make empty databases on the suite's server; drop them afterwards."""
    server = postgres_for_the_suite
    server.ensure()
    made: list[str] = []

    def make() -> str:
        name = pg.unique_name(f"schema{len(made)}")
        pg.create_database(server.server, name)
        made.append(name)
        return pg.with_database(server.server, name)

    yield make
    for name in made:
        pg.drop_database(server.server, name)
