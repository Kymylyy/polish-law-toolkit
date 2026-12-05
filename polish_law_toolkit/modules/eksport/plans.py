"""The AI export on the schedule page: by hand, from its page."""

from __future__ import annotations

from polish_law_toolkit.plans import spec

PLANS = (
    spec.Plan(
        key="eksport.ai", title="Eksport dla AI",
        detail="Buduje archiwum JSONL lub Markdown z wybranych aktów. Zlecasz je na stronie eksportu.",
        mode=spec.MANUAL, link="/eksport-ai"),
)
