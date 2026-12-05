"""Work that takes minutes, done on a thread while the page stays answerable.

Importing an act is one PDF per version and several hundred versions for a long
act; work a module sends to a service of its own is a queue at somebody else's machine.
Neither can happen inside a request, so both happen here, and the interface
watches a row in `import_runs` rather than a spinner.

This lived in `web/`, which is where it was first needed, and there is not one
mention of FastAPI in it - `cli.py` starts the same work without a server in
sight.  It sits beside the domain now instead of inside the interface.

  runner  claiming a run, doing it on a thread, and finishing it whatever
          happens - a run left at 'running' is a lie the interface repeats
  acts    one job per thing an act can be missing
  worker  one job, in a process of its own, so that it can be killed
  aftermath  what a killed job leaves behind, and what to do about it
  
  a module's own jobs - submitting a run to a service of its own, and
          stopping one under way - are reached through `__getattr__` below
          (`Module.job_api`)
"""

from __future__ import annotations

from .acts import (start_correction_job, start_export_job, start_full_import_job,
                   start_reload_all_job, start_reprocess_all_job, start_reprocess_job,
                   start_reprocess_text_job, start_visual_job,
                   RELOAD_LIBRARY, WHOLE_LIBRARY)
#: `_run` is re-exported on purpose: it is the name the suite drives a
#: job body by, and it has no other caller outside this package.
from .acts.visual import visual_follow_up
from .runner import (UNIFIED_TEXT_TYPE, _run,  # noqa: F401
                     import_lock, kill, stop_job, target_of)

__all__ = [
    "UNIFIED_TEXT_TYPE", "import_lock", "kill", "stop_job",
    "start_correction_job", "start_export_job", "start_full_import_job",
    "start_reload_all_job",
    "start_reprocess_all_job", "start_reprocess_job",
    "start_reprocess_text_job", "start_visual_job",
    "target_of", "visual_follow_up",
    "RELOAD_LIBRARY", "WHOLE_LIBRARY",
]


def __getattr__(name: str):
    """A module's job, offered under this package's name.

    The routes and the suite start every job as `jobs.start_..._job`, and a
    test substitutes one by setting that attribute.  The core's jobs are
    imported above; a module's are found in the files its descriptor lists
    (`Module.job_api`) the first time somebody asks - so `jobs.start_history_job` keeps working while its module is installed, and is simply not there
    when it is not, which is what a route of a module that is absent never
    asks for anyway.
    """
    from .. import modules

    for _module, spec in modules.contributions("job_api"):
        found = modules.load(spec)
        if hasattr(found, name):
            value = getattr(found, name)
            globals()[name] = value
            return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
