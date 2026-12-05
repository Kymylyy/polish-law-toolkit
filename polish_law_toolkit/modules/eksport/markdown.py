"""One act as Markdown: what a model is handed to read, not what a program parses.

Built from the records (`records.unit_records`) so that the two files of an act
cannot disagree.  Systematisation units and annexes become headings, an article
a bold lead-in paragraph, and everything under it a nested list, so the
hierarchy survives in the indentation even where a tool ignores the headings.

A change of wording is marked as `plain.html` of the single-act export marks it:
the words keep their brackets as the act prints them, the wording that stops
applying is struck through (`~~[stare]~~`) and the one that starts to is bold
(`**<nowe>**`), and a provision with a pending change gets one line in italics
before it.  A model that has never met the convention still reads the brackets.
"""

from __future__ import annotations

from polish_law_toolkit.margin import inline_spans
from polish_law_toolkit.parsing.markers import SYSTEMATISATION

#: Types set as headings; the rest is a paragraph or a list item.
_HEADINGS = (*SYSTEMATISATION, "annex")


#: Opens every exported act: a Markdown file travels without the pages that state the
#: limits of the text, so it has to say them itself.  It says "by the program", not
#: "by AI": the PDF is read by a deterministic parser (plus OCR for scans), and no
#: language model touches the text unless an optional routine does, which this
#: file cannot tell.
NOTICE = (
    "> **Uwaga.** Ten plik został wyeksportowany programem "
    "[polish-law-toolkit]({url}). Treść została przygotowana automatycznie "
    "automatycznie przez program z pliku PDF (tam, gdzie to skan, z rozpoznawaniem "
    "tekstu OCR) i może zawierać błędy. "
    "Tekst źródłowy: [{source}]({source})."
)
REPOSITORY_URL = "https://github.com/MikolajKondej/polish-law-toolkit"


def _source(act: dict) -> str:
    """The text as the publisher holds it, else the act's page in the ELI API."""
    return (act.get("tekst") or {}).get("zrodlo") or f"https://api.sejm.gov.pl/eli/acts/{act['id']}"


def _mark(value: str, wording: str, words: bool) -> str:
    spans = inline_spans(value) if words else []
    if spans:
        pieces, at = [], 0
        for start, end, status, _inner in spans:
            pieces.append(value[at:start])
            pieces.append(("~~" if status == "traci_moc" else "**")
                          + value[start:end]
                          + ("~~" if status == "traci_moc" else "**"))
            at = end
        pieces.append(value[at:])
        return "".join(pieces)
    if wording == "traci_moc":
        return f"~~{value}~~"
    if wording == "wejdzie_w_zycie":
        return f"**{value}**"
    return value


def _body(record: dict) -> str:
    wording, words = record["brzmienie"], record["zmienione_slowa"]
    parts = [record["etykieta"] or ""]
    if record["naglowek"]:
        parts.append(f"**{record['naglowek']}**")
    for key in ("wprowadzenie", "tresc"):
        if record[key]:
            parts.append(_mark(record[key], wording, words))
    return " ".join(part for part in parts if part)


def render(act: dict, records: list[dict]) -> str:
    """The act as a Markdown document with a short front matter."""
    lines = ["---"]
    for key in ("id", "adres", "tytul", "status", "stan_na"):
        if act.get(key):
            lines.append(f"{key}: {_quoted(act[key])}")
    lines += ["---", "", f"# {act['tytul']}", "",
              NOTICE.format(url=REPOSITORY_URL, source=_source(act)), ""]
    article_depth = 0
    for record in records:
        kind, depth = record["typ"], record["poziom"]
        if record["zmiana"]:
            lines += [f"*{record['zmiana']}*", ""]
        if kind in _HEADINGS:
            level = min(2 + depth, 6)
            text = _body(record)
            lines += [f"{'#' * level} {text}", ""]
            continue
        if kind == "article":
            article_depth = depth
            lines += [f"**{record['etykieta']}**" + _tail(record), ""]
        elif kind == "interlude":
            lines += [f"{'  ' * max(depth - article_depth - 1, 0)}- {record['tresc'] or ''}"]
        else:
            lines += [f"{'  ' * max(depth - article_depth - 1, 0)}- {_body(record)}"]
        if record["czesc_wspolna"]:
            indent = "  " * max(depth - article_depth - 1, 0)
            lines += [f"{indent}  {_mark(record['czesc_wspolna'], record['brzmienie'], record['zmienione_slowa'])}"]
    return _tidy(lines)


def _tail(record: dict) -> str:
    parts = []
    if record["naglowek"]:
        parts.append(f"**{record['naglowek']}**")
    for key in ("wprowadzenie", "tresc"):
        if record[key]:
            parts.append(_mark(record[key], record["brzmienie"], record["zmienione_slowa"]))
    return (" " + " ".join(parts)) if parts else ""


def _quoted(value) -> str:
    text = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'


def _tidy(lines: list[str]) -> str:
    """Blank line between a list and what follows it, none doubled."""
    out: list[str] = []
    for line in lines:
        starts_block = line != "" and not line.startswith(("  ", "- "))
        if out and out[-1].lstrip().startswith("- ") and starts_block:
            out.append("")
        if line == "" and out and out[-1] == "":
            continue
        out.append(line)
    return "\n".join(out).rstrip() + "\n"
