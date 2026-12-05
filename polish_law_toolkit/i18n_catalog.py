"""Which texts of a part still wait for a translation (`i18n`), and how to add them.

The sources are the truth: a text is wanted when a template or a function calls
`tr("...")` on it, or when a module declares it as a label of what it adds
(`label=`, `title=`, ... in its `module.py`, which the interface passes
through `tr` when it draws them).  A catalog entry nobody asks for any more is
stale, and the suite says so (`tests/test_i18n.py`) - otherwise the catalogs
would only ever grow.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

from . import i18n

HERE = Path(__file__).parent
# `tr("...")`, `tr('...')`, `|tr_` is dynamic and not found here; the strings
# of the label fields are found by `DECLARED`.
_TR = re.compile(r"""\btr\(\s*("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')""")
# `plural(n, "wersja", "wersje", "wersji")`: the three Polish forms, which the
# catalog keys as "wersja|wersje|wersji" and answers "version|versions".
_L = r"""(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')"""
_PLURAL = re.compile(r"\bplural\((?:[^;]{0,200}?),\s*(" + _L + r")\s*,\s*(" + _L + r")\s*,\s*(" + _L + r")\s*\)", re.S)
_DECLARED = re.compile(r"""\b(?:label|title|description|blurb|tag|hint)\s*=\s*("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')""")


def _literal(source: str) -> str | None:
    try:
        value = ast.literal_eval(source)
    except (ValueError, SyntaxError):
        return None
    return value if isinstance(value, str) and value.strip() else None


_POLISH = re.compile(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]")
#: Where a part's Python keeps texts the reader sees (the rest of the code has
#: Polish words in it too - patterns the parser matches, SQL, log lines - and
#: none of those is the interface's).  `web/` everywhere, and the modules'
#: job and stage texts, which are stored and shown later.
_UI_PY = ("web", "cards.py", "module.py", "jobs.py", "stages.py", "inventory.py", "navigation.py")


def _python_texts(path: Path) -> list[str]:
    """The string literals of a source file that have Polish letters in them, but not its docstrings."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = set()
    for node in ast.walk(tree):
        if (isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                and node.body and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)):
            docstrings.add(id(node.body[0].value))
    return [node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
            and id(node) not in docstrings and len(node.value) > 6 and _POLISH.search(node.value)
            # a pattern the code matches with, not a sentence it shows
            and "\\b" not in node.value and "(?:" not in node.value]


def _is_ui_python(part: str, path: Path, root: Path) -> bool:
    relative = path.relative_to(root).parts
    if part == "rdzen":
        return relative[0] in ("web", "navigation.py", "komunikaty.py")
    return relative[0] in _UI_PY or path.name in _UI_PY


def parts() -> dict[str, Path]:
    """The core and each module present, by the name a catalog is kept under."""
    from . import modules

    found = {"rdzen": HERE}
    found.update({name: HERE / "modules" / name for name in modules.names()})
    return found


def catalog_path(part: str, lang: str) -> Path:
    base = HERE / "web" if part == "rdzen" else HERE / "modules" / part
    return base / "locale" / f"{lang}.json"


def wanted(part: str) -> list[str]:
    """Every text of `part`'s sources that goes through `tr`, in order of appearance."""
    root = parts()[part]
    skip = [HERE / "modules"] if part == "rdzen" else []
    seen: dict[str, None] = {}
    for path in sorted(root.rglob("*")):
        if (path.suffix not in (".html", ".py", ".js") or "tests" in path.parts
                or path.name in ("i18n.py", "i18n_catalog.py", "words.py")):
            continue
        if any(s in path.parents for s in skip):
            continue
        text = path.read_text(encoding="utf-8")
        for match in _TR.finditer(text):
            if (value := _literal(match.group(1))):
                seen[value] = None
        for match in _PLURAL.finditer(text):
            forms = [_literal(g) for g in match.groups()]
            if all(f is not None or f == "" for f in forms) and all(forms):
                seen["|".join(forms)] = None
        if path.suffix == ".py" and _is_ui_python(part, path, root):
            for value in _python_texts(path):
                seen[value] = None
        if path.name == "module.py" or path.name == "navigation.py":
            for match in _DECLARED.finditer(text):
                if (value := _literal(match.group(1))):
                    seen[value] = None
    return list(seen)


def stored(part: str, lang: str) -> dict[str, str]:
    path = catalog_path(part, lang)
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def missing(part: str, lang: str) -> list[str]:
    have = stored(part, lang)
    return [text for text in wanted(part) if not have.get(text)]


def stale(part: str, lang: str) -> list[str]:
    asked = set(wanted(part))
    return [text for text in stored(part, lang) if text not in asked]


def merge(part: str, lang: str, translations: dict[str, str]) -> int:
    """Add translations to the part's catalog, keeping its order: the texts' own."""
    have = stored(part, lang)
    have.update({k: v for k, v in translations.items() if v})
    order = {text: i for i, text in enumerate(wanted(part))}
    ordered = dict(sorted(have.items(), key=lambda kv: order.get(kv[0], len(order))))
    path = catalog_path(part, lang)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(ordered, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return len(translations)
