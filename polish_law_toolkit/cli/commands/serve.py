"""Handing the act to something else: a browser, or a directory.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from ...config import settings_from_args
from ...ids import parse_act_id
from ..output import _print


def cmd_serve(args: argparse.Namespace) -> int:
    from ...web.app import run_server

    settings = settings_from_args(args.data_dir)
    run_server(settings, host=args.host, port=args.port)
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    from ...web.export import export_act, zip_export

    settings = settings_from_args(args.data_dir)
    act_id = parse_act_id(args.act)
    out_dir = Path(args.out) if args.out else Path("export") / f"{act_id.publisher}-{act_id.year}-{act_id.position}"
    out_dir = export_act(settings, args.act, out_dir, na=args.na,
                         wydanie=getattr(args, "wydanie", None))
    _print(f"Exported to {out_dir}")
    if args.zip:
        archive = zip_export(out_dir)
        _print(f"Zipped to {archive}")
    return 0
