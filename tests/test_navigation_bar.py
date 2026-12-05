"""The bar at the top of every page is arranged from what the modules declare.

The core names no module here: the tests build modules of their own, with
areas and tools of their own, and look at what the core makes of them.
"""

from __future__ import annotations

import inspect
import re
from pathlib import Path

from test_web import client, settings  # noqa: F401
from polish_law_toolkit import modules
from polish_law_toolkit.modules import Area, Module, Tool
from polish_law_toolkit.web import navigation
from polish_law_toolkit.web.routes import home

ROOT = Path(__file__).resolve().parent.parent / "polish_law_toolkit"


def _modules(*declared):
    return tuple(Module(name=f"m{i}", label=f"Moduł {i}", description="", **fields)
                 for i, fields in enumerate(declared))


def test_areas_of_one_group_are_drawn_as_one_pill_led_to_the_lowest_order(monkeypatch):
    found = _modules(
        {"areas": (Area(order=20, path="/b", key="b", prefixes=("/b",), group=("g", "Wspólne")),)},
        {"areas": (Area(order=10, path="/a", key="a", prefixes=("/a",), group=("g", "Wspólne")),)},
        {"areas": (Area(order=30, path="/c", key="c", label="Osobny"),)})
    monkeypatch.setattr(modules, "active", lambda: found)

    pills = home.areas()

    assert [(p["label"], p["path"], p["lit_in"]) for p in pills] == [
        ("Wspólne", "/a", ["a", "b"]), ("Osobny", "/c", ["c"])]


def test_a_tool_is_in_the_menu_whatever_the_page_and_lights_it_on_its_own_pages(monkeypatch):
    found = _modules({"tools": (Tool(order=1, path="/t", label="Narzędzie", prefixes=("/t",)),)})
    monkeypatch.setattr(modules, "active", lambda: found)

    assert [t["on"] for t in home.tools("/gdzie-indziej")] == [False]
    assert [t["on"] for t in home.tools("/t/podstrona")] == [True]


def test_the_front_page_leads_to_the_first_area_and_else_to_the_first_tool(monkeypatch):
    found = _modules({"areas": (Area(order=5, path="/pierwszy", key="p", label="P"),),
                      "tools": (Tool(order=1, path="/narzedzie", label="N"),)})
    monkeypatch.setattr(modules, "active", lambda: found)
    assert (modules.declared_areas() or modules.declared_tools())[0].path == "/pierwszy"

    found = _modules({"tools": (Tool(order=1, path="/narzedzie", label="N"),)})
    monkeypatch.setattr(modules, "active", lambda: found)
    assert (modules.declared_areas() or modules.declared_tools())[0].path == "/narzedzie"


def test_a_page_wears_the_tint_of_the_area_whose_prefix_it_is_under(monkeypatch):
    found = _modules(
        {"areas": (Area(order=1, path="/a", key="a", prefixes=("/a",)),)},
        {"tools": (Tool(order=2, path="/t", label="T", prefixes=("/t",), area="a"),
                   Tool(order=3, path="/u", label="U", prefixes=("/u",)))})
    monkeypatch.setattr(modules, "active", lambda: found)

    def request(path):
        return type("R", (), {"url": type("U", (), {"path": path})})

    assert navigation.area_of(request("/a/x")) == "a"
    assert navigation.area_of(request("/t")) == "a"
    assert navigation.area_of(request("/u")) == ""        # a tool that names no area has no tint
    assert navigation.area_of(request("/zadania")) == ""


def test_the_colours_of_an_area_are_written_for_both_themes_and_only_if_they_are_colours(monkeypatch):
    found = _modules({"areas": (
        Area(order=1, path="/a", key="a", accent=("#112233", "#445566", "#778899", "#aabbcc")),
        Area(order=2, path="/b", key="b", accent=("red; } body { display:none", "#fff", "#fff", "#fff")),
        Area(order=3, path="/c", key="c"))})
    monkeypatch.setattr(modules, "active", lambda: found)

    css = home.area_css()

    assert "body.obszar-a { --accent: #112233; --accent-soft: #445566; }" in css
    assert "prefers-color-scheme: dark" in css and "--accent: #778899" in css
    assert "obszar-b" not in css and "display:none" not in css
    assert "obszar-c" not in css


def test_a_badge_function_that_fails_costs_the_pill_its_counter_and_not_the_page():
    assert home.badges({"badge": "polish_law_toolkit.no_such:fn"}, {}) == []
    assert home.badges({"badge": ""}, {}) == []


def test_a_form_may_return_only_to_a_page_of_the_applications_own_reading_areas(monkeypatch):
    found = _modules({"areas": (
        Area(order=1, path="/a", key="a", prefixes=("/a",), group=("g", "G")),
        Area(order=2, path="/solo", key="s", prefixes=("/solo",)))})
    monkeypatch.setattr(modules, "active", lambda: found)

    assert navigation.safe_back("/a/x?y=1", "/") == "/a/x?y=1"
    assert navigation.safe_back("/act/DU/1/2/3", "/") == "/act/DU/1/2/3"
    assert navigation.safe_back("//elsewhere", "/") == "/"
    assert navigation.safe_back("/solo", "/") == "/"


def test_the_layout_and_the_navigation_of_the_core_name_no_area_of_a_module():
    """What is an area, which colour it has and what it counts is the module's
    to say.  A key or a path here would put a module's name back in the core."""
    text = (ROOT / "web/templates/base.html").read_text(encoding="utf-8")
    text += inspect.getsource(navigation.area_of) + inspect.getsource(navigation.safe_back)
    declared = {path for module in modules.present() for area in module.areas
                for path in (area.path, *area.prefixes) if path != "/act/"}
    declared |= {tool.path for module in modules.present() for tool in module.tools}
    for path in sorted(declared):
        assert f'"{path}' not in text and f"'{path}" not in text, path
    assert not re.search(r"\barea-(u|h|o|os)\b|obszar-(u|h|o|os)\b|--(u|h|o)-soft", text)


def test_a_page_links_the_stylesheet_the_server_serves_and_an_export_carries_it_inline(client):
    page = client.get("/zadania").text
    link = re.search(r'<link rel="stylesheet" href="(/static/base\.css\?v=[0-9a-f]+)"', page)

    assert link and "header.top" not in page.split("</head>")[0]
    sheet = client.get(link.group(1))
    assert sheet.status_code == 200 and sheet.headers["content-type"].startswith("text/css")
    assert "header.top" in sheet.text

    exported = client.get("/zadania?export=1").text
    assert "/static/base.css" not in exported and "header.top" in exported.split("</head>")[0]


#: Tabs whose page is the act itself: its title heads them, and its address and
#: title stand in the `<title>`, so the tab's name need not.
THE_ACT_ITSELF = ("Treść", "Tekst")




# --- the "Zadania" area: one place for the queue, the automats and what the modules add ----------

def test_the_tasks_tabs_are_the_queue_the_automats_the_modules_tabs_and_the_rhythm_last(monkeypatch):
    found = _modules({"task_tabs": ((30, "/m-download", "Pobieranie"),)})
    monkeypatch.setattr(modules, "active", lambda: found)

    tabs = home.task_tabs("/m-download")

    assert [(t["label"], t["on"]) for t in tabs] == [
        ("Kolejka", False), ("Automaty", False), ("Pobieranie", True), ("Rytm i limity", False)]


def test_without_a_module_bringing_a_tab_the_tasks_area_has_only_the_core_tabs(monkeypatch):
    monkeypatch.setattr(modules, "active", lambda: ())

    assert [t["label"] for t in home.task_tabs()] == ["Kolejka", "Automaty", "Rytm i limity"]


def test_the_page_of_the_parallel_jobs_limit_lights_the_rhythm_tab(monkeypatch):
    monkeypatch.setattr(modules, "active", lambda: ())

    lit = [t["label"] for t in home.task_tabs("/ustawienia/kolejka") if t["on"]]

    assert lit == ["Rytm i limity"]


def test_the_menu_has_one_entry_for_the_tasks_and_none_for_the_automats(client):
    menu = client.get("/ujednolicone").text.split('<nav aria-label="Menu główne">')[1].split("</nav>")[0]
    assert 'Zadania' in menu and ">Automaty<" not in menu


def test_the_settings_open_on_their_first_tab_without_a_not_found(client):
    answer = client.get("/ustawienia", follow_redirects=False)
    assert answer.status_code == 303 and answer.headers["location"] == home.settings_tabs()[0]["path"]


def test_the_settings_tabs_no_longer_carry_the_queue_and_the_schedule():
    paths = [t["path"] for t in home.settings_tabs()]
    assert "/harmonogram" not in paths and "/ustawienia/kolejka" not in paths
