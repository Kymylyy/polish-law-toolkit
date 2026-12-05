"""Looking at what is held, and at what the API offers.
"""

from __future__ import annotations

import argparse
import json

from ...config import settings_from_args
from ...db import Database
from ...db.read import SNIPPET_CLOSE, SNIPPET_OPEN
from ...eli_client import EliClient
from ...ids import ActIdError, parse_act_id
from ..output import _print, _print_tree, _wrap


def cmd_search_api(args: argparse.Namespace) -> int:
    """Search the ELI API itself, to find the act one wants to import."""
    settings = settings_from_args(args.data_dir)
    client = EliClient(settings)
    payload = client.search(
        title=args.title, publisher=args.publisher, year=args.year,
        type=args.type, keyword=args.keyword, limit=args.limit,
    )
    items = payload.get("items") or []
    _print(f"{payload.get('count', len(items))} result(s), showing {len(items)}:\n")
    for item in items:
        types = ", ".join(sorted({t.get("type", "") for t in item.get("texts") or []}))
        _print(f"  {item.get('ELI'):<18} {item.get('displayAddress')}")
        _print(_wrap(item.get("title", ""), "      "))
        _print(f"      status: {item.get('status')}   renditions: {types}\n")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    settings = settings_from_args(args.data_dir)
    with Database(settings.database_url) as db:
        rows = db.list_acts(args.query)
        if not rows:
            _print("No acts imported yet. Try: python -m polish_law_toolkit import \"Dz.U. 1992 nr 21 poz. 86\"")
            return 0
        for row in rows:
            _print(f"  {row['eli']:<16} {row['display_address']:<26} {row['unit_count']:>6} units  "
                   f"[{row['primary_label'] or '-'}]")
            _print(_wrap(row["title"], "      "))
        _print("\n" + json.dumps(db.stats()))
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    settings = settings_from_args(args.data_dir)
    with Database(settings.database_url) as db:
        act_id = None
        if args.act:
            try:
                act = db.get_act(parse_act_id(args.act).eli)
            except ActIdError as exc:
                _print(str(exc))
                return 1
            if act is None:
                _print(f"Act {args.act} is not in the database.")
                return 1
            act_id = act["id"]
        rows = db.search(args.query, act_id=act_id, limit=args.limit)
        if not rows:
            _print("No matches.")
            return 0
        for row in rows:
            _print(f"  {row['display_address']} — {row['citation']}  (p. {row['page_from']})")
            snippet = (row["snippet"] or "").replace(SNIPPET_OPEN, "«").replace(SNIPPET_CLOSE, "»")
            _print(_wrap(snippet, "      "))
            _print("")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    settings = settings_from_args(args.data_dir)
    with Database(settings.database_url) as db:
        try:
            eli = parse_act_id(args.act).eli
        except ActIdError as exc:
            _print(str(exc))
            return 1
        act = db.get_act(eli)
        if act is None:
            _print(f"Act {eli} is not in the database. Import it first.")
            return 1
        text = db.primary_text(act["id"])
        if text is None:
            _print(f"Act {eli} has no stored text yet.")
            return 1
        _print(f"{act['display_address']} — {act['title']}")
        _print(f"status: {act['status']}   source: {text['text_type_label']}   "
               f"pages: {text['page_count']}")
        if text["basis_note"]:
            _print(_wrap(text["basis_note"], ""))
        _print("")

        if args.unit:
            unit = db.get_unit_by_path(text["id"], args.unit)
            if unit is None:
                _print(f"No unit with path {args.unit!r}.")
                return 1
            rows = db.get_subtree(unit["id"])
        else:
            rows = db.get_units(text["id"])
            if args.max_depth is not None:
                rows = [r for r in rows if r["depth"] <= args.max_depth]

        _print_tree(rows)
    return 0
