"""`/api`: the services the modules offer, mounted under one roof, and the catalog of them.

The router of each service is built here (`hooks.Service.router`) and included
under `/api/<name>`, so a module has no `/api/` path of its own to keep from
colliding with another's.  A request to a service of a module that is not active
is answered 404 by a guard on its routes (the module's own gate cannot do it:
the routes are mounted by this module).  `GET /api` lists everything that is
served under `/api`, the core's own routes included, grouped by service: as
JSON for a program, and as a page of the interface for a browser.
"""

from __future__ import annotations

import importlib
import re

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from polish_law_toolkit import modules
from polish_law_toolkit.modules.api.hooks import SERVICES
from polish_law_toolkit.web.deps import Deps

#: Names the core's own routes (and FastAPI's) already use under `/api`.
RESERVED = frozenset({"acts", "search", "docs", "openapi.json", "uslugi", "kontrakt"})
NAME = re.compile(r"^[a-z][a-z0-9-]{1,30}$")
CORE = "rdzen"


def _guard(module_name: str):
    def guard() -> None:
        if module_name not in {m.name for m in modules.active()}:
            raise HTTPException(404, f"Moduł „{module_name}” jest wyłączony.")
    return guard


def collect(deps: Deps):
    """`(services, refused)`: the services offered by the modules present, each with its router."""
    services, refused, taken = [], [], set()
    for module in modules.present():
        for point, spec in module.contributes:
            if point != SERVICES:
                continue
            # A contribution that raises is left out and said, as `hooks` has
            # it for every point: one module's broken service must not stop the
            # application from starting, the core's pages and the other
            # services included.
            try:
                offered = modules.load(spec)()
            except Exception as exc:                    # noqa: BLE001 - said in the catalog
                refused.append(f"{module.name}: usługi nie dało się wczytać ({type(exc).__name__}: {exc})")
                continue
            for service in ([offered] if not isinstance(offered, (list, tuple)) else offered):
                if not NAME.match(service.name) or service.name in RESERVED | taken:
                    refused.append(f"{module.name}: nazwa usługi „{service.name}” jest zajęta lub niedozwolona")
                    continue
                try:
                    router = importlib.import_module(service.router).router(deps)
                except Exception as exc:                # noqa: BLE001 - said in the catalog
                    refused.append(f"{module.name}: usługi „{service.name}” nie dało się wczytać "
                                   f"({type(exc).__name__}: {exc})")
                    continue
                taken.add(service.name)
                services.append((module, service, router))
    return services, refused


def _endpoints(schema: dict):
    """`(path, endpoint)` for every operation of the application's OpenAPI schema under `/api`.

    Read from the schema rather than from `app.routes`: included routers are nested objects
    there, while the schema is the flat list of what is served and carries the docstring
    of each handler as its description.
    """
    for path, operations in sorted(schema.get("paths", {}).items()):
        if not path.startswith("/api") or path == "/api":
            continue
        for method, operation in operations.items():
            doc = (operation.get("description") or "").strip().splitlines()
            parameters = operation.get("parameters", [])
            yield path, {
                "metoda": method.upper(),
                "sciezka": path,
                "opis": doc[0].strip() if doc else None,
                "w_sciezce": [p["name"] for p in parameters if p["in"] == "path"],
                "w_zapytaniu": [{"nazwa": p["name"], "wymagany": bool(p.get("required"))}
                                for p in parameters if p["in"] == "query"],
            }


def router(deps: Deps) -> APIRouter:
    root = APIRouter()
    services, refused = collect(deps)
    for module, service, sub in services:
        root.include_router(sub, prefix=f"/api/{service.name}",
                            dependencies=[Depends(_guard(module.name))])
    by_prefix = {f"/api/{service.name}": (module, service) for module, service, _sub in services}

    def listing(request: Request) -> dict:
        on = {m.name for m in modules.active()}
        groups: dict[str, dict] = {CORE: {
            "nazwa": CORE, "etykieta": "Akty i wyszukiwanie", "modul": None,
            "opis": "Akty, ich jednostki i wyszukiwanie.", "trasy": []}}
        for prefix, (module, service) in by_prefix.items():
            if module.name in on:
                groups[service.name] = {"nazwa": service.name, "etykieta": service.label,
                                        "modul": module.name, "opis": service.description, "trasy": []}
        for path, endpoint in _endpoints(request.app.openapi()):
            owner = next((groups[service.name] for prefix, (module, service) in by_prefix.items()
                          if (path == prefix or path.startswith(prefix + "/")) and service.name in groups), None)
            if owner is None and any(path == p or path.startswith(p + "/") for p in by_prefix):
                continue                                  # a service of a module that is switched off
            (owner or groups[CORE])["trasy"].append(endpoint)
        return {"uslugi": list(groups.values()), "dokumentacja": "/api/docs", "openapi": "/api/openapi.json",
                **({"pominiete": refused} if refused else {})}

    @root.get("/api")
    def catalog(request: Request):
        """Spis tras `/api`, pogrupowany według usług."""
        listed = listing(request)
        # A browser asks for HTML first; a program (curl, `requests`, a test
        # client) sends `*/*` or `application/json` and keeps getting the JSON
        # it always got.  The page exists because the link in the menu used to
        # lead to FastAPI's Swagger page: outside the interface, in English, and
        # blank without internet, since it loads its scripts from a CDN.
        if "text/html" in request.headers.get("accept", ""):
            return deps.templates.TemplateResponse(request, "api.html", {"katalog": listed})
        return JSONResponse(listed)

    return root
