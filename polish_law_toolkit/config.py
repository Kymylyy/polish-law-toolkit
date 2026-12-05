"""Runtime configuration for the ELI importer."""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from dotenv import dotenv_values

from .fileio import write_atomically

DEFAULT_API_BASE = "https://api.sejm.gov.pl/eli"
DEFAULT_USER_AGENT = "polish-law-toolkit/1.0 (+https://api.sejm.gov.pl/eli_pl.html)"

#: Settings a person may change from the interface, kept in `data/settings.json`
#: beside the token file and ignored by git for the same reason.
SETTINGS_FILE = "settings.json"

_REPO_ROOT = Path(__file__).resolve().parents[1]


@lru_cache(maxsize=1)
def _dotenv_files() -> tuple[Path, ...]:
    """The `.env` files to read, the nearest first.

    The checkout's own, and then the main checkout's.  A worktree has no `.env`
    of its own - the file is not in git - and a session started in one must
    still reach the database the main checkout uses, so the second is found
    through `git rev-parse --git-common-dir`.
    """
    files = [_REPO_ROOT / ".env"]
    try:
        common = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"], cwd=_REPO_ROOT,
            capture_output=True, text=True, timeout=10, check=True).stdout.strip()
        main = (_REPO_ROOT / common).resolve().parent / ".env"
        if main not in files:
            files.append(main)
    except (OSError, subprocess.SubprocessError):
        pass
    return tuple(files)


@lru_cache(maxsize=8)
def _read_dotenv(path: Path) -> dict[str, str]:
    return {k: v for k, v in dotenv_values(path).items() if v} if path.is_file() else {}


def setting_from_environment(name: str) -> str:
    """A value from the process environment, else from the nearest `.env`.

    Read into the result and never into `os.environ`: the production address
    must not become part of the environment of every test and every child
    process that happens to start from here.
    """
    if os.environ.get(name):
        return os.environ[name]
    for path in _dotenv_files():
        value = _read_dotenv(path).get(name)
        if value:
            return value
    return ""


def _default_root() -> Path:
    return Path(os.environ.get("POLISH_LAW_TOOLKIT_HOME", Path.cwd() / "data"))


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


@dataclass
class CoreSettings:
    """Everything the core needs to know about its environment.

    `Settings` is this and each module's own part (`Module.settings`),
    composed below the way `Database` is composed from mixins - so a module's
    settings leave with its directory (docs/plan-modularyzacji.md, §5.5).
    """

    root: Path = field(default_factory=_default_root)
    api_base: str = DEFAULT_API_BASE
    user_agent: str = DEFAULT_USER_AGENT
    timeout: float = 120.0
    max_retries: int = 4
    backoff: float = 1.5

    #: The database, as an SQLAlchemy URL (`postgresql+psycopg://...`).
    database_url: str = field(
        default_factory=lambda: setting_from_environment("POLISH_LAW_TOOLKIT_DATABASE_URL"))

    #: How many single-act jobs (an import, a reprocess of one act) may run at
    #: once, each in a process of its own.  `1` keeps the queue strictly
    #: serial, which is right for a machine that has to stay usable beside it;
    #: on a many-core one with the memory for it (each worker holds a PDF and
    #: its page images - roughly a gigabyte at peak) raise it.  Sweeps over the
    #: library and anything that changes the schema never share the queue.
    parallel_jobs: int = field(
        default_factory=lambda: max(1, int(_env("POLISH_LAW_TOOLKIT_ROWNOLEGLE_ZADANIA", "1") or 1)))

    #: How many requests to the Sejm API may be in flight at once, counted over
    #: every job on this machine (`api_gate`).  Below `parallel_jobs` it
    #: queues requests instead of letting the API refuse them; `0` removes the
    #: limit.
    api_slots: int = field(
        default_factory=lambda: max(0, int(_env("POLISH_LAW_TOOLKIT_API_ROWNOLEGLE", "4") or 4)))

    #: How many of those places work in the background may take at most
    #: (`EliClient.background`).  The rest stay free for a person's click; with
    #: the default of one, a long fetch in the background is never more than
    #: one request ahead of anybody waiting.
    api_background_slots: int = field(
        default_factory=lambda: max(1, int(_env("POLISH_LAW_TOOLKIT_API_TLO", "1") or 1)))

    #: Deliberately absent from `ENV_FOR`: for these two the environment
    #: variable is only the starting value (the default above reads it), and
    #: what the settings page stored wins.  The machine a server runs on is
    #: what decides how many jobs it can carry, and a person who finds the
    #: queue too slow or too heavy should be able to say so on the page rather
    #: than in a shell - an environment that pinned the value would make the
    #: form read-only on exactly the machine (a many-core one with the
    #: variable set in `.env`) where it is most wanted.
    STORED_FIELDS = ("parallel_jobs", "api_slots", "files_in_postgres", "offline")
    NUMERIC_FIELDS = ("parallel_jobs", "api_slots", "files_in_postgres", "offline")

    #: `1`: this installation is offline.  The jobs that would make a request to
    #: the outside (the source's API and whatever the modules reach) are not started and the schedule does not ask for them, so they neither
    #: fail one by one nor stand in the queue's line; the jobs that work on what
    #: is already stored go on.  Like `parallel_jobs`, the environment variable
    #: is only the starting value: a person on a train switches this on the
    #: settings page, not in a shell, and `offline.is_offline` reads the stored
    #: value afresh so that every server on the same data directory obeys it.
    offline: int = field(
        default_factory=lambda: 1 if _env("POLISH_LAW_TOOLKIT_OFFLINE", "0") not in ("", "0") else 0)

    #: `1`: the downloaded source files (the PDFs and HTML under `cache_dir`) are kept in the
    #: database (`stored_files`, see `filestore`) instead of on disk.  Where a machine has
    #: the database but is short of disk, or the data has to travel with `kopia`, one place
    #: is easier to look after than a folder beside it.  Like the two above, the environment
    #: variable is only the starting value, so the settings page can change it.  What is
    #: already on disk stays readable (a read looks in both places), and `pliki przenies`
    #: moves it across.
    files_in_postgres: int = field(
        default_factory=lambda: 1 if _env("POLISH_LAW_TOOLKIT_PLIKI_W_POSTGRES", "0") not in ("", "0") else 0)

    @property
    def cache_dir(self) -> Path:
        """Downloaded source documents, keyed by ELI id and file name."""
        return self.root / "cache"

    @property
    def exports_dir(self) -> Path:
        """Built exports of a whole run, one zip per run.

        On disk rather than in a temporary directory, unlike `/export.zip`:
        these are jobs that take minutes to an hour, so the reader is not
        holding a request open for them and has to be able to come back for the
        file afterwards.
        """
        return self.root / "eksporty"

    @property
    def packages_dir(self) -> Path:
        """Packages of processed acts, made here or brought from another machine.

        Under `root`, so already ignored by git; created when the first one is
        made or uploaded.
        """
        return self.root / "paczki"

    @property
    def settings_path(self) -> Path:
        """Settings a person changed from the interface.

        Under `root`, which is already ignored by git, so nothing here can be
        committed by accident.
        """
        return self.root / SETTINGS_FILE

    def ensure_dirs(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.exports_dir.mkdir(parents=True, exist_ok=True)


def _compose() -> type:
    """`Settings`: each module's part first, so its properties win over the
    core's defaults where it overrides one, and the core's last."""
    from . import modules

    parts = tuple(modules.loaded("settings"))
    return dataclass(type("Settings", (*parts, CoreSettings), {
        "__module__": __name__, "__qualname__": "Settings",
        "__doc__": "Everything the pipeline needs to know about its environment."}))


Settings = _compose()

#: Which environment variable pins which field, which fields the settings
#: page may write, and which of those are numbers - each module's own lists
#: (`ENV_FOR`, `STORED_FIELDS`, `NUMERIC_FIELDS` on its part), together.
ENV_FOR: dict[str, str] = {k: v for part in Settings.__mro__
                           for k, v in vars(part).get("ENV_FOR", {}).items()}
STORED_FIELDS: tuple[str, ...] = tuple(name for part in Settings.__mro__
                                       for name in vars(part).get("STORED_FIELDS", ()))
NUMERIC_FIELDS: tuple[str, ...] = tuple(name for part in Settings.__mro__
                                        for name in vars(part).get("NUMERIC_FIELDS", ()))


def pinned_by_env(settings: Settings) -> dict[str, str]:
    """Which settable fields the environment is holding, and to what.

    A form that quietly loses its value is worse than one that refuses it, so
    the page names these and does not offer to change them.
    """
    return {field: os.environ[name]
            for field, name in ENV_FOR.items() if name in os.environ}


def read_overrides(settings: Settings) -> dict:
    """Whatever is stored, or nothing.  A broken file is not an error here:
    the interface must still come up so it can be corrected."""
    try:
        stored = json.loads(settings.settings_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return stored if isinstance(stored, dict) else {}


def load_overrides(settings: Settings) -> Settings:
    """Apply the stored settings, but never over the environment.

    Precedence is environment > stored file > built-in default.  A deployment
    that pins a value in its environment means it; the page can say so and
    leave it alone.

    Called from `settings_from_args`, not from `Settings()`, so a bare
    `Settings()` - which the tests and the clients that fall back to it both build -
    still reads nothing from disk.
    """
    stored, pinned = read_overrides(settings), pinned_by_env(settings)
    for name in STORED_FIELDS:
        if name in stored and name not in pinned:
            value = stored[name]
            if name in NUMERIC_FIELDS:
                try:
                    value = int(value)
                except (TypeError, ValueError):
                    continue
            elif not isinstance(value, str):
                continue
            setattr(settings, name, value)
    return settings


def save_overrides(settings: Settings, values: dict) -> Settings:
    """Store the settable fields and apply them to the live object.

    Applied as well as written so a change takes effect without a restart -
    `create_app` closes over one `Settings`, and everything downstream reads
    it through that.
    """
    settings.ensure_dirs()
    stored = read_overrides(settings)
    stored.update({k: v for k, v in values.items() if k in STORED_FIELDS})
    write_atomically(settings.settings_path, (
        json.dumps(stored, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    return load_overrides(settings)


def settings_from_args(root: str | os.PathLike[str] | None = None) -> Settings:
    s = Settings() if root is None else Settings(root=Path(root))
    s.ensure_dirs()
    return load_overrides(s)
