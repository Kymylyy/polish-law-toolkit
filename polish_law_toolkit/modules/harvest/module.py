"""What the bulk-fetching module adds to the core.

Fetches the library in bulk and keeps it current, politely: a catalog read from
the source's yearly lists, a persistent queue, a budget of requests and a brake
for when the source refuses.  It fetches nothing itself - the modules that know
a kind of document offer it as a provider (`Module.fetch_providers`) - so it
names neither of them and is whole with any.
"""

from polish_law_toolkit.modules import Module

MODULE = Module(
    machinery=("^/pobieranie/(?:zapisz|pauza|wznow|uruchom)$",),
    name="harvest",
    legacy_stamp="",
    label="Pobieranie masowe",
    description=("Katalog aktów z wykazów źródła, trwała kolejka pobierania i "
                 "sprawdzania, budżet żądań, przerwa po odmowie źródła, wstrzymywanie."),
    base=True,
    schedules_fetching=True,
    tables=("harvest_catalog", "harvest_queue", "harvest_usage", "harvest_state"),
    db_mixins=("polish_law_toolkit.modules.harvest.db:HarvestQueries",),
    settings=("polish_law_toolkit.modules.harvest.settings:HarvestSettings",),
    pinned_off=("polish_law_toolkit.modules.harvest.settings:pinned_off",),
    jobs=("polish_law_toolkit.modules.harvest.jobs:JOBS",),
    network_jobs=("kolejka_pobierania",),
    job_api=("polish_law_toolkit.modules.harvest.jobs",),
    cli=("polish_law_toolkit.modules.harvest.cli:register",),
    schedules=("polish_law_toolkit.modules.harvest.plans:PLANS",),
    request_observers=("polish_law_toolkit.modules.harvest.budget:observe",),
    routers=((30, "polish_law_toolkit.modules.harvest.web.pobieranie"),),
    pipeline=(
        ("znany", "auto", "harvest.pobieranie", "Akty z wykazów źródła trafiają do katalogu i do bazy"),
        ("pobrany", "auto", "harvest.pobieranie", "Pobieranie tekstów z kolejki, w granicach limitu żądań"),
    ),
    task_tabs=((30, "/pobieranie", "Pobieranie masowe", "teksty wszystkich aktów w tle"),),
    vocabulary=("polish_law_toolkit.modules.harvest.vocabulary",),
    parcel=("polish_law_toolkit.modules.harvest.parcel:SPEC",),
    status=("polish_law_toolkit.modules.harvest.status:strip",),
    fragments=(("status_chips", "_pasek_pobierania.html"),),
)
