"""The tekst ujednolicony's settings, as fields of `config.Settings`.

`config` composes `Settings` from the core's fields and each module's own
(`Module.settings`); this is the module's part.  Imports nothing from
`config` at import time, which reads it while still being imported itself.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class UnifiedSettings:
    #: How often the server re-checks every act's tekst ujednolicony at the
    #: source, in hours; `0` turns the schedule off (the CLI still works).
    #: Twice a day by default: the source gives no `ETag` or `Last-Modified`,
    #: so a change is only visible by fetching the PDF again.
    unified_check_hours: float = field(default_factory=lambda: float(
        os.environ.get("POLISH_LAW_TOOLKIT_SPRAWDZAJ_U_CO_GODZIN", "12") or 12))

    #: Whether a server that finds texts read by an older parser starts one re-reading of them,
    #: once per parser version (`jobs.reparse_once_on_start`).  A new `PARSER_VERSION` means the
    #: stored texts were read by a reader that no longer exists, and the interface otherwise
    #: waits for someone to press "odczytaj ponownie"; `0` leaves that to the person.
    unified_reparse_on_start: int = field(default_factory=lambda: int(
        os.environ.get("POLISH_LAW_TOOLKIT_ODCZYT_PONOWNY_PRZY_STARCIE", "1") or 0))

    @property
    def unified_archive_dir(self) -> Path:
        """Every distinct PDF of a tekst ujednolicony the source has served.

        Kept apart from `cache_dir`, which is overwritten on every re-fetch -
        the Kancelaria republishes under one file name - and so remembers
        nothing.  Under `root`, already ignored by git.
        """
        return self.root / "ujednolicone"
