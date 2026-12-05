"""A static reading site over the files of `statyczne.py`: what GitHub Pages (or any file host) serves.

It reads the directory `statyczne.build` wrote - the index, `akt.json`,
`jednostki.jsonl`, the version list and the differences - and writes HTML pages
beside the data.  It needs no database and no network, so the same directory
that is the data for a model is the site for a person, and a page can be checked
by opening a file.

Every link is relative, because a project site on Pages lives under
`/<repository>/`, not at the root.  There is no script except a few lines that
filter the list of acts as the reader types: the list is plain HTML first, so a
reader without scripts, a search engine and a model fetching the page all get
the same content.  Search over the text itself is deliberately not here: a
static host cannot do it, and an index of every provision would be larger than
the site's limit.
"""

from __future__ import annotations

import html
import json
from pathlib import Path

from polish_law_toolkit.margin import inline_spans
from polish_law_toolkit.parsing.markers import SYSTEMATISATION

_HEADINGS = (*SYSTEMATISATION, "annex")

CSS = """
:root { --bg:#fff; --fg:#1d2330; --muted:#5d6678; --line:#d9dde6; --accent:#1f4fbf; --old:#b3261e; --new:#146c2e; --warn:#fff4d6; }
@media (prefers-color-scheme: dark) { :root { --bg:#14171f; --fg:#e4e7ee; --muted:#9aa3b5; --line:#2c3242; --accent:#8fb0ff; --old:#ff8b82; --new:#7bd88f; --warn:#3a3217; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--fg); font:16px/1.55 system-ui, sans-serif; }
main { max-width: 52rem; margin: 0 auto; padding: 1rem 16px 4rem; }
a { color: var(--accent); }
h1 { font-size: 1.5rem; line-height: 1.25; }
.banner { background: var(--warn); border:1px solid var(--line); border-radius:6px; padding:.6rem .8rem; font-size:.9rem; }
.muted { color: var(--muted); font-size:.9rem; }
nav.top { margin-bottom: 1rem; font-size:.9rem; }
input[type=search] { width:100%; padding:.5rem; font:inherit; border:1px solid var(--line); border-radius:6px; background:var(--bg); color:var(--fg); }
table { width:100%; border-collapse: collapse; margin-top:1rem; }
td, th { text-align:left; vertical-align: top; padding:.45rem .3rem; border-bottom:1px solid var(--line); }
.unit { margin:.35rem 0; }
.art { margin-top:1.2rem; font-weight:600; }
del, .old { color: var(--old); }
ins, .new { color: var(--new); text-decoration: none; font-weight:600; }
.note { color: var(--muted); font-style: italic; font-size:.9rem; }
.change { border-top:1px solid var(--line); padding:.6rem 0; }
@media (max-width: 600px) { td.hide-narrow, th.hide-narrow { display:none; } }
"""

FILTER = """<script>
document.getElementById('q').addEventListener('input', function () {
  var q = this.value.toLowerCase();
  document.querySelectorAll('tbody tr').forEach(function (r) {
    r.hidden = q && r.textContent.toLowerCase().indexOf(q) < 0;
  });
});
</script>"""


def _e(value) -> str:
    return html.escape(str(value if value is not None else ""))


def _page(title: str, body: str, root: str, banner: str, extra: str = "") -> str:
    return (f'<!doctype html><html lang="pl"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{_e(title)}</title><link rel=\"stylesheet\" href=\"{root}podglad.css\"></head><body><main>"
            f'<nav class="top"><a href="{root}index.html">Wszystkie akty</a> · '
            f'<a href="{root}llms.txt">llms.txt</a> · <a href="{root}DANE.md">Warunki użycia</a></nav>'
            f'<p class="banner">{_e(banner)}</p>{body}</main>{extra}</body></html>')


def _marked(value: str, wording: str, words: bool) -> str:
    """The words of a provision as HTML, the wording that stops applying struck through and the new one bold."""
    value = value or ""
    spans = inline_spans(value) if words else []
    if spans:
        parts, at = [], 0
        for start, end, status, _inner in spans:
            parts.append(_e(value[at:start]))
            tag = "del" if status == "traci_moc" else "ins"
            parts.append(f"<{tag}>{_e(value[start:end])}</{tag}>")
            at = end
        parts.append(_e(value[at:]))
        return "".join(parts)
    if wording == "traci_moc":
        return f"<del>{_e(value)}</del>"
    if wording == "wejdzie_w_zycie":
        return f"<ins>{_e(value)}</ins>"
    return _e(value)


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def render_act(document: dict, rows: list[dict], versions: list[dict], root: str, folder: str,
               version: int | None = None) -> str:
    """One act's page: the provisions, who it is, the versions and the files to download."""
    out = [f"<h1>{_e(document['tytul'])}</h1>",
           f'<p class="muted">{_e(document["adres"])} · {_e(document.get("stan_na") or "")}</p>']
    # An earlier version has its own Markdown and JSONL; `akt.json` describes the current text only.
    links = ([f'<a href="wersje/{version}.md">Markdown</a>', f'<a href="wersje/{version}.jsonl">JSONL</a>']
             if version else
             ['<a href="akt.md">Markdown</a>', '<a href="jednostki.jsonl">JSONL</a>', '<a href="akt.json">JSON</a>'])
    source = (document.get("tekst") or {}).get("zrodlo")
    if source:
        links.append(f'<a href="{_e(source)}">źródło</a>')
    out.append(f'<p>Pobierz: {" · ".join(links)}</p>')
    if len(versions) > 1:
        items = []
        for v in versions:
            label = f"wersja {v['wersja']}" + (" (aktualna)" if v["aktualna"] else "")
            href = "index.html" if v["aktualna"] else f"wersja-{v['wersja']}.html"
            diff = (f' · <a href="roznice/{v["wersja"] - 1}_{v["wersja"]}.html">różnice od poprzedniej</a>'
                    if v.get("roznice") else "")
            items.append(f'<li><a href="{href}">{label}</a> <span class="muted">{_e((v["od"] or "")[:10])}</span>{diff}</li>')
        out.append("<h2>Wersje</h2><ul>" + "".join(items) + "</ul>")
    out.append(_body(rows))
    return _page(document["tytul"], "".join(out), root, document["uwaga"])


def _body(rows: list[dict]) -> str:
    out = []
    for r in rows:
        if r["zmiana"]:
            out.append(f'<p class="note">{_e(r["zmiana"])}</p>')
        anchor = _e((r["id"].split("#", 1) + [""])[1] or r["id"])
        text = " ".join(_marked(r[k], r["brzmienie"], r["zmienione_slowa"])
                        for k in ("wprowadzenie", "tresc") if r[k])
        label = _e(r["etykieta"] or "")
        head = f"<strong>{_e(r['naglowek'])}</strong> " if r["naglowek"] else ""
        if r["typ"] in _HEADINGS:
            level = min(2 + r["poziom"], 6)
            out.append(f'<h{level} id="{anchor}">{label} {head}{text}</h{level}>')
        elif r["typ"] == "article":
            out.append(f'<p class="art" id="{anchor}">{label} {head}{text}</p>')
        else:
            indent = max(r["poziom"] - 1, 0) * 1.1
            out.append(f'<p class="unit" id="{anchor}" style="margin-left:{indent:.1f}rem">{label} {head}{text}</p>')
        if r["czesc_wspolna"]:
            out.append(f'<p class="unit">{_marked(r["czesc_wspolna"], r["brzmienie"], r["zmienione_slowa"])}</p>')
    return "".join(out)


def render_differences(diff: dict, root: str) -> str:
    c = diff["podsumowanie"]
    out = [f"<h1>Różnice: {_e(diff['tytul'])}</h1>",
           f'<p>Wersja {diff["od"]["wersja"]} → wersja {diff["do"]["wersja"]}. '
           f'Dodano {c["dodano"]}, usunięto {c["usunieto"]}, zmieniono {c["zmieniono"]}.</p>']
    for ch in diff["zmiany"]:
        out.append(f'<div class="change"><strong>{_e(ch["cytat"] or ch["id"])}</strong> '
                   f'<span class="muted">({_e(ch["rodzaj"])})</span><br>')
        if ch["rodzaj"] == "zmieniono":
            for tag, words in ch["slowa"]:
                out.append(_e(words) if tag == "=" else
                           f"<del>{_e(words)}</del>" if tag == "-" else f"<ins>{_e(words)}</ins>")
        elif ch["rodzaj"] == "dodano":
            out.append(f"<ins>{_e(ch['po'])}</ins>")
        else:
            out.append(f"<del>{_e(ch['przed'])}</del>")
        out.append("</div>")
    return _page("Różnice: " + diff["tytul"], "".join(out), root, diff["uwaga"])


def render_index(entries: list[dict], banner: str) -> str:
    rows = "".join(
        f'<tr><td><a href="{_e(e["katalog"])}/index.html">{_e(e["adres"])}</a></td><td>{_e(e["tytul"])}</td>'
        f'<td class="hide-narrow">{_e(e["wersji"])}</td></tr>' for e in entries)
    body = (f"<h1>Polskie ustawy: teksty ujednolicone</h1>"
            f'<p class="muted">{len(entries)} aktów. Dane dla programów i modeli: '
            f'<a href="indeks/akty.json">indeks JSON</a>, <a href="llms.txt">llms.txt</a>.</p>'
            f'<input type="search" id="q" placeholder="Szukaj w tytułach i adresach" aria-label="Szukaj aktów">'
            f'<table><thead><tr><th>Adres</th><th>Tytuł</th><th class="hide-narrow">Wersji</th></tr></thead>'
            f"<tbody>{rows}</tbody></table>")
    return _page("Polskie ustawy", body, "", banner, FILTER)


def build(src: Path) -> int:
    """Write the HTML pages into `src` (the directory of `statyczne.build`); answer how many pages."""
    index = json.loads((src / "indeks" / "akty.json").read_text(encoding="utf-8"))
    history = json.loads((src / "indeks" / "wersje.json").read_text(encoding="utf-8"))["akty"]
    (src / "podglad.css").write_text(CSS.strip() + "\n", encoding="utf-8")
    pages = 1
    (src / "index.html").write_text(render_index(index["akty"], index["uwaga"]), encoding="utf-8")
    for entry in index["akty"]:
        folder = src / entry["katalog"]
        depth = len(Path(entry["katalog"]).parts)
        root = "../" * depth
        document = json.loads((folder / "akt.json").read_text(encoding="utf-8"))
        versions = history.get(entry["id"], [])
        (folder / "index.html").write_text(
            render_act(document, read_jsonl(folder / "jednostki.jsonl"), versions, root, entry["katalog"]),
            encoding="utf-8")
        pages += 1
        for v in versions:
            if not v["aktualna"]:
                older = dict(document, stan_na=v["stan_na"])
                (folder / f"wersja-{v['wersja']}.html").write_text(
                    render_act(older, read_jsonl(src / v["jsonl"]), versions, root, entry["katalog"],
                                version=v["wersja"]),
                    encoding="utf-8")
                pages += 1
            if v.get("roznice_json"):
                diff = json.loads((src / v["roznice_json"]).read_text(encoding="utf-8"))
                target = src / v["roznice_json"].replace(".json", ".html")
                target.write_text(render_differences(diff, root + "../"), encoding="utf-8")
                pages += 1
    return pages
