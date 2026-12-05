"""Every command, its arguments, and its help.

One `argparse` tree.  Each subparser sets `func` to the command it names, so
`main` dispatches without knowing what the commands are.  The core's commands
are here; each module adds its own through a `register(sub)` its descriptor
names (`Module.cli`), so a module whose directory is absent has no commands.
"""

from __future__ import annotations

import argparse
import textwrap

from ..eli_client import TEXT_TYPE_LABELS
from ..provenance import STAGES

from .. import modules
from . import english
from .commands.database import cmd_kopia, cmd_migrate, cmd_pamiec, cmd_pliki, cmd_przenies
from .commands.modules import register as register_modules
from .commands.imports import cmd_import
from .commands.inspect import cmd_list, cmd_search, cmd_search_api, cmd_show
from .commands.maintenance import cmd_reparse, cmd_reprocess, cmd_verify, cmd_wizualna
from .commands.regression import cmd_regresja
from .commands.serve import cmd_export, cmd_serve


#: The module whose descriptor added each command, by the command's name
#: (`Module.cli`); filled by `build_parser`.  The core's own commands are not in it.
COMMAND_OWNER: dict[str, str] = {}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="polish_law_toolkit",
        description="Import Polish legal acts from the Sejm ELI API into PostgreSQL and browse them.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent(__doc__ or "") + "\n" + english.epilog(),
    )
    parser.add_argument("--data-dir", help="Where to keep the database and the download cache")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser(
        "migrate",
        help="Doprowadź schemat bazy do rewizji, której oczekuje ten kod (alembic upgrade head)",
    )
    p.set_defaults(func=cmd_migrate)

    register_modules(sub)

    p = sub.add_parser(
        "kopia",
        help="Kopia bazy (pg_dump) do data/kopie, albo przywrócenie z kopii",
    )
    p.add_argument("--przywroc", metavar="PLIK",
                   help="Skasuj bazę i odtwórz ją z tego pliku (pg_restore)")
    p.add_argument("--zachowaj", type=int, default=5, metavar="N",
                   help="Ile ostatnich kopii zostawić (domyślnie 5)")
    p.add_argument("--jobs", type=int, default=2,
                   help="Równoległość pg_restore; każdy to osobny proces z pamięcią (domyślnie 2)")
    p.set_defaults(func=cmd_kopia)

    p = sub.add_parser(
        "pamiec",
        help="Pamięć, od której padał serwer: wolny commit, PostgreSQL, sesje, wpisy awarii",
    )
    p.add_argument("--sprawdz", action="store_true",
                   help="Jeden pomiar; kod wyjścia 1, gdy za mało na ciężki krok")
    p.add_argument("--raz", action="store_true", help="Jeden pomiar i koniec")
    p.add_argument("--co", type=float, default=2.0, metavar="S", help="Odstęp pomiarów w sekundach")
    p.add_argument("--csv", metavar="PLIK", help="Dopisuj pomiary do tego pliku")
    p.add_argument("--log", metavar="KATALOG", help="Katalog logów serwera PostgreSQL")
    p.set_defaults(func=cmd_pamiec)

    p = sub.add_parser(
        "pliki",
        help="Gdzie leżą pobrane pliki (dysk albo PostgreSQL): status i przenoszenie",
    )
    files_commands = p.add_subparsers(dest="pliki_command", required=True)
    files_commands.add_parser("status", help="Ile plików i megabajtów trzyma każde miejsce").set_defaults(func=cmd_pliki)
    q = files_commands.add_parser("przenies", help="Przenieś istniejące pliki z jednego miejsca do drugiego")
    q.add_argument("--do-postgresa", action="store_true", help="Z dysku do tabeli stored_files")
    q.add_argument("--na-dysk", action="store_true", help="Z tabeli stored_files do data/cache")
    q.add_argument("--usun-zrodlo", action="store_true",
                   help="Po przeniesieniu usuń plik z miejsca, z którego go wzięto")
    q.set_defaults(func=cmd_pliki)

    p = sub.add_parser(
        "przenies",
        help="Jednorazowo przenieś bazę SQLite (wersja 20) do PostgreSQL i zweryfikuj",
    )
    p.add_argument("plik", help="Plik acts.sqlite3 (otwierany tylko do odczytu)")
    p.add_argument("--wznow", action="store_true",
                   help="Dokończ przerwane przenoszenie od pierwszej nieskończonej tabeli")
    p.add_argument("--bez-weryfikacji", action="store_true",
                   help="Pomiń porównanie skrótów (tylko do prób)")
    p.set_defaults(func=cmd_przenies)

    p = sub.add_parser(
        "import",
        help="Import an act and everything the API says belongs to it",
    )
    p.add_argument("act", nargs="+", help='e.g. "Dz.U. 1992 nr 21 poz. 86" or DU/1992/86')
    p.add_argument(
        "--text-type",
        choices=sorted(TEXT_TYPE_LABELS),
        help="Force a rendition (default: best available PDF, preferring the consolidated text)",
    )
    p.add_argument("--max-pages", type=int, help="Only read the first N pages (for smoke tests)")
    p.add_argument("-v", "--verbose", action="store_true", help="Report each pipeline stage")
    p.add_argument("--refresh", action="store_true",
                   help="Re-download even where a cached copy is already on disk")
    p.add_argument("--tylko-tekst", action="store_true",
                   help="Only the one rendition, without the further stages the "
                        "modules add (the old default)")
    p.add_argument("--bez-ocr", action="store_true",
                   help="Nie czytaj po imporcie stron czekających na OCR "
                        "(dokończysz je: polish_law_toolkit wizualna AKT --zalegle)")
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("find", help="Search the ELI API for acts to import")
    p.add_argument("--title", help="Fragment of the title")
    p.add_argument("--publisher", default="DU", help="DU or MP")
    p.add_argument("--year", type=int)
    p.add_argument("--type", help='e.g. "Ustawa"')
    p.add_argument("--keyword")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_search_api)

    p = sub.add_parser("list", help="List imported acts")
    p.add_argument("query", nargs="?", help="Filter by title or address")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("search", help="Full-text search across imported provisions")
    p.add_argument("query")
    p.add_argument("--act", help="Restrict to one act")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("show", help="Print an act, or one branch of it")
    p.add_argument("act")
    p.add_argument("--unit", help='Unit path, e.g. "art_15/ust_1"')
    p.add_argument("--max-depth", type=int, help="Only print units down to this depth")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("verify", help="Re-check imported acts against their PDFs")
    p.add_argument("act", nargs="*", help="Acts to check; all imported acts when omitted")
    p.add_argument("--refresh", action="store_true",
                   help="Re-download each PDF first, to catch one the Kancelaria republished")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser(
        "wizualna",
        help="BETA: obejrzyj strony PDF-ów i zapisz, czego tekst nie tłumaczy",
        description=(
            "Rysuje strony zapisanych PDF-ów z pamięci podręcznej, szuka tuszu, "
            "którego nie tłumaczy żaden wczytany wiersz, i - gdy jest Tesseract - "
            "słów oraz liczb z obrazu, których nie ma w tekście.  Wynik jest "
            "miękki: pokazuje go /kontrola, nie zmienia żadnej oceny."),
    )
    p.add_argument("act", nargs="+", help='e.g. "Dz.U. 1992 nr 21 poz. 86"')
    p.add_argument("--strony", help="Tylko te strony: 3, 2-5 albo 2-5,9 (domyślnie wszystkie)")
    p.add_argument("--zalegle", action="store_true",
                   help="Tylko strony, które import zostawił do odczytu OCR")
    p.set_defaults(func=cmd_wizualna)

    p = sub.add_parser(
        "reparse",
        help="Re-read every stored text's PDF with today's parser, from the disk cache",
    )
    p.add_argument("act", nargs="+", help='e.g. "Dz.U. 1992 nr 21 poz. 86"')
    p.add_argument("--refresh", action="store_true",
                   help="Re-download each PDF first, instead of trusting the disk cache")
    p.set_defaults(func=cmd_reparse)

    p = sub.add_parser(
        "reprocess",
        help="Redo the stages an older version of a script produced, per act",
        description=(
            "Every stage records which version of the script produced it "
            "(polish_law_toolkit.provenance).  This redoes the ones that are not today's - "
            "or all of them, if you ask.  Nothing is downloaded unless --refresh."),
    )
    p.add_argument("act", nargs="*", help='e.g. "Dz.U. 1992 nr 21 poz. 86"')
    p.add_argument("--stage", action="append", dest="stage", choices=list(STAGES),
                   help="Redo only this stage; repeatable.  Default: every stage "
                        "except those that can cost a person's verdicts")
    p.add_argument("--only-stale", action="store_true",
                   help="Skip a stage whose artefacts already carry today's version "
                        "(no version recorded at all counts as needing a re-run)")
    p.add_argument("--dry-run", action="store_true",
                   help="Print what would be redone, per act per stage, and change nothing")
    p.add_argument("--refresh", action="store_true",
                   help="Re-download each PDF first, instead of trusting the disk cache")
    p.add_argument("--yes", action="store_true",
                   help="Required for a stage that can cost a person's verdicts: "
                        "it says what it would replace before it runs")
    p.add_argument("--wszystkie", action="store_true",
                   help="Every imported act, rather than the ones named")
    p.set_defaults(func=cmd_reprocess)

    p = sub.add_parser(
        "regresja",
        help="Migawka parsera nad data/cache, albo różnica między dwiema migawkami",
        description=(
            "Bez SQLite: czyta PDF-y wprost z data/cache i pisze migawkę do "
            "data/regresja/ETYKIETA.json. --zapisz bez podanych aktów bierze "
            "jeden U i jeden O/I na akt (smoke); --pelny bierze cały korpus."),
    )
    p.add_argument("act", nargs="*",
                   help='e.g. "Dz.U. 1992 nr 21 poz. 86" or DU/1992/86 (z --zapisz); '
                        "ograniczenie do tych aktów")
    p.add_argument("--zapisz", metavar="ETYKIETA", help="Zapisz migawkę pod tą etykietą")
    p.add_argument("--porownaj", nargs=2, metavar=("STARA", "NOWA"),
                   help="Porównaj dwie zapisane migawki")
    p.add_argument("--pelny", action="store_true",
                   help="Z --zapisz: cały korpus zamiast jednego U i jednego O/I na akt")
    p.set_defaults(func=cmd_regresja)

    p = sub.add_parser("serve", help="Start the web browser interface")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser(
        "export",
        help="Export the act's text + kontrola as static HTML for offline review",
    )
    p.add_argument("act", help='e.g. "Dz.U. 2004 nr 54 poz. 535" or "DU/2004/535"')
    p.add_argument("--out", help="Output directory (default: ./export/<publisher>-<year>-<position>)")
    p.add_argument("--zip", action="store_true", help="Also zip the output directory")
    p.add_argument("--na", help="Export the version in force on this date (default: the current text)")
    p.add_argument(
        "--wydanie",
        help=("Export a rendition no date reaches: 'ujednolicony' for the act's "
              "own current text, or a rendition code (U/T/O/I) for a printing "
              "that was read and passed over"),
    )
    p.set_defaults(func=cmd_export)

    # What the modules present add (`Module.cli`), each its own commands.  A module whose directory is absent has no commands here.
    # Which module each of those commands belongs to is kept, so that `main`
    # can turn a command of a module not active away with a sentence
    # instead of the first query to a table that is not there.
    COMMAND_OWNER.clear()
    for module, spec in modules.contributions("cli"):
        before = set(sub.choices)
        modules.load(spec)(sub)
        COMMAND_OWNER.update({name: module.name for name in set(sub.choices) - before
                              if name not in module.cli_without_gate})

    return parser
