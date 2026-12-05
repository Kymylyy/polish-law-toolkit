"""The path prefix the program is reached under, put back on every address it gives out.

Behind a reverse proxy that serves the program under a prefix and strips it
before passing the request on (an Ingress with `rewrite-target`), the program
still believes it stands at the root: its redirects say `/ujednolicone` and its
pages link to `/static/base.css`, and a browser following either leaves the
prefix - and the program - behind.  `POLISH_LAW_TOOLKIT_ROOT_PATH` names that
prefix (`/polskie-ustawy`), and `install` adds one middleware that
writes it back in front of those addresses on the way out.  Unset, nothing is
installed and every address stays what it was.

Rewritten: the `Location` of a redirect, and in an HTML response the `href`,
`src`, `action`, `formaction` and `data-src` attributes and the status strip's
`fetch("/...")`.  Left alone: a hidden field's `value`, which the program reads
back as one of its own addresses and redirects to (and that redirect is
rewritten); a protocol-relative `//host`; an address already under the prefix;
and an export (`x-eksport: 1`), which sets its own base.
"""

from __future__ import annotations

import os
import re

from fastapi import FastAPI, Request
from starlette.responses import Response

ENV = "POLISH_LAW_TOOLKIT_ROOT_PATH"


def root_path() -> str:
    """The prefix as configured, with a leading and no trailing slash; `""` when unset."""
    value = os.environ.get(ENV, "").strip().rstrip("/")
    if value and not value.startswith("/"):
        value = "/" + value
    return value


def install(app: FastAPI, prefix: str | None = None) -> None:
    """Add the middleware to `app`, if there is a prefix to put back.

    Called after every other middleware is added, so that it is the outermost
    and sees the redirects those return too.
    """
    prefix = root_path() if prefix is None else prefix
    if not prefix:
        return
    raw = prefix.encode()
    already = re.escape(raw[1:])
    address = re.compile(
        rb'((?:href|src|action|formaction|data-src)="|fetch\(")/(?!/|' + already + rb'(?:[/"?#]))')

    def located(location: str) -> str:
        if not location.startswith("/") or location.startswith("//"):
            return location
        if location == prefix or location.startswith((prefix + "/", prefix + "?", prefix + "#")):
            return location
        return prefix + location

    @app.middleware("http")
    async def put_back_root_path(request: Request, call_next):
        response = await call_next(request)
        if request.headers.get("x-eksport") == "1":
            return response
        if "location" in response.headers:
            response.headers["location"] = located(response.headers["location"])
        if not response.headers.get("content-type", "").startswith("text/html"):
            return response
        body = b"".join([chunk async for chunk in response.body_iterator])
        body = address.sub(rb"\g<1>" + raw + b"/", body)
        rewritten = Response(content=body, status_code=response.status_code,
                             background=getattr(response, "background", None))
        rewritten.raw_headers = [
            *((name, value) for name, value in response.raw_headers if name != b"content-length"),
            (b"content-length", str(len(body)).encode()),
        ]
        return rewritten