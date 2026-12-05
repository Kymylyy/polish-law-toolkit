"""Fetching and building an act, one job per thing that can be missing.

The import screen is a list of gaps with a button each, and these are what the
buttons start.


**Which of these are the core's.**  `whole`, `documents` (the re-reading of a
stored edition with a person's corrections), `reprocess` and `visual` hold
the core's jobs.  The jobs of the other modules are reached through
their descriptors (`Module.jobs`), not from here; the tekst ujednolicony's own
fetch is its module's.

**Why this is four files.**  Twelve job starters in 775 lines, and - unusually
- not one of them calls another.  Nothing here constrained the split, so it
went by what each job is *for*, which is also how the import screen groups the
buttons that start them:

* :mod:`~polish_law_toolkit.jobs.acts.whole` - the two that drive every other stage, and
  the one that fetches nothing and only reconciles;
* :mod:`~polish_law_toolkit.jobs.acts.documents` - one PDF, fetched and imported as a
  version.  Re-reading a stored edition with a person's corrections on it is
  the same import down to the source, so it lives here too;
* the modules' own jobs, which live in their directories.

Because a job's dependencies are now module globals of a submodule rather than
of one flat module, a test that substitutes one has to name that submodule -
`acts.whole.import_everything`, not `acts.import_everything`.  That is the one
thing this split does not keep invisible, and `tests/test_jobs.py` says so.
"""

from __future__ import annotations

from .documents import start_correction_job
from .export import start_export_job
from .reprocess import (WHOLE_LIBRARY, start_reprocess_all_job,
                        start_reprocess_job, start_reprocess_text_job)
from .visual import start_visual_job
from .whole import RELOAD_LIBRARY, start_full_import_job, start_reload_all_job

__all__ = [
    "start_correction_job", "start_export_job", "start_full_import_job", "start_reload_all_job",
    "start_visual_job", "start_reprocess_all_job", "start_reprocess_job",
    "start_reprocess_text_job", "RELOAD_LIBRARY", "WHOLE_LIBRARY",
]
