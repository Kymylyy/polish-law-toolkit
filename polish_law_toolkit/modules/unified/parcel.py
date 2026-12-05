"""What a package of processed acts needs to know about the tekst-ujednolicony tables.

The register of publications names the PDF of each in the archive by an
absolute path of the machine it was made on; the package carries the path
relative to the archive and the receiver makes it absolute again under its own.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from polish_law_toolkit.parcel.spec import ParcelSpec, Scoped


def archived_files(db, settings, act) -> Iterable[Path]:
    """Every PDF the register holds for the act: not only the newest one, since
    the history of what the source served is what the module keeps."""
    for row in db.conn.execute(
            "SELECT archive_path FROM unified_publications WHERE act_id = %s "
            "AND archive_path IS NOT NULL ORDER BY ordinal", (act["id"],)):
        path = Path(row["archive_path"])
        if path.is_file():
            yield path


SPEC = ParcelSpec(
    name="unified",
    files_root=lambda settings: settings.unified_archive_dir,
    files=archived_files,
    path_columns={"unified_publications": "archive_path"},
    # Favorites are keyed by the act's address, not by a foreign key, so the
    # package finds them by the act they name.  A table with no `id` column is
    # written `ON CONFLICT DO NOTHING`: a favorite the receiver already has stays.
    scoped=(Scoped("unified_favorites",
                   "eli = (SELECT eli FROM acts WHERE id = %s)"),),
    # A saved view of the list is a filter, not a part of any act: a package
    # carries acts, so it neither carries views nor overwrites the receiver's.
    left_out=frozenset({"unified_views"}),
)
