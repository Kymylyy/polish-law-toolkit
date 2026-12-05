"""`api.services`: the register of publications and the HTML of a text, offered to the API module."""

from __future__ import annotations


def services():
    from polish_law_toolkit.modules.api.hooks import Service

    return [Service(
        name="unified", label="Polskie akty prawne",
        description="Wersje tekstu ujednoliconego i tekst jako plik HTML.",
        router="polish_law_toolkit.modules.unified.web.api")]
