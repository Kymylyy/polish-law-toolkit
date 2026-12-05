"""What the "Eksport dla AI" module adds to the core."""

from polish_law_toolkit.modules import Module, Tool

MODULE = Module(
    machinery=("^/eksport-ai(?:/|$)",),
    name="eksport",
    label="Eksport dla AI",
    description="Teksty ujednolicone dla programów i modeli AI: Markdown, JSONL i spis aktów.",
    base=True,
    legacy_stamp="",
    requires=("unified",),
    enhances=("api",),
    contributes=(("api.services", "polish_law_toolkit.modules.eksport.service:services"),),
    jobs=("polish_law_toolkit.modules.eksport.jobs:JOBS",),
    job_api=("polish_law_toolkit.modules.eksport.jobs",),
    aftermath=("polish_law_toolkit.modules.eksport.jobs",),
    no_follow_up=("eksport_ai",),
    fragments=(("lista_akt_pliki", "_md_wiersz.html"),
               ("lista_akt_pliki_dokument", "_md_dokument.html")),
    routers=((36, "polish_law_toolkit.modules.eksport.web.eksport_ai"),),
    schedules=("polish_law_toolkit.modules.eksport.plans:PLANS",),
    tools=(Tool(order=34, path="/eksport-ai", label="Eksport dla AI",
                title="Teksty w Markdownie i JSONL dla modeli AI",
                prefixes=("/eksport-ai",)),),
    cli=("polish_law_toolkit.modules.eksport.cli:register",
         "polish_law_toolkit.modules.eksport.cli_dane:register"),
)
