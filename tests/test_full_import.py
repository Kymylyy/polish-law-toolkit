"""Importing an act whole: the order of the stages, and surviving one failing.

Two properties, and the second is the reason this is one function rather than
six buttons.

**The readable text comes first.**  The current text is one PDF and about a
minute; the announcements are one PDF each and the amending acts are one PDF
each, which for a large act is hours.  Ordered the other way round, the act is
unusable until the longest stage finishes.

**A stage that fails does not end the import.**  An act whose tekst pierwotny
cannot be read is still worth having thirteen consolidated texts of.  The
arrangement this replaces was all-or-nothing and reported a failure, which is
how an act ended up with nothing on file and a reader ended up believing the
API had refused.
"""

from __future__ import annotations

import pytest

from polish_law_toolkit.db import Database
from polish_law_toolkit.full_import import import_everything, stage_names
from helpers.acts import store


# ------------------------------------------- the real graph, a recording client
#
# The stubs above swallow `**kw`, so they can say what `import_everything`
# passed but not whether it reached a download.  These run the real stages and
# the real `graph.import_act` over the fixture PDF, and record what each
# `EliClient.download` was actually asked.


def _recording_client(settings, metadata):
    from test_pipeline import AnnouncingClient

    class Recording(AnnouncingClient):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self.downloads: list[tuple[str, bool]] = []

        def download(self, act, rendition, *, refresh=False):
            self.downloads.append((rendition.url.split("/acts/")[1], refresh))
            return super().download(act, rendition, refresh=refresh)

    return Recording(settings, metadata=metadata)


@pytest.mark.unified
def test_the_current_text_is_demanded_even_where_another_rendition_would_do(tmp_path):
    """An act publishing no `U` fails stage 1 by name.  Asking for the best
    available instead would store its journal printing as the text in force."""
    from polish_law_toolkit.config import Settings
    from test_pipeline import CIT_META

    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    only_o = dict(CIT_META, texts=[{"fileName": "D19920086.pdf", "type": "O"}])
    client = _recording_client(settings, only_o)
    with Database(settings.database_url) as database:
        result = import_everything("DU/1992/86", client, database,
                                   stages=("ujednolicony",))

    [stage] = result.stages
    assert stage.status == "error"
    assert stage.note.startswith("select_rendition:")
    assert "'U' not available" in stage.note
    assert client.downloads == []


@pytest.mark.unified
def test_an_act_the_source_publishes_no_unified_text_for_is_not_counted_a_failed_import(tmp_path):
    """The stage ends `error` - the bulk download relies on that to look again
    in a week - but the import is not red and its exit code not 1 for a fact
    about the act."""
    from polish_law_toolkit.config import Settings
    from test_pipeline import CIT_META

    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    only_o = dict(CIT_META, texts=[{"fileName": "D19920086.pdf", "type": "O"}])
    client = _recording_client(settings, only_o)
    with Database(settings.database_url) as database:
        result = import_everything("DU/1992/86", client, database,
                                   stages=("ujednolicony",))

    [stage] = result.stages
    assert stage.status == "error"
    assert result.failed == []
