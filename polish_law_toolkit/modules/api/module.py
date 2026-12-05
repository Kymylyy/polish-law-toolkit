"""What the "API" module adds to the core."""

from polish_law_toolkit.modules import Module, Tool

MODULE = Module(
    name="api",
    label="API",
    description="Dane programu dla innych programów (HTTP/JSON): spis tras i dokumentacja.",
    base=True,
    legacy_stamp="",
    hook_points=(("services", "data", "polish_law_toolkit.modules.api.hooks"),),
    tools=(Tool(order=90, path="/api", label="API dla programistów",
                title="Dane dla innych programów", prefixes=("/api",)),),
    routers=((26, "polish_law_toolkit.modules.api.web.api"),),
)
