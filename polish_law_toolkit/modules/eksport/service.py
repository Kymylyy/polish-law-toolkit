"""`api.services`: the export of an act and the ordering of archives, offered to the API module."""

from __future__ import annotations


def services():
    from polish_law_toolkit.modules.api.hooks import Service

    return [Service(
        name="eksport", label="Eksport dla AI",
        description="Akt jako JSON, JSONL albo Markdown oraz archiwum ZIP.",
        router="polish_law_toolkit.modules.eksport.web.api")]
