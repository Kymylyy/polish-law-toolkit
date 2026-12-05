"""Thin, dependency-light client for the Sejm ELI API.

Only the endpoints the importer needs are wrapped:

* ``GET /acts/{publisher}/{year}/{pos}``              - act metadata
* ``GET /acts/{publisher}/{year}/{pos}/text/{type}/{file}`` - a specific rendition
* ``GET /acts/{publisher}/{year}/{pos}/text.pdf``     - default rendition
* ``GET /acts/search``                                - title/keyword search

Downloads are cached on disk so re-running an import (or the test suite) does not
hammer the API.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import random
import re
import threading
import time
import uuid
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from . import api_gate
from .config import Settings
from .filestore import FileStore
from .ids import ActId

# Rendition codes used by the ELI API, best first.  "U" is the *tekst ujednolicony*
# maintained by the Chancellery of the Sejm - the consolidated text we want.
#: The core names the renditions it reads; a module that reads others adds
#: their names (`TEXT_TYPE_LABELS` of its vocabulary), and `--text-type` offers
#: exactly the codes named here.
TEXT_TYPE_LABELS = {
    "U": "tekst ujednolicony",
    "O": "tekst ogłoszony",
    "H": "tekst HTML",
}
TEXT_TYPE_PRIORITY = ("U", "T", "O", "I")

#: Pulls publisher/year/position back out of a URL `renditions()` built -
#: `.../acts/{publisher}/{year}/{position}/...` - so a download can be cached
#: by what it actually is rather than by whichever `ActId` happened to be
#: passed to fetch it.  See `EliClient._cache_dir_for`.
_RENDITION_URL_RE = re.compile(r"/acts/([^/]+)/(\d+)/(\d+)/")


class EliError(RuntimeError):
    """Any failure while talking to the ELI API."""


class ActNotFound(EliError):
    pass


@dataclass(slots=True)
class TextRendition:
    """One downloadable rendition of an act's text."""

    text_type: str
    file_name: str
    url: str

    @property
    def label(self) -> str:
        return TEXT_TYPE_LABELS.get(self.text_type, self.text_type)

    @property
    def is_pdf(self) -> bool:
        return self.file_name.lower().endswith(".pdf")


@dataclass(slots=True)
class RequestRecord:
    """One attempt at one request, as `Module.request_observers` see it."""

    url: str
    #: The HTTP status, or `None` when no answer came (a timeout, a refused connection).
    status: int | None
    #: Bytes of the answer; 0 for a refusal.
    size: int
    seconds: float
    #: The source asked to be left alone (429 or 503), as opposed to failing.
    throttled: bool = False
    #: The `Retry-After` it gave, in seconds, where it gave one.
    retry_after: float | None = None
    background: bool = False
    #: Where the client's installation keeps its data, so a module that counts
    #: requests can write to the right database without asking for settings.
    database_url: str | None = None


class EliClient:
    #: Work nobody is waiting for (a bulk fetch) sets this, and then takes
    #: only `Settings.api_background_slots` of the places in `api_gate`.
    background: bool = False

    #: Requests this client has sent, retries included.  A sweep reads the
    #: difference before and after an act, so its report can say what the act
    #: cost: the API budget is counted in requests, and without the figure a
    #: bulk reconciliation could not be planned, only guessed at.
    requests_made: int = 0

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or Settings()
        self.settings.ensure_dirs()

    def _observe(self, record: RequestRecord) -> None:
        """Tell the modules counting requests; a counter that fails costs the request nothing."""
        try:
            from . import modules

            for observer in modules.loaded("request_observers"):
                observer(record)
        except Exception:                             # noqa: BLE001 - a counter, not the request
            pass

    # ---------------------------------------------------------------- transport

    def _request(self, url: str, accept: str) -> bytes:
        from .offline import refuse_request

        refuse_request(self.settings, "ELI")
        last: Exception | None = None
        for attempt in range(self.settings.max_retries):
            req = urllib.request.Request(
                url, headers={"User-Agent": self.settings.user_agent, "Accept": accept}
            )
            pause = self.settings.backoff ** attempt
            started = time.monotonic()
            self.requests_made += 1
            try:
                # The place is held for the request only, never for the pause
                # after a refusal: a job backing off must not keep the others
                # out of the API (`api_gate`).
                with api_gate.hold(self.settings.root / "api-gate",
                                   self.settings.api_slots,
                                   self.settings.api_background_slots
                                   if self.background else None):
                    with urllib.request.urlopen(
                            req, timeout=self.settings.timeout) as resp:
                        body = resp.read()
                self._observe(RequestRecord(
                    url, getattr(resp, "status", 200), len(body),
                    time.monotonic() - started, background=self.background,
                    database_url=self.settings.database_url))
                return body
            except urllib.error.HTTPError as exc:
                throttled = exc.code in (429, 503)
                asked = api_gate.retry_after(exc.headers, 0.0) if throttled else None
                self._observe(RequestRecord(
                    url, exc.code, 0, time.monotonic() - started,
                    throttled=throttled, retry_after=asked or None,
                    background=self.background, database_url=self.settings.database_url))
                if exc.code == 404:
                    raise ActNotFound(f"404 Not Found: {url}") from exc
                if exc.code < 500 and exc.code != 429:
                    raise EliError(f"HTTP {exc.code} for {url}") from exc
                last = exc
                pause = api_gate.retry_after(exc.headers, pause)
            # `IncompleteRead` (a connection cut while the body is read) is an
            # `HTTPException`, not an `OSError`: left out, it skipped the retries
            # and left the client as a raw exception no caller was written for.
            except (urllib.error.URLError, TimeoutError, OSError,
                    http.client.HTTPException) as exc:
                self._observe(RequestRecord(
                    url, None, 0, time.monotonic() - started, background=self.background,
                    database_url=self.settings.database_url))
                last = exc
            if attempt < self.settings.max_retries - 1:
                # Jittered: eight jobs refused in the same second would
                # otherwise come back in the same second, and be refused again.
                time.sleep(pause * (0.75 + 0.5 * random.random()))
        raise EliError(f"Giving up on {url} after {self.settings.max_retries} attempts: {last}")

    def _get_json(self, path: str) -> object:
        url = f"{self.settings.api_base}{path}"
        raw = self._request(url, "application/json")
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise EliError(f"Malformed JSON from {url}: {exc}") from exc

    # ----------------------------------------------------------------- metadata

    def act_metadata(self, act: ActId) -> dict:
        data = self._get_json(f"/acts/{act.publisher}/{act.year}/{act.position}")
        if not isinstance(data, dict):
            raise EliError(f"Unexpected metadata payload for {act.eli}")
        return data

    def publisher_years(self, publisher: str = "DU") -> list[int]:
        """The years a journal has acts for, from the journal's own entry."""
        data = self._get_json(f"/acts/{publisher}")
        if not isinstance(data, dict) or not isinstance(data.get("years"), list):
            raise EliError(f"Unexpected publisher payload for {publisher}")
        return sorted(int(year) for year in data["years"])

    def year_listing(self, publisher: str, year: int) -> list[dict]:
        """Every act a journal published in one year, in one request.

        The listing is one megabyte for a recent year and carries, per act, the
        title, kind, status, dates and `changeDate` - not the list of texts,
        which only the act's own metadata has.  That is enough to know which
        acts exist and which the source says have a tekst ujednolicony.
        """
        data = self._get_json(f"/acts/{publisher}/{int(year)}")
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise EliError(f"Unexpected listing payload for {publisher}/{year}")
        return items

    def search(self, **params) -> dict:
        clean = {k: v for k, v in params.items() if v not in (None, "")}
        query = urllib.parse.urlencode(clean)
        data = self._get_json(f"/acts/search?{query}")
        if not isinstance(data, dict):
            raise EliError("Unexpected search payload")
        return data

    # ------------------------------------------------------------------- texts

    def renditions(self, act: ActId, metadata: dict) -> list[TextRendition]:
        """All renditions advertised for an act, ordered by our preference."""
        base = f"{self.settings.api_base}/acts/{act.publisher}/{act.year}/{act.position}"
        out: list[TextRendition] = []
        seen: set[tuple[str, str]] = set()
        for entry in metadata.get("texts") or []:
            ttype = str(entry.get("type") or "").upper()
            fname = str(entry.get("fileName") or "")
            if not ttype or not fname or (ttype, fname) in seen:
                continue
            seen.add((ttype, fname))
            url = f"{base}/text.html" if ttype == "H" else f"{base}/text/{ttype}/{fname}"
            out.append(TextRendition(ttype, fname, url))
        if not out and metadata.get("textPDF"):
            out.append(TextRendition("O", "text.pdf", f"{base}/text.pdf"))

        order = {t: i for i, t in enumerate(TEXT_TYPE_PRIORITY)}
        out.sort(key=lambda r: (order.get(r.text_type, 90), r.file_name))
        return out

    def pick_rendition(
        self,
        renditions: list[TextRendition],
        preferred: str | Sequence[str] | None = None,
    ) -> TextRendition:
        """Choose the rendition to import.

        Defaults to the best available PDF, preferring the consolidated text.

        ``preferred`` is either **one** ELI text type (``U``, ``T``, ``O``,
        ``I``, ``H``), which is a demand - absent, it raises, because a person
        who typed ``--text-type O`` asked for that text and not for whatever
        else the act happens to carry - or a **sequence** of them, which is a
        ladder: the first that is actually published wins, and it raises only
        when none of them is.

        The ladder is why the sequence form exists.  A text published under
        its own address has a ``U`` that is the act by itself in the layout
        this reader is tuned to, so it is always tried first - but some
        publications do not offer one at all (DU/2026/191, the consolidated
        text of the ustawa o PCC in force today, offers only ``T``/``O``/``I``),
        and demanding ``U`` there failed the import outright and stopped the
        act's versions short of the state it actually stands in.
        """
        if isinstance(preferred, str):
            preferred = (preferred,)
        if preferred:
            wanted = [t.upper() for t in preferred]
            for want in wanted:
                for r in renditions:
                    if r.text_type == want:
                        return r
            raise EliError(
                f"Rendition {'/'.join(wanted)!r} not available; have: "
                + ", ".join(sorted({r.text_type for r in renditions}) or ["none"])
            )
        for r in renditions:
            if r.is_pdf:
                return r
        if renditions:
            return renditions[0]
        raise EliError("Act has no downloadable text")

    def _cache_dir_for(self, act: ActId, rendition: TextRendition) -> Path:
        """Where a rendition's file lives on disk.

        Keyed by the rendition's own URL, when that URL is shaped the way
        this client's own `renditions()` builds it - not by the `act` a
        caller happens to pass to `download`.  A `U` rendition is
        fetched both under its own address (as a version of the act it is
        published for) and, historically, under the base act's -
        the same file, two different cache entries, one of them silently
        stale the moment the other refreshes.  Falls back to `act` only for a
        URL this client did not itself construct (a test double's, say).
        """
        match = _RENDITION_URL_RE.search(rendition.url)
        if match:
            publisher, year, position = match.groups()
            return self.settings.cache_dir / publisher / year / position
        return self.settings.cache_dir / act.publisher / str(act.year) / str(act.position)

    def _cache_file_for(self, act: ActId, rendition: TextRendition) -> Path:
        """The file a rendition is cached in - see `_cache_dir_for`."""
        suffix = ".html" if rendition.text_type == "H" else Path(rendition.file_name).suffix
        return (self._cache_dir_for(act, rendition)
                / f"{rendition.text_type}_{Path(rendition.file_name).stem}{suffix}")

    def cached(self, act: ActId, rendition: TextRendition) -> tuple[bytes, Path] | None:
        """A rendition's cached copy, or `None` - never a request.

        For a caller that has promised not to fetch: re-asking the checks of
        a stored text is "read the file again", and `download(refresh=False)`
        is not that, because it fetches whatever the cache no longer holds.
        The same `%PDF` guard as `download`, so a truncated file is absent
        here too rather than handed on as though it were the text.
        """
        target = self._cache_file_for(act, rendition)
        held = FileStore(self.settings).read(target)
        if held is None:
            return None
        if rendition.is_pdf and not held.startswith(b"%PDF"):
            return None
        return held, target

    def download(
        self, act: ActId, rendition: TextRendition, *, refresh: bool = False
    ) -> tuple[bytes, Path]:
        """Fetch a rendition, using (and filling) the on-disk cache.

        `refresh` bypasses a cached copy and re-fetches, overwriting it: an
        act's own `U` rendition sits at a fixed URL and file name but is not a
        fixed *file* - the Kancelaria republishes it after every change -
        so trusting the cache by default would otherwise serve the same
        stale text forever.  A cached file that fails the `%PDF` guard below
        is treated as though it were not there at all and re-fetched, whether
        or not `refresh` was asked for: nothing trusts a truncated download
        just because it once landed on disk.
        """
        target = self._cache_file_for(act, rendition)
        if not refresh:
            held = self.cached(act, rendition)
            if held is not None:
                return held

        # The API answers 406 to "application/pdf"; its own documentation asks
        # for the generic binary type on the text endpoints.
        accept = "text/html" if rendition.text_type == "H" else "application/octet-stream"
        payload = self._request(rendition.url, accept)
        if rendition.is_pdf and not payload.startswith(b"%PDF"):
            raise EliError(f"{rendition.url} did not return a PDF")
        # Written to a temporary name and moved into place, so a process
        # killed mid-write never leaves a truncated file trusted as complete -
        # and to a name of its own, so two jobs fetching the same act that changes others
        # at once do not write into one file (`fileio`).
        FileStore(self.settings).write(target, payload)
        return payload, target


def sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def cached_under(text, fallback: ActId) -> ActId:
    """Which act's cache a stored text's PDF lives under.

    Usually the act's own; a module may know the file came from another
    address (`modules.source_act`), and that is where it was cached.  Here,
    beside the cache it names, because every reader of a stored PDF needs it -
    the visual check, the page view, the model's reference reading, a
    reprocess.
    """
    from . import modules

    return modules.source_act(text, fallback)


def _add_what_the_modules_name() -> None:
    """Take the rendition names the modules present add (`TEXT_TYPE_LABELS`).

    From every module present rather than active: a text a module stored while
    it was on keeps its name when it is off, and the CLI offers the codes
    before any state has been read.
    """
    from . import modules

    TEXT_TYPE_LABELS.update(modules.vocabulary_dict("TEXT_TYPE_LABELS"))


_add_what_the_modules_name()
