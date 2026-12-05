"""Writing the export: a directory per act and the manifest over all of them.

One act at a time, written and forgotten, so the memory a whole library takes is
the memory of its largest act (the VAT act is a few thousand provisions), not of
the library.  The files are:

    manifest.json             schema version, when, which acts, one summary line each
    akty.jsonl                the same summaries, one act to a line, for a program that streams
    <ELI>/akt.json            the act: metadata, the text it was read from, footnotes, margin notes
    <ELI>/jednostki.jsonl     the provisions, one to a line (`records.py`)
    <ELI>/tekst.md            the whole act as Markdown (`markdown.py`)
    <ELI>/tekst-pierwotny.md, tekst-jednolity-<data>.md   the act's other texts, where it holds them

`<ELI>` is the act's address with `/` made `-`, as in the single-act export.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from polish_law_toolkit.modules.eksport import markdown, records

FORMATS = ("jsonl", "md")

#: Said in every `akt.json` and the manifest: the same limit the reading pages state.
DISCLAIMER = ("Tekst ujednolicony bez mocy urzędowej; wiążący jest tekst ogłoszony w "
              "dzienniku urzędowym. Eksport powstał z odczytu pliku PDF i może zawierać błędy.")


def slug(eli: str) -> str:
    return eli.replace("/", "-")


def _dump(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _lines(path: Path, rows) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(jsonl(rows))


#: The words the export uses for the forms of an act's text, by the placement a stored
#: text was given: the tekst ujednolicony has none (`kind` unset).
FORM_NAMES = {None: "ujednolicony", "original": "pierwotny", "official": "jednolity"}


def exportable_acts(db, *, favorites_only: bool = False, refs=None) -> list:
    """The acts that hold a text in any form - ujednolicony, pierwotny, jednolity - oldest address last.

    What the export used to take from `list_unified_texts`, which names only
    the acts that have a tekst ujednolicony: an act with only its original, or
    only the texts announced in the Dziennik Ustaw, is an act with law in it
    and is exported with that.  `refs` narrows it to `(publisher, year,
    position)` triples.
    """
    where = ["EXISTS (SELECT 1 FROM act_texts t WHERE t.act_id = a.id "
             "AND ((t.text_type = 'U' AND t.kind IS NULL) OR t.kind IN ('original', 'official')))"]
    if favorites_only:
        where.append("EXISTS (SELECT 1 FROM unified_favorites f WHERE f.eli = a.eli)")
    rows = db.conn.execute(
        "SELECT a.eli, a.publisher, a.year, a.position, a.display_address FROM acts a WHERE "
        + " AND ".join(where) + " ORDER BY a.year DESC, a.position DESC").fetchall()
    if refs is not None:
        wanted = set(refs)
        rows = [r for r in rows if (r["publisher"], r["year"], r["position"]) in wanted]
    return rows


def other_texts(db, act) -> list:
    """The act's stored texts other than its tekst ujednolicony: the original, then the announced ones."""
    rows = [t for t in db.get_texts(act["id"]) if t["kind"] in ("original", "official")]
    return sorted(rows, key=lambda t: (t["kind"] != "original", t["valid_from"] or "", t["id"]))


def _stem(text) -> str:
    """The file name an other form is written under: `tekst-pierwotny`, `tekst-jednolity-<date or address>`."""
    if text["kind"] == "original":
        return "tekst-pierwotny"
    label = text["valid_from"] or (text["announcement_eli"] or str(text["id"]))
    return "tekst-jednolity-" + str(label).replace("/", "-")


def act_document(db, act, text, units_count: int) -> dict:
    """`akt.json` without the footnotes and notes: who the act is and which text this is."""
    return {
        "schemat": records.SCHEMA_VERSION,
        "id": act["eli"],
        "adres": act["display_address"],
        "tytul": act["title"],
        "rodzaj": act["act_type"],
        "status": act["status"],
        "w_mocy": act["in_force"],
        "data_ogloszenia": act["announcement_date"],
        "data_wejscia_w_zycie": act["entry_into_force"],
        "data_ostatniej_zmiany": act["change_date"],
        "stan_na": text["basis_note"],
        "tekst": {
            "rodzaj": FORM_NAMES.get(text["kind"], "ujednolicony"),
            "plik": text["file_name"],
            "zrodlo": text["source_url"],
            "sha256": text["sha256"],
            "strony": text["page_count"],
            "jednostek": units_count,
        },
        "uwaga": DISCLAIMER,
    }


def build_act(db, act, text) -> tuple[dict, list[dict]]:
    """`(akt.json, provisions)` of one stored text: what the files, the API and the page all serve."""
    notes = db.get_margin_notes(text["id"])
    rows = records.unit_records(act["eli"], db.get_units(text["id"]), notes)
    document = act_document(db, act, text, len(rows))
    document["przypisy"] = [{"numer": f["number"], "tekst": f["text"]} for f in db.get_footnotes(text["id"])]
    document["noty_na_marginesie"] = [n["text"] for n in notes]
    return document, rows


def summary(document: dict, text, count: int, katalog: str | None = None) -> dict:
    """The line of one act in the manifest and in `akty.jsonl`."""
    line = {key: document[key] for key in ("id", "adres", "tytul", "status", "stan_na")}
    return line | ({"katalog": katalog} if katalog else {}) | {"jednostek": count, "sha256": text["sha256"]}


def jsonl(rows) -> str:
    """The provisions as the text of a `.jsonl` file."""
    return "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows)


def export_act(db, act, text, out_dir: Path, formats=FORMATS) -> dict:
    """Write one act's files into `out_dir/<slug>/` and answer its manifest line.

    `text` is the act's tekst ujednolicony, or `None` for an act that has none:
    then the first other form stands in its place in `akt.json` and the
    manifest.  Every other form the act holds is written beside it as
    `tekst-pierwotny.md`, `tekst-jednolity-<data>.md` (and `.jsonl`), and listed
    under `inne_teksty` in `akt.json`.
    """
    others = other_texts(db, act)
    if text is None:
        if not others:
            raise ValueError("brak tekstu w jakiejkolwiek postaci")
        text, others = others[0], others[1:]
    target = out_dir / slug(act["eli"])
    target.mkdir(parents=True, exist_ok=True)
    document, rows = build_act(db, act, text)
    document["inne_teksty"] = []
    for other in others:
        other_doc, other_rows = build_act(db, act, other)
        stem = _stem(other)
        entry = {"rodzaj": FORM_NAMES[other["kind"]], "stan_na": other["valid_from"],
                 "obwieszczenie": other["announcement_eli"], "sha256": other["sha256"],
                 "jednostek": len(other_rows)}
        if "jsonl" in formats:
            _lines(target / f"{stem}.jsonl", other_rows)
            entry["jsonl"] = f"{stem}.jsonl"
        if "md" in formats:
            (target / f"{stem}.md").write_text(
                markdown.render(other_doc, other_rows), encoding="utf-8", newline="\n")
            entry["md"] = f"{stem}.md"
        document["inne_teksty"].append(entry)
    _dump(target / "akt.json", document)
    if "jsonl" in formats:
        _lines(target / "jednostki.jsonl", rows)
    if "md" in formats:
        (target / "tekst.md").write_text(
            markdown.render(document, rows), encoding="utf-8", newline="\n")
    return summary(document, text, len(rows), target.name)


def export_all(db, acts, out_dir: Path, formats=FORMATS, progress=None) -> dict:
    """Write every act in `acts` (rows of `list_unified_texts`) and the manifest; return it.

    An act that fails is named in the manifest and does not stop the rest.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    summaries, failed = [], []
    for index, row in enumerate(acts, start=1):
        if progress:
            progress(index, len(acts), row["display_address"])
        act = db.get_act(row["eli"])
        text = db.unified_text(act["id"]) if act else None
        if text is None and not (act and other_texts(db, act)):
            failed.append(f"{row['eli']}: brak tekstu w jakiejkolwiek postaci")
            continue
        try:
            summaries.append(export_act(db, act, text, out_dir, formats))
        except Exception as exc:                      # noqa: BLE001 - one act must not stop the rest
            db.conn.rollback()
            failed.append(f"{row['eli']}: {type(exc).__name__}: {exc}")
    manifest = {
        "schemat": records.SCHEMA_VERSION,
        "wygenerowano": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "formaty": list(formats),
        "uwaga": DISCLAIMER,
        "akty": summaries,
        **({"nieudane": failed} if failed else {}),
    }
    _dump(out_dir / "manifest.json", manifest)
    _lines(out_dir / "akty.jsonl", summaries)
    return manifest
