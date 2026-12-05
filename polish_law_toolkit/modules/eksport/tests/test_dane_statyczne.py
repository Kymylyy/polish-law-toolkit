"""The static layout for a model or a site: files, versions, differences, the site and the MCP server."""

from __future__ import annotations

import io
import json

import pytest

from helpers.acts import META, TREE_LINES, store
from helpers.pdf import line
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.modules.eksport import mcp_server, podglad, statyczne

CHANGED = [line(97, "Art. 1. 1. Ustawa reguluje opodatkowanie dochodów podatników.")] + TREE_LINES[1:] + [
    line(97, "Art. 2. Ustawa wchodzi w życie z dniem ogłoszenia.")]


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    return made


def _two_versions(db):
    """The act as the source published it twice: the older text archived, the newer in use."""
    act_id, first, _ = store(db)
    db.add_unified_publication(act_id, sha256="aaa", byte_size=1, file_name="a.pdf", source_url="https://x/a.pdf",
                               archive_path=None, eli_change_date="2026-01-01", seen_at="2026-01-02T00:00:00",
                               text_id=first)
    db.archive_unified_row(first)
    db.conn.commit()
    _, second, _ = store(db, lines=CHANGED)
    db.add_unified_publication(act_id, sha256="bbb", byte_size=1, file_name="b.pdf", source_url="https://x/b.pdf",
                               archive_path=None, eli_change_date="2026-06-01", seen_at="2026-06-02T00:00:00",
                               text_id=second)
    db.conn.commit()


@pytest.fixture
def built(settings, tmp_path):
    out = tmp_path / "dane"
    with Database(settings.database_url) as db:
        _two_versions(db)
        rows = [r for r in db.list_unified_texts() if r["text_id"]]
        result = statyczne.build(db, rows, out)
    return out, result


def test_an_act_is_written_under_its_publisher_year_and_position_with_its_text_in_three_forms(built):
    out, result = built
    folder = out / "akty" / "DU" / "1992" / "86"
    assert {p.name for p in folder.iterdir()} >= {"akt.md", "akt.json", "jednostki.jsonl", "wersje", "roznice"}
    assert "opodatkowanie dochodów podatników" in (folder / "akt.md").read_text(encoding="utf-8")
    assert result["akty"][0]["katalog"] == "akty/DU/1992/86" and not result["nieudane"]


def test_the_index_lists_every_act_with_the_paths_of_its_files_and_a_split_by_year(built):
    out, _ = built
    index = json.loads((out / "indeks" / "akty.json").read_text(encoding="utf-8"))
    entry = index["akty"][0]
    assert entry["id"] == "DU/1992/86" and entry["wersji"] == 2 and (out / entry["md"]).is_file()
    assert (out / "indeks" / "akty-1992.json").is_file()
    assert "bez mocy urzędowej" in index["uwaga"]


def test_the_older_text_keeps_its_own_files_and_the_current_one_is_not_written_twice(built):
    out, _ = built
    history = json.loads((out / "indeks" / "wersje.json").read_text(encoding="utf-8"))["akty"]["DU/1992/86"]
    assert [v["wersja"] for v in history] == [1, 2] and [v["aktualna"] for v in history] == [False, True]
    assert history[0]["md"].endswith("wersje/1.md") and history[1]["md"].endswith("akt.md")
    assert "dochodów osób prawnych" in (out / history[0]["md"]).read_text(encoding="utf-8")
    assert not (out / "akty/DU/1992/86/wersje/2.md").exists()


def test_the_difference_between_neighbouring_versions_names_what_changed_added_and_removed(built):
    out, _ = built
    diff = json.loads((out / "akty/DU/1992/86/roznice/1_2.json").read_text(encoding="utf-8"))
    assert diff["podsumowanie"]["zmieniono"] >= 1 and diff["podsumowanie"]["dodano"] >= 1
    changed = next(c for c in diff["zmiany"] if c["cytat"] == "art. 1 ust. 1")
    assert "osób prawnych" in changed["przed"] and "podatników" in changed["po"]
    assert ["-", "osób prawnych."] in changed["slowa"] or any(tag == "-" for tag, _ in changed["slowa"])
    markdown = (out / "akty/DU/1992/86/roznice/1_2.md").read_text(encoding="utf-8")
    assert "~~" in markdown and "art. 1 ust. 1 (zmieniono)" in markdown


def test_llms_txt_says_what_the_files_are_and_links_relative_unless_given_a_base_url(settings, tmp_path):
    with Database(settings.database_url) as db:
        _two_versions(db)
        rows = [r for r in db.list_unified_texts() if r["text_id"]]
        statyczne.build(db, rows, tmp_path / "a")
        statyczne.build(db, rows, tmp_path / "b", base_url="https://example.github.io/dane/")
    relative = (tmp_path / "a" / "llms.txt").read_text(encoding="utf-8")
    absolute = (tmp_path / "b" / "llms.txt").read_text(encoding="utf-8")
    assert "(indeks/akty.json)" in relative and "(https://example.github.io/dane/indeks/akty.json)" in absolute
    assert "DU/1992/86" in relative


def test_without_versions_only_the_current_text_is_written(settings, tmp_path):
    with Database(settings.database_url) as db:
        _two_versions(db)
        rows = [r for r in db.list_unified_texts() if r["text_id"]]
        statyczne.build(db, rows, tmp_path / "x", versions=False)
    assert not (tmp_path / "x/akty/DU/1992/86/wersje").exists()
    assert json.loads((tmp_path / "x/indeks/wersje.json").read_text(encoding="utf-8"))["akty"] == {}


def test_an_act_with_no_publication_history_is_one_version(settings, tmp_path):
    with Database(settings.database_url) as db:
        store(db)
        rows = [r for r in db.list_unified_texts() if r["text_id"]]
        statyczne.build(db, rows, tmp_path / "x")
    history = json.loads((tmp_path / "x/indeks/wersje.json").read_text(encoding="utf-8"))["akty"]["DU/1992/86"]
    assert len(history) == 1 and history[0]["aktualna"] and history[0]["roznice"] is None


def test_the_licence_and_the_terms_travel_with_the_data(built):
    out, _ = built
    terms = (out / "DANE.md").read_text(encoding="utf-8")
    assert "art. 4 pkt 1" in terms and "Apache 2.0" in terms and (out / "LICENSE").is_file()
    assert json.loads((out / "schema.json").read_text(encoding="utf-8"))["schemat"] == 1


def test_the_site_is_built_from_the_files_alone_with_relative_links(built):
    out, _ = built
    pages = podglad.build(out)
    home = (out / "index.html").read_text(encoding="utf-8")
    act = (out / "akty/DU/1992/86/index.html").read_text(encoding="utf-8")
    assert pages == 4 and 'href="akty/DU/1992/86/index.html"' in home
    assert 'href="../../../../podglad.css"' in act and "wersja-1.html" in act
    assert "osób prawnych" in (out / "akty/DU/1992/86/wersja-1.html").read_text(encoding="utf-8")
    assert "<del>" in (out / "akty/DU/1992/86/roznice/1_2.html").read_text(encoding="utf-8")
    assert "<script src" not in home


def test_html_in_a_title_is_escaped_on_the_pages(built):
    out, _ = built
    path = out / "indeks" / "akty.json"
    index = json.loads(path.read_text(encoding="utf-8"))
    index["akty"][0]["tytul"] = "<script>alert(1)</script>"
    path.write_text(json.dumps(index), encoding="utf-8")
    podglad.build(out)
    assert "<script>alert(1)</script>" not in (out / "index.html").read_text(encoding="utf-8")


# ------------------------------------------------------------------------- MCP

def _call(source, *messages):
    stdin = io.StringIO("".join(json.dumps(m) + "\n" for m in messages))
    stdout = io.StringIO()
    mcp_server.serve(str(source), stdin, stdout)
    return [json.loads(l) for l in stdout.getvalue().splitlines()]


def _tool(source, name, **arguments):
    reply = _call(source, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": name, "arguments": arguments}})[0]["result"]
    return reply["content"][0]["text"], reply["isError"]


def test_the_server_lists_its_tools_and_answers_a_notification_with_nothing(built):
    out, _ = built
    replies = _call(out, {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert [r["id"] for r in replies] == [1, 2]
    assert {t["name"] for t in replies[1]["result"]["tools"]} >= {"lista_aktow", "pobierz_akt", "roznice"}


def test_a_model_finds_an_act_by_the_words_of_its_title_and_reads_one_provision(built):
    out, _ = built
    text, error = _tool(out, "lista_aktow", zapytanie="podatku dochodowym")
    assert not error and "DU/1992/86" in text and "bez mocy urzędowej" in text
    text, error = _tool(out, "pobierz_jednostke", id="DU/1992/86", cytat="art. 1 ust. 2")
    assert not error and "Zwalnia się od podatku" in text and "dochody rolnicze" in text
    assert "Art. 2" not in text


def test_a_model_reads_an_older_version_and_the_difference_to_it(built):
    out, _ = built
    old, _ = _tool(out, "pobierz_akt", id="DU/1992/86", wersja=1)
    assert "osób prawnych" in old
    diff, error = _tool(out, "roznice", id="DU/1992/86", od=1, do=2)
    assert not error and "art. 1 ust. 1" in diff
    versions, _ = _tool(out, "wersje_aktu", id="DU/1992/86")
    assert "wersja 2 (aktualna)" in versions


def test_a_phrase_is_searched_inside_one_act(built):
    out, _ = built
    text, error = _tool(out, "szukaj_w_akcie", id="DU/1992/86", fraza="HODOWLI")
    assert not error and "art. 1 ust. 2 pkt 2 lit. b" in text


def test_a_wrong_request_is_an_error_the_model_can_read_not_a_crash(built):
    out, _ = built
    text, error = _tool(out, "pobierz_akt", id="DU/2000/1")
    assert error and "Nie ma aktu" in text
    text, error = _tool(out, "roznice", id="DU/1992/86", od=1, do=3)
    assert error and "sąsiednimi" in text
    text, error = _tool(out, "pobierz_akt")
    assert error and "argument" in text
    assert _call(out, {"jsonrpc": "2.0", "id": 5, "method": "nope"})[0]["error"]["code"] == -32601


def test_the_server_does_not_read_outside_the_directory_it_was_given(built, tmp_path):
    out, _ = built
    (tmp_path / "secret.txt").write_text("x", encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        mcp_server.Source(str(out)).read("../secret.txt")
