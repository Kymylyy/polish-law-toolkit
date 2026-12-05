"""`dane`: the static files for a model or a static site, and the server that reads them.

What the files are: `statyczne.py`.  The site: `podglad.py`.  The server: `mcp_server.py`.
`budowa` reads the database and writes files; `podglad` and `mcp` need no database at all,
which is the point: they run on a clone of the data, on a CI runner or on a model user's machine.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from polish_law_toolkit.cli.output import _print
from polish_law_toolkit.config import settings_from_args
from polish_law_toolkit.db import Database
from polish_law_toolkit.ids import parse_act_id
from polish_law_toolkit.modules.eksport import mcp_server, podglad, statyczne


def _read_list(path: str) -> list[str]:
    """Acts named in a file, one to a line; `#` starts a comment."""
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    return [line.split("#", 1)[0].strip() for line in lines if line.split("#", 1)[0].strip()]


def cmd_budowa(args: argparse.Namespace) -> int:
    settings = settings_from_args(args.data_dir)
    out_dir = Path(args.do)
    refs = list(args.act) + (_read_list(args.lista) if args.lista else [])
    with Database(settings.database_url) as db:
        if refs:
            wanted = {(a.publisher, a.year, a.position) for a in map(parse_act_id, refs)}
            rows = [r for r in db.list_unified_texts()
                    if r["text_id"] and (r["publisher"], r["year"], r["position"]) in wanted]
            missing = wanted - {(r["publisher"], r["year"], r["position"]) for r in rows}
            for publisher, year, position in sorted(missing):
                _print(f"   brak tekstu ujednoliconego: {publisher}/{year}/{position}")
        else:
            rows = [r for r in db.list_unified_texts(favorites_only=args.ulubione) if r["text_id"]]
        if not rows:
            _print("Nie ma aktu z tekstem ujednoliconym do zapisania.")
            return 1
        result = statyczne.build(db, rows, out_dir, versions=not args.bez_wersji, base_url=args.adres_bazowy,
                                 progress=lambda i, n, name: _print(f"{i} z {n}: {name}"))
    if args.podglad and result["akty"]:
        _print(f"strony HTML: {podglad.build(out_dir)}")
    _print(f"gotowe: {len(result['akty'])} aktów w {out_dir}")
    for line in result["nieudane"]:
        _print(f"   nieudane: {line}")
    return 1 if result["nieudane"] and not result["akty"] else 0


def cmd_podglad(args: argparse.Namespace) -> int:
    if not (Path(args.katalog) / "indeks" / "akty.json").is_file():
        _print(f"!! {args.katalog} nie wygląda na wynik `dane budowa` (brak indeks/akty.json)")
        return 1
    _print(f"strony HTML: {podglad.build(Path(args.katalog))}")
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    return mcp_server.serve(args.zrodlo)


def register(sub) -> None:
    """Add this module's commands to the CLI (`Module.cli`)."""
    p = sub.add_parser(
        "dane", help="Dane statyczne dla modeli AI i strony statycznej (GitHub Pages)",
        description=("Pliki do czytania bez serwera: indeks, llms.txt, Markdown i JSON na akt, wersje i różnice; "
                     "strona HTML nad nimi; serwer MCP czytający te pliki."))
    k = p.add_subparsers(dest="dane_command", required=True)
    q = k.add_parser("budowa", help="Zapisz akty z bazy jako pliki statyczne")
    q.add_argument("act", nargs="*", help="Akty; wszystkie z tekstem ujednoliconym, gdy brak")
    q.add_argument("--lista", metavar="PLIK", help="Plik z aktami, jeden w linii (# zaczyna komentarz)")
    q.add_argument("--ulubione", action="store_true", help="Tylko ulubione (gdy nie podano aktów)")
    q.add_argument("--do", metavar="KATALOG", default="dane-statyczne", help="Katalog docelowy")
    q.add_argument("--bez-wersji", action="store_true", help="Tylko tekst aktualny, bez wersji i różnic")
    q.add_argument("--podglad", action="store_true", help="Dopisz też strony HTML")
    q.add_argument("--adres-bazowy", default="", metavar="URL",
                   help="Adres, pod którym katalog będzie stał (linki w llms.txt są wtedy bezwzględne)")
    q.set_defaults(func=cmd_budowa)
    q = k.add_parser("podglad", help="Dopisz strony HTML do katalogu z `dane budowa` (bez bazy)")
    q.add_argument("katalog")
    q.set_defaults(func=cmd_podglad)
    q = k.add_parser("mcp", help="Serwer MCP (stdio) czytający dane statyczne z katalogu lub adresu URL")
    q.add_argument("--zrodlo", required=True, metavar="KATALOG|URL")
    q.set_defaults(func=cmd_mcp)
