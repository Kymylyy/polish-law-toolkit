"""The command line.

`main` parses, dispatches on `args.func`, and turns Ctrl-C into an exit code
rather than a traceback.  Everything else is in the modules beside it:
`parser` builds the argument tree, `commands/` holds what each one does, and
`output` prints the answers.
"""

from __future__ import annotations

import sys

from .output import _print
from .parser import COMMAND_OWNER, build_parser


def _use_utf8_console() -> None:
    """Stop Windows' legacy console codepage (cp1250 etc.) from crashing prints.

    Polish text is full of characters that codepage cannot encode, and so is a
    report detail once it names a difference with "→" in it. `reconfigure` is a
    no-op on a stream that is already UTF-8, and is skipped rather than raised
    on a stream that does not support it at all - a test's captured stdout,
    say - so this is safe to call unconditionally.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _use_utf8_console()
    import sys as _sys

    from .english import translate

    args = build_parser().parse_args(translate(_sys.argv[1:] if argv is None else argv))
    _follow_module_states()
    refusal = _module_refusal(getattr(args, "command", None))
    if refusal:
        _print(refusal)
        return 1
    try:
        return args.func(args)
    except KeyboardInterrupt:  # pragma: no cover
        _print("\nInterrupted.")
        return 130


def _module_refusal(command: str | None) -> str | None:
    """Why a command of a module cannot run now, or `None`.

    The pages of a module answer "not active" at a gate (`web/gate.py`); a
    command of the same module went straight to its tables and ended in a
    traceback about a relation that does not exist.  Where the database cannot
    say which modules are on, every module present is in play and the command
    is left to say what is wrong itself.
    """
    from .. import modules

    owner = COMMAND_OWNER.get(command or "")
    if owner is None or modules.is_active(owner):
        return None
    module = modules.get(owner)
    label = module.label if module is not None else owner
    return (f"Moduł „{label}” nie jest teraz czynny w tej instalacji: nie jest "
            f"zainstalowany, jest wyłączony albo jego schemat czeka na "
            f"aktualizację. Stan: python -m polish_law_toolkit moduly lista; "
            f"zainstalować: python -m polish_law_toolkit moduly zainstaluj {owner}.")


def _follow_module_states() -> None:
    """Let a command see only the modules switched on, as the server does.

    Lazy: nothing is asked of the database until a command reaches something
    a module contributes, and a database that cannot answer - `migrate` on an
    empty one, no address at all - leaves every module present in play.
    """
    from ..config import Settings
    from ..modules.state import install_source

    try:
        url = Settings().database_url
    except Exception:                    # noqa: BLE001 - the command will say what is wrong
        return
    if url:
        install_source(url)
