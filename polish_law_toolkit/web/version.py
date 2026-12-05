"""Which build of the program a page header names.

The answer is the `main` commit written into the source (`build_commit.COMMIT`), not
something looked up from git while the server runs: the program is deployed to
environments whose checkouts, if there is one at all, carry other commits, and the
header must say the same thing wherever this code runs.  See `build_commit` for how
the constant is kept current.
"""

from __future__ import annotations

from .. import __version__
from ..build_commit import COMMIT


def server_version() -> dict[str, str]:
    """`label` for the header and `title` for the tooltip."""
    return {"label": COMMIT, "commit": COMMIT,
            "title": f"Commit main, z którego pochodzi ten kod: {COMMIT} (wersja {__version__})."}
