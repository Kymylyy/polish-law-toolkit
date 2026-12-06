"""The interface's language: Polish as written in the source, English from catalogs.

There is no gettext here and no compiled catalog.  A text is its own key: the
Polish sentence as the template or the code has it, so a reader of the source
sees what the page says, a text nobody translated yet falls back to exactly
that sentence, and adding a language is adding one JSON file per part.

Each part keeps its own strings, which is what lets the public modules travel
without the private ones: the core's live in `web/locale/<lang>.json`, a
module's in `modules/<name>/locale/<lang>.json`, and `load` reads only the
modules that are present.  The act's own text is never translated - only the
interface around it.

The language of a request is a contextvar, like the person (`web.person`), set
by one middleware from the `jezyk` cookie or `?jezyk=` and read by `tr`, so
neither a template nor a function that produces a label has to be handed it.
"""

from __future__ import annotations

import json
from contextvars import ContextVar
from pathlib import Path

DEFAULT = "pl"
#: The language a request is drawn in when nobody chose one.  `DEFAULT` is the
#: language the source is written in (a text is its own key), and stays "pl"; this
#: is what a person sees first.  A publication of the source tree writes "en" here
#: (`publication.build`), and `POLISH_LAW_TOOLKIT_LANGUAGE` overrides either.
SHIPPED_LANGUAGE = "en"
#: The languages the interface can be drawn in, with the name each calls itself.
LANGUAGES = {"pl": "Polski", "en": "English"}
COOKIE = "jezyk"

_HERE = Path(__file__).parent
CURRENT: ContextVar[str] = ContextVar("interface_language", default=DEFAULT)

_catalogs: dict[str, dict[str, str]] = {}


def catalog_files(lang: str) -> list[Path]:
    """The core's catalog and that of every module present, for one language."""
    from . import modules

    files = [_HERE / "web" / "locale" / f"{lang}.json"]
    files += [_HERE / "modules" / name / "locale" / f"{lang}.json" for name in modules.names()]
    return [path for path in files if path.is_file()]


def load(lang: str, *, refresh: bool = False) -> dict[str, str]:
    if refresh or lang not in _catalogs:
        merged: dict[str, str] = {}
        for path in catalog_files(lang):
            merged.update(json.loads(path.read_text(encoding="utf-8")))
        _catalogs[lang] = merged
    return _catalogs[lang]


def initial() -> str:
    """The language for somebody who has not chosen: the environment's, else the shipped one."""
    from .config import setting_from_environment

    wanted = setting_from_environment("POLISH_LAW_TOOLKIT_LANGUAGE").strip().lower()
    return wanted if wanted in LANGUAGES else SHIPPED_LANGUAGE


def choose(requested: str | None) -> str:
    """The language to draw a request in; anything unknown is the one a newcomer gets."""
    return requested if requested in LANGUAGES else initial()


def tr(text: str, /, **values: object) -> str:
    """The text in the current language, with `%(name)s` filled from `values`.

    An empty translation counts as missing, so a catalog can list a text it
    has not translated yet without the page going blank.
    """
    lang = CURRENT.get()
    if lang != DEFAULT:
        text = load(lang).get(text) or text
    return text % values if values else text


def finalize(value: object) -> object:
    """Translate, on its way into a page, a text that Python produced.

    A label in a table, an error a route raised, a progress line a job
    stored: the template prints them with a bare `{{ x }}` and cannot call
    `tr` on what it does not know is a sentence.  So the template engine
    asks this about every value it is about to write, and one that is a
    catalog key, exactly, is written in the chosen language (`web.app`
    installs it as the engine's `finalize`).  Only a plain `str`: markup is
    already a finished page, and a number is not a sentence.  A text with
    values in it (an f-string) is not a key and has to go through `tr`.
    """
    if type(value) is str and CURRENT.get() != DEFAULT:
        return load(CURRENT.get()).get(value) or value
    return value
