"""A small MCP server over the static files of `statyczne.py`: it reads files, it holds nothing.

A language model's client starts it as a child process (`python -m
polish_law_toolkit eksport mcp --zrodlo ...`) and talks JSON-RPC over its
standard input and output, one message to a line.  The source is either a
directory (a clone of the data repository) or a base URL (the site on GitHub
Pages, or `raw.githubusercontent.com/...`), so a person can use it with nothing
installed but this package and no database.  The protocol is spoken by hand
because the part of it a read-only tool server needs is small, and a dependency
the public tree does not otherwise have would be the first.

Search is deliberately plain: acts by words of the title and address from the
index, and a phrase inside one act by scanning its provisions.  There is no
index of the whole text: that is what a server with a database is for.

Output of a tool is text, and carries the disclaimer of the data it came from
once per answer, so a model that quotes it quotes the limit too.
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

PROTOCOL = "2024-11-05"
NAME = "polskie-ustawy"
LIMIT = 50
#: A single answer is cut here: a model's context is the scarce thing, and a whole act is one `pobierz_akt` away.
MAX_CHARS = 60_000


class Source:
    """Files under a directory or under a URL: `read(path)` answers text, or raises `FileNotFoundError`."""

    def __init__(self, where: str):
        self.where = where
        self.remote = where.startswith(("http://", "https://"))

    def read(self, path: str) -> str:
        if self.remote:
            url = self.where.rstrip("/") + "/" + urllib.parse.quote(path)
            try:
                with urllib.request.urlopen(url, timeout=30) as response:        # noqa: S310 - http(s) only, checked above
                    return response.read().decode("utf-8")
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    raise FileNotFoundError(path) from exc
                raise
        base = Path(self.where).resolve()
        target = (base / path).resolve()
        if base != target and base not in target.parents:
            raise FileNotFoundError(path)
        return target.read_text(encoding="utf-8")

    def json(self, path: str) -> Any:
        return json.loads(self.read(path))

    def jsonl(self, path: str) -> list[dict]:
        return [json.loads(line) for line in self.read(path).splitlines() if line.strip()]


class Tools:
    """What the server offers: each tool is a method answering text from the files."""

    def __init__(self, source: Source):
        self.source = source
        self._index: dict | None = None

    # ----------------------------------------------------------------- helpers

    def index(self) -> dict:
        if self._index is None:
            self._index = self.source.json("indeks/akty.json")
        return self._index

    def entry(self, eli: str) -> dict:
        wanted = eli.strip().upper().replace("-", "/")
        for entry in self.index()["akty"]:
            if entry["id"].upper() == wanted:
                return entry
        raise KeyError(f"Nie ma aktu {eli!r} w indeksie. Użyj `lista_aktow`.")

    def versions(self, entry: dict) -> list[dict]:
        return self.source.json("indeks/wersje.json")["akty"].get(entry["id"], [])

    def _with_notice(self, text: str) -> str:
        notice = self.index().get("uwaga", "")
        out = text if len(text) <= MAX_CHARS else (
            text[:MAX_CHARS] + "\n\n[Odpowiedź skrócona. Użyj `pobierz_jednostke` albo `szukaj_w_akcie`, "
            "żeby dostać mniejszy fragment.]")
        return f"{out}\n\n---\n{notice}" if notice else out

    # ------------------------------------------------------------------- tools

    def lista_aktow(self, zapytanie: str = "", rok: int | None = None, limit: int = 20) -> str:
        words = zapytanie.lower().split()
        found = []
        for e in self.index()["akty"]:
            haystack = f"{e['id']} {e['adres']} {e['tytul']}".lower()
            if rok is not None and e["rok"] != rok:
                continue
            if all(w in haystack for w in words):
                found.append(e)
        limit = max(1, min(int(limit), LIMIT))
        lines = [f"{e['id']} | {e['adres']} | {e['tytul']} | wersji: {e['wersji']}" for e in found[:limit]]
        head = f"Znaleziono {len(found)} aktów" + (f", pokazuję {limit}" if len(found) > limit else "") + ":"
        return self._with_notice("\n".join([head, *lines]))

    def pobierz_akt(self, id: str, wersja: int | None = None) -> str:
        entry = self.entry(id)
        return self._with_notice(self.source.read(self._md(entry, wersja)))

    def _md(self, entry: dict, wersja: int | None) -> str:
        if wersja is None:
            return entry["md"]
        for v in self.versions(entry):
            if v["wersja"] == int(wersja):
                return v["md"]
        raise KeyError(f"Akt {entry['id']} nie ma wersji {wersja}. Użyj `wersje_aktu`.")

    def _rows(self, entry: dict, wersja: int | None) -> list[dict]:
        if wersja is None:
            return self.source.jsonl(entry["jednostki"])
        for v in self.versions(entry):
            if v["wersja"] == int(wersja):
                return self.source.jsonl(v["jsonl"])
        raise KeyError(f"Akt {entry['id']} nie ma wersji {wersja}. Użyj `wersje_aktu`.")

    def wersje_aktu(self, id: str) -> str:
        entry = self.entry(id)
        lines = []
        for v in self.versions(entry) or [{"wersja": 1, "aktualna": True, "od": None, "stan_na": entry["stan_na"],
                                           "roznice": None}]:
            lines.append(f"wersja {v['wersja']}{' (aktualna)' if v['aktualna'] else ''} | widziana od: "
                         f"{(v['od'] or 'nieznana')[:10]} | {v.get('stan_na') or ''}"
                         + (f" | różnice od poprzedniej: {v['wersja'] - 1} → {v['wersja']}" if v.get("roznice") else ""))
        return self._with_notice(f"{entry['adres']}: {entry['tytul']}\n" + "\n".join(lines))

    def roznice(self, id: str, od: int, do: int) -> str:
        entry = self.entry(id)
        for v in self.versions(entry):
            if v["wersja"] == int(do) and v.get("roznice") and int(od) == int(do) - 1:
                return self._with_notice(self.source.read(v["roznice"]))
        raise KeyError("Różnice są policzone tylko między sąsiednimi wersjami (od = do − 1); "
                       "zobacz `wersje_aktu`.")

    def pobierz_jednostke(self, id: str, cytat: str, wersja: int | None = None) -> str:
        """The provision named by `cytat` (`art. 4 ust. 2`) with everything under it."""
        entry = self.entry(id)
        wanted = " ".join(cytat.split()).lower()
        rows = [r for r in self._rows(entry, wersja)
                if (c := " ".join((r["cytat"] or "").split()).lower()) == wanted or c.startswith(wanted + " ")]
        if not rows:
            raise KeyError(f"Nie ma jednostki {cytat!r} w {entry['adres']}. Przykład cytatu: `art. 4 ust. 2`.")
        text = "\n".join(f"{r['cytat']}: {r['tekst']}" + (f"\n  [{r['zmiana']}]" if r["zmiana"] else "") for r in rows)
        return self._with_notice(f"{entry['adres']}, {cytat}:\n{text}")

    def szukaj_w_akcie(self, id: str, fraza: str, limit: int = 20, wersja: int | None = None) -> str:
        entry = self.entry(id)
        wanted = fraza.lower()
        hits = [r for r in self._rows(entry, wersja) if wanted in (r["tekst"] or "").lower()]
        limit = max(1, min(int(limit), LIMIT))
        lines = [f"{r['cytat']}: {r['tekst']}" for r in hits[:limit]]
        head = f"{len(hits)} jednostek zawiera {fraza!r} w {entry['adres']}" + (f" (pokazuję {limit})" if len(hits) > limit else "")
        return self._with_notice("\n".join([head + ":", *lines]))


#: name -> (description, JSON Schema of the arguments); the order is the order a client shows them.
SPEC: dict[str, tuple[str, dict]] = {
    "lista_aktow": ("Wyszukaj akty po słowach z tytułu lub adresu (np. 'podatek dochodowy'), opcjonalnie po roku.",
                    {"zapytanie": {"type": "string"}, "rok": {"type": "integer"}, "limit": {"type": "integer"}}),
    "pobierz_akt": ("Cały tekst ujednolicony aktu jako Markdown. `id` to adres ELI, np. DU/1992/86. "
                    "Dla dużych aktów wolisz `pobierz_jednostke`.",
                    {"id": {"type": "string"}, "wersja": {"type": "integer"}}),
    "pobierz_jednostke": ("Jeden artykuł, ustęp lub punkt (cytat: 'art. 4 ust. 2') razem z jednostkami podrzędnymi.",
                          {"id": {"type": "string"}, "cytat": {"type": "string"}, "wersja": {"type": "integer"}}),
    "szukaj_w_akcie": ("Jednostki aktu, w których tekście jest dana fraza (bez wielkości liter).",
                       {"id": {"type": "string"}, "fraza": {"type": "string"}, "limit": {"type": "integer"},
                        "wersja": {"type": "integer"}}),
    "wersje_aktu": ("Wersje tekstu ujednoliconego aktu: numery, daty i które mają różnice.",
                    {"id": {"type": "string"}}),
    "roznice": ("Co zmieniło się między sąsiednimi wersjami aktu (od = do − 1).",
                {"id": {"type": "string"}, "od": {"type": "integer"}, "do": {"type": "integer"}}),
}
REQUIRED = {"lista_aktow": [], "pobierz_akt": ["id"], "pobierz_jednostke": ["id", "cytat"],
            "szukaj_w_akcie": ["id", "fraza"], "wersje_aktu": ["id"], "roznice": ["id", "od", "do"]}


def tool_list() -> list[dict]:
    return [{"name": name, "description": text,
             "inputSchema": {"type": "object", "properties": props, "required": REQUIRED[name]}}
            for name, (text, props) in SPEC.items()]


def handle(tools: Tools, message: dict) -> dict | None:
    """One JSON-RPC message in, the reply out (`None` for a notification, which has no reply)."""
    method, ident = message.get("method"), message.get("id")
    if ident is None:
        return None

    def ok(result):
        return {"jsonrpc": "2.0", "id": ident, "result": result}

    def fail(code, text):
        return {"jsonrpc": "2.0", "id": ident, "error": {"code": code, "message": text}}

    if method == "initialize":
        return ok({"protocolVersion": PROTOCOL, "capabilities": {"tools": {}},
                   "serverInfo": {"name": NAME, "version": "1"}})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": tool_list()})
    if method == "tools/call":
        params = message.get("params") or {}
        name, args = params.get("name"), params.get("arguments") or {}
        if name not in SPEC:
            return fail(-32602, f"Nieznane narzędzie: {name}")
        call: Callable[..., str] = getattr(tools, name)
        try:
            text, error = call(**args), False
        except (KeyError, FileNotFoundError) as exc:
            text, error = str(exc.args[0] if exc.args else exc), True
        except TypeError as exc:
            text, error = f"Błędne argumenty: {exc}", True
        except (OSError, ValueError) as exc:           # an unreachable source, a file that is not JSON
            text, error = f"Nie udało się odczytać danych: {exc}", True
        return ok({"content": [{"type": "text", "text": text}], "isError": error})
    return fail(-32601, f"Nieznana metoda: {method}")


def serve(source: str, stdin=None, stdout=None) -> int:
    """Answer messages from `stdin` until it closes; nothing but replies goes to `stdout`."""
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    tools = Tools(Source(source))
    for line in stdin:
        if not line.strip():
            continue
        try:
            reply = handle(tools, json.loads(line))
        except json.JSONDecodeError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Zły JSON"}}
        if reply is not None:
            stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            stdout.flush()
    return 0
