"""English names for the commands whose names are Polish.

The commands were named in Polish, like the interface they came from, and a person who
does not read Polish cannot guess `kopia` or `ujednolicone sprawdz`.  Renaming them would
break every script and every document that has them; adding a second parser for each
would double the help.  So the English words are translated into the Polish ones before
the arguments reach the parser (`translate`, called by `main`): `backup` is `kopia`,
`consolidated check` is `ujednolicone sprawdz`, and both keep working.  Only the words of
the command itself are translated, left to right as long as they name a command; the
first word that does not (an option, an act, a file) ends it and the rest is passed on
untouched, so an act called `status` is never turned into something else.

A module adds its commands in its own file, and a module that is not installed has no
commands, so this table names only what the core and the public modules offer; a word
of it that names nothing in a given installation is simply never reached.
"""

from __future__ import annotations

from typing import Iterable

# polish word -> (english word, what may follow it)
_Tree = dict

_MODULES = {"lista": "list", "zainstaluj": "install", "aktualizuj": "update",
            "wlacz": "enable", "wylacz": "disable", "usun-dane": "remove-data"}

TREE: dict = {
    "moduly": ("modules", {k: (v, {}) for k, v in _MODULES.items()}),
    "publikacja": ("publish", {}),
    "kopia": ("backup", {}),
    "pamiec": ("memory", {}),
    "pliki": ("files", {"status": ("status", {}), "przenies": ("transfer", {})}),
    "przenies": ("transfer-sqlite", {}),
    "ujednolicone": ("consolidated", {
        "sprawdz": ("check", {}), "odczytaj": ("read", {}), "stan": ("status", {}),
        "historia": ("history", {}), "szukaj": ("search", {}),
        "ulubione": ("favorites", {"dodaj": ("add", {}), "usun": ("remove", {}),
                                   "lista": ("list", {})}),
    }),
    "eksport": ("ai-export", {"ai": ("write", {}), "zamow": ("order", {}),
                              "stan": ("status", {})}),
    "dane": ("data", {"budowa": ("build", {}), "podglad": ("preview", {}), "mcp": ("mcp", {})}),
    "pobieranie": ("download", {
        "status": ("status", {}), "start": ("start", {}), "pauza": ("pause", {}),
        "wznow": ("resume", {}), "wykaz": ("index", {}),
        "ulubione-start": ("favorites-start", {})}),
}


def translate(argv: Iterable[str]) -> list[str]:
    """`argv` with the English command words turned into the Polish ones."""
    words = list(argv)
    out: list[str] = []
    node: dict | None = TREE
    for i, word in enumerate(words):
        if node is None or word.startswith("-"):
            out.extend(words[i:])
            return out
        for polish, (english, below) in node.items():
            if word == english or word == polish:
                out.append(polish)
                node = below or None
                break
        else:
            out.extend(words[i:])
            return out
    return out


def epilog() -> str:
    """The table, for the end of `--help`."""
    lines = ["English names for the commands with Polish names (both work):"]
    for polish, (english, below) in TREE.items():
        lines.append(f"  {english:<14} = {polish}")
        for sub_polish, (sub_english, _) in below.items():
            if sub_english != sub_polish:
                lines.append(f"      {english} {sub_english:<18} = {polish} {sub_polish}")
    return "\n".join(lines)
