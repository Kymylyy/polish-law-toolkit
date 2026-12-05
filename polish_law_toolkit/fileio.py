"""Writing a file so that a reader - or another writer - never sees half of it.

Several jobs run at once (`Settings.parallel_jobs`), each in a process of its
own, and they share the download cache: an act that changes others that changes ten of the
acts being imported is fetched by ten jobs within the same minute.  The pattern
every writer used was "write `name.part`, move it over `name`", which is right
for one writer and wrong for two: they wrote into the *same* `name.part`, so the
second one truncated what the first was still flushing and the first one's move
could take a file the second had half written - or find nothing there at all,
because the second had already moved it.

So the temporary name belongs to the writer (`unique_part`), and a move that
finds its temporary file gone - `jobs.aftermath` sweeps the `*.part` files of a
killed job, and may sweep one that is not litter - or is refused because a
reader has the target open (Windows will not replace an open file) is written
again rather than reported as a failed download.
"""

from __future__ import annotations

import os
import secrets
import shutil
import time
from pathlib import Path

#: How many times a move is tried before the error is the caller's.
_ATTEMPTS = 5


def unique_part(path: Path) -> Path:
    """A temporary name beside `path` that no other writer of `path` will pick.

    Still ending in `.part`, because that suffix is what the sweep after a
    killed job (`jobs.aftermath`) looks for.
    """
    return path.with_name(f"{path.name}.{os.getpid()}.{secrets.token_hex(4)}.part")


def _move_into_place(write_part, path: Path) -> None:
    last: OSError | None = None
    for attempt in range(_ATTEMPTS):
        part = unique_part(path)
        try:
            write_part(part)
            part.replace(path)
            return
        except (FileNotFoundError, PermissionError) as exc:
            last = exc
            part.unlink(missing_ok=True)
            time.sleep(0.05 * (attempt + 1))
    assert last is not None
    raise last


def write_atomically(path: Path, payload: bytes) -> None:
    """Put `payload` at `path` as a whole file or not at all."""
    path.parent.mkdir(parents=True, exist_ok=True)
    _move_into_place(lambda part: part.write_bytes(payload), path)


def copy_atomically(source: Path | str, path: Path) -> None:
    """Copy `source` to `path` as a whole file or not at all."""
    path.parent.mkdir(parents=True, exist_ok=True)
    _move_into_place(lambda part: shutil.copyfile(source, part), path)
