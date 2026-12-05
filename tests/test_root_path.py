"""The root path put back on the addresses the program gives out (`web/root_path.py`).

A small app of its own rather than `create_app`: what is tested is the
rewriting, and that needs a page with every kind of address on it, not a
database.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.testclient import TestClient

from polish_law_toolkit.web import root_path

PREFIX = "/polskie-ustawy"

PAGE = """<link href="/static/base.css?v=1" rel="stylesheet">
<a href="/search">Szukaj</a>
<form action="/import" method="post">
<input type="hidden" name="wroc" value="/ujednolicone">
<button formaction="/usun">Usuń</button>
</form>
<img data-src="/pdf/1">
<script src="/static/app.js"></script>
<a href="//example.com/x">a</a>
<a href="https://example.com/y">b</a>
<a href="/polskie-ustawy/juz">c</a>
<script>fetch("/stan", {cache: "no-store"})</script>
"""


def client(prefix: str) -> TestClient:
    app = FastAPI()

    @app.get("/strona", response_class=HTMLResponse)
    def page():
        return PAGE

    @app.get("/dalej")
    def onward():
        return RedirectResponse("/ujednolicone", status_code=303)

    @app.get("/na-zewnatrz")
    def outside():
        return RedirectResponse("https://example.com/", status_code=303)

    @app.get("/tekst", response_class=PlainTextResponse)
    def text():
        return 'href="/a"'

    root_path.install(app, prefix)
    return TestClient(app, follow_redirects=False)


def test_the_addresses_of_a_page_get_the_prefix():
    body = client(PREFIX).get("/strona").text
    assert 'href="/polskie-ustawy/static/base.css?v=1"' in body
    assert 'href="/polskie-ustawy/search"' in body
    assert 'action="/polskie-ustawy/import"' in body
    assert 'formaction="/polskie-ustawy/usun"' in body
    assert 'data-src="/polskie-ustawy/pdf/1"' in body
    assert 'src="/polskie-ustawy/static/app.js"' in body
    assert 'fetch("/polskie-ustawy/stan"' in body


def test_what_is_not_an_address_of_the_program_is_left_alone():
    body = client(PREFIX).get("/strona").text
    assert 'value="/ujednolicone"' in body
    assert 'href="//example.com/x"' in body
    assert 'href="https://example.com/y"' in body
    assert 'href="/polskie-ustawy/juz"' in body
    assert "/polskie-ustawy/polskie-ustawy" not in body


def test_the_length_is_counted_again():
    response = client(PREFIX).get("/strona")
    assert response.headers["content-length"] == str(len(response.content))


def test_a_redirect_gets_the_prefix():
    response = client(PREFIX).get("/dalej")
    assert response.status_code == 303
    assert response.headers["location"] == "/polskie-ustawy/ujednolicone"


def test_a_redirect_elsewhere_is_left_alone():
    assert client(PREFIX).get("/na-zewnatrz").headers["location"] == "https://example.com/"


def test_what_is_not_html_is_left_alone():
    assert client(PREFIX).get("/tekst").text == 'href="/a"'


def test_an_export_is_left_alone():
    assert client(PREFIX).get("/strona", headers={"x-eksport": "1"}).text == PAGE


def test_without_a_prefix_nothing_changes():
    plain = client("")
    assert plain.get("/strona").text == PAGE
    assert plain.get("/dalej").headers["location"] == "/ujednolicone"


def test_the_prefix_is_read_from_the_environment(monkeypatch):
    monkeypatch.setenv(root_path.ENV, " polskie-ustawy/ ")
    assert root_path.root_path() == PREFIX
    monkeypatch.delenv(root_path.ENV)
    assert root_path.root_path() == ""