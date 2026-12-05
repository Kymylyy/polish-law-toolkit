"""Static files for a model or a static site: no server, nothing to ask, only files to read.

`writer.py` writes the archive for one machine: a directory per act, named by
the act's address with the slashes made dashes.  This module writes the layout a
repository or a static host serves, where a reader (a person, or a language
model with a URL and no database) starts at a short file and walks down:

    llms.txt                           what this is and where things are, in a few lines
    DANE.md, LICENSE, schema.json      the terms and the meaning of the keys
    indeks/akty.json                   every act, one summary each, with the paths of its files
    indeks/akty-<rok>.json             the same split by year, for a reader that wants less
    indeks/wersje.json                 every act's versions, with dates and the paths of their files
    akty/<publikator>/<rok>/<poz>/
        akt.md, akt.json, jednostki.jsonl     the text in use now
        wersje/<n>.md, <n>.jsonl              an earlier text the source has served
        roznice/<od>_<do>.json, .md           what changed between two neighbouring versions

The act's own files are exactly those of `writer.py` (`build_act`, `markdown`,
`records`), so the archive and the static layout cannot tell two stories.  What
is new is the version history and the indexes.

A "version" here is a text ujednolicony the source (the Sejm's ELI service) has
published, in the order the program first saw it: the public tree
rebuilds no past wording from other acts.  A difference is therefore between two
published texts, not a legal statement of what changed the law.  Every file says so (`DISCLAIMER`).

Nothing is written outside `out_dir`, and nothing here talks to the network or
the source: it reads what the database already holds.
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

from polish_law_toolkit.modules.eksport import markdown, records, writer

#: Said in the index and in `llms.txt`; a file that travels alone says it itself.
DISCLAIMER = writer.DISCLAIMER + (
    " Wersje to kolejne teksty ujednolicone opublikowane przez źródło, w kolejności, w jakiej program "
    "je zobaczył; różnice liczone są między sąsiednimi tekstami i nie są wykładnią prawa.")

#: Above this many acts the one-file index of every act is still written (a program
#: wants it) but `llms.txt` stops listing acts by name and points to the index.
LLMS_LISTED_ACTS = 40

SCHEMA_DOC = {
    "schemat": records.SCHEMA_VERSION,
    "opis": ("Klucze są polskie i ASCII. Zmiana nazwy albo znaczenia klucza podnosi `schemat`; "
             "dodanie klucza go nie zmienia."),
    "akt.json": {
        "id": "adres ELI aktu, np. DU/1992/86", "adres": "adres publikacyjny, np. Dz.U. 1992 nr 21 poz. 86",
        "tytul": "tytuł", "status": "status w źródle", "w_mocy": "czy akt obowiązuje (wg źródła)",
        "stan_na": "adnotacja tekstu ujednoliconego: na jakiej podstawie opracowano",
        "tekst": "plik, adres źródłowy, skrót sha256, liczba stron i jednostek odczytanego tekstu",
        "przypisy": "przypisy z numerem", "noty_na_marginesie": "noty o zmianach z marginesu druku",
        "uwaga": "ograniczenia tekstu",
    },
    "jednostki.jsonl": {
        "id": "identyfikator jednostki, np. DU/1992/86#art_1/ust_2", "rodzic": "id jednostki nadrzędnej",
        "typ": "article, paragraph, point, letter, ...", "cytat": "pełny cytat, np. art. 1 ust. 2",
        "tekst": "słowa jednostki razem", "brzmienie": "obowiazujace | traci_moc | wejdzie_w_zycie",
        "zmiana": "wiersz o zmianie z noty na marginesie, jeśli jest", "kolejnosc": "miejsce w czytaniu",
    },
    "roznice": {
        "od, do": "wersje porównywane (numer, daty)", "podsumowanie": "liczby jednostek dodanych, usuniętych, zmienionych",
        "zmiany": "lista: rodzaj (dodano | usunieto | zmieniono), cytat, przed, po, slowa (zmiana na poziomie słów)",
    },
}


def act_dir(act) -> str:
    """Where an act lives under `akty/`: `DU/1992/86` stays three levels, so a host lists a year's acts."""
    return f"akty/{act['publisher']}/{act['year']}/{act['position']}"


# -------------------------------------------------------------------- versions

def versions_of(db, act, current) -> list[dict]:
    """The act's published texts oldest first, each with the stored text it was read into.

    A publication that was downloaded but never read has no text and is left out:
    there is nothing to show of it.  The text in use is marked, and when it is not
    among the publications (an act read before the history existed) it is the last version.
    """
    found = []
    for pub in db.unified_publications(act["id"]):
        if pub["text_id"] is None:
            continue
        found.append({
            "text_id": pub["text_id"], "od": pub["first_seen_at"], "do": pub["last_seen_at"],
            "sha256": pub["sha256"], "zrodlo": pub["source_url"],
            "data_zmiany_w_zrodle": pub["eli_change_date"],
            "daty_szacowane": bool(pub["seen_estimated"]),
        })
    if not any(v["text_id"] == current["id"] for v in found):
        found.append({"text_id": current["id"], "od": None, "do": None, "sha256": current["sha256"],
                      "zrodlo": current["source_url"], "data_zmiany_w_zrodle": None, "daty_szacowane": True})
    for number, version in enumerate(found, start=1):
        version["wersja"] = number
        version["aktualna"] = version["text_id"] == current["id"]
    return found


# ----------------------------------------------------------------- differences

def _runs(left: str, right: str) -> list[list]:
    """Word-level steps between two wordings: `[["=", words], ["-", words], ["+", words]]`."""
    import re

    a, b = re.findall(r"\s+|\S+", left or ""), re.findall(r"\s+|\S+", right or "")
    steps = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            steps.append(["=", "".join(a[i1:i2])])
        else:
            if i2 > i1:
                steps.append(["-", "".join(a[i1:i2])])
            if j2 > j1:
                steps.append(["+", "".join(a[j1:j2])])
    return steps


def differences(before: list[dict], after: list[dict]) -> dict:
    """What changed between the provisions of two texts, matched by the identifier of the provision.

    The identifier is made of the path in the act (`art_4-1/ust_2`), so a provision
    keeps it from one text to the next; a provision the publisher renumbered shows
    as one removed and one added, which is what happened to its address.
    """
    old = {r["id"]: r for r in before}
    new = {r["id"]: r for r in after}
    changes = []
    for ident, row in new.items():
        if ident not in old:
            changes.append({"rodzaj": "dodano", "id": ident, "cytat": row["cytat"], "przed": None,
                            "po": row["tekst"], "slowa": None})
        elif old[ident]["tekst"] != row["tekst"]:
            changes.append({"rodzaj": "zmieniono", "id": ident, "cytat": row["cytat"],
                            "przed": old[ident]["tekst"], "po": row["tekst"],
                            "slowa": _runs(old[ident]["tekst"], row["tekst"])})
    for ident, row in old.items():
        if ident not in new:
            changes.append({"rodzaj": "usunieto", "id": ident, "cytat": row["cytat"], "przed": row["tekst"],
                            "po": None, "slowa": None})
    order = {ident: row["kolejnosc"] for ident, row in new.items()}
    order |= {ident: row["kolejnosc"] for ident, row in old.items() if ident not in order}
    changes.sort(key=lambda c: order[c["id"]])
    counts = {kind: sum(1 for c in changes if c["rodzaj"] == kind) for kind in ("dodano", "usunieto", "zmieniono")}
    return {"podsumowanie": counts, "zmiany": changes}


def render_differences(document: dict) -> str:
    """The difference as Markdown: what was added, removed and reworded, one line each."""
    od, do = document["od"], document["do"]
    counts = document["podsumowanie"]
    lines = [f"# Różnice w: {document['tytul']}", "",
             f"Wersja {od['wersja']} → wersja {do['wersja']}. "
             f"Dodano {counts['dodano']}, usunięto {counts['usunieto']}, zmieniono {counts['zmieniono']} jednostek.",
             "", f"> {DISCLAIMER}", ""]
    for change in document["zmiany"]:
        head = f"## {change['cytat'] or change['id']} ({change['rodzaj']})"
        lines += [head, ""]
        if change["rodzaj"] == "zmieniono":
            lines += [_marked(change["slowa"]), ""]
        elif change["rodzaj"] == "dodano":
            lines += [f"**{change['po']}**", ""]
        else:
            lines += [f"~~{change['przed']}~~", ""]
    return "\n".join(lines).rstrip() + "\n"


def _marked(steps) -> str:
    """Word steps as Markdown: removed words struck through, added words in bold."""
    out = []
    for tag, words in steps:
        if tag == "=":
            out.append(words)
        elif words.strip():
            out.append(("~~" if tag == "-" else "**") + words.strip() + ("~~" if tag == "-" else "**")
                       + (" " if words.endswith(" ") else ""))
    return "".join(out)


# ----------------------------------------------------------------------- write

def _dump(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def _text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8", newline="\n")


def write_act(db, act, current, out_dir: Path, *, versions: bool = True) -> tuple[dict, list[dict]]:
    """Write one act's files under `out_dir`; answer its index entry and its version list."""
    folder = act_dir(act)
    base = out_dir / folder
    document, rows = writer.build_act(db, act, current)
    _dump(base / "akt.json", document)
    _text(base / "akt.md", markdown.render(document, rows))
    _text(base / "jednostki.jsonl", writer.jsonl(rows))

    listed: list[dict] = []
    if versions:
        previous = None
        for version in versions_of(db, act, current):
            if version["aktualna"]:
                this_rows, this_doc, md_path, jsonl_path = rows, document, "akt.md", "jednostki.jsonl"
            else:
                text = db.get_text(version["text_id"])
                this_doc, this_rows = writer.build_act(db, act, text)
                md_path, jsonl_path = f"wersje/{version['wersja']}.md", f"wersje/{version['wersja']}.jsonl"
                _text(base / md_path, markdown.render(this_doc, this_rows))
                _text(base / jsonl_path, writer.jsonl(this_rows))
            entry = {key: version[key] for key in
                     ("wersja", "aktualna", "od", "do", "sha256", "zrodlo", "data_zmiany_w_zrodle", "daty_szacowane")}
            entry |= {"stan_na": this_doc["stan_na"], "jednostek": len(this_rows),
                      "md": f"{folder}/{md_path}", "jsonl": f"{folder}/{jsonl_path}", "roznice": None}
            if previous is not None:
                name = f"roznice/{previous[0]['wersja']}_{version['wersja']}"
                diff = {"schemat": records.SCHEMA_VERSION, "id": act["eli"], "tytul": act["title"],
                        "od": {k: previous[0][k] for k in ("wersja", "od", "do", "sha256")},
                        "do": {k: entry[k] for k in ("wersja", "od", "do", "sha256")},
                        "uwaga": DISCLAIMER} | differences(previous[1], this_rows)
                _dump(base / f"{name}.json", diff)
                _text(base / f"{name}.md", render_differences(diff))
                entry["roznice"] = f"{folder}/{name}.md"
                entry["roznice_json"] = f"{folder}/{name}.json"
            listed.append(entry)
            previous = (entry, this_rows)
    line = {
        "id": act["eli"], "adres": document["adres"], "tytul": document["tytul"], "rodzaj": document["rodzaj"],
        "status": document["status"], "w_mocy": document["w_mocy"], "rok": act["year"],
        "stan_na": document["stan_na"], "jednostek": len(rows), "sha256": current["sha256"],
        "katalog": folder, "md": f"{folder}/akt.md", "json": f"{folder}/akt.json",
        "jednostki": f"{folder}/jednostki.jsonl", "wersji": len(listed) or 1,
    }
    return line, listed


def llms_txt(entries: list[dict], base_url: str = "") -> str:
    """The short file a model reads first.  Links are relative unless `base_url` is given."""
    root = base_url.rstrip("/") + "/" if base_url else ""
    lines = [
        "# Polskie ustawy: teksty ujednolicone / Polish statutes: consolidated texts", "",
        "> Teksty ujednolicone polskich aktów prawnych odczytane z plików PDF Sejmu (API ELI), "
        "z podziałem na jednostki redakcyjne, wersjami i różnicami między nimi. "
        "Consolidated texts of Polish legal acts read from the Sejm's PDFs, split into provisions, "
        "with versions and differences between them.", "",
        f"> {DISCLAIMER}", "",
        "## Jak czytać / How to read", "",
        f"- [Indeks aktów]({root}indeks/akty.json): JSON, każdy akt z ścieżkami swoich plików.",
        f"- [Indeks wersji]({root}indeks/wersje.json): JSON, wersje każdego aktu i różnice między nimi.",
        f"- [Opis kluczy]({root}schema.json) i [warunki użycia]({root}DANE.md).",
        "- Akt: `akty/<publikator>/<rok>/<poz>/akt.md` (do czytania), `jednostki.jsonl` (jedna jednostka w linii), "
        "`akt.json` (metadane).",
        "- Wersje: `wersje/<n>.md`; różnice: `roznice/<od>_<do>.md`.",
        "- Adres aktu to jego ELI, np. `DU/1992/86` leży w `akty/DU/1992/86/`.", "",
    ]
    if entries:
        lines += ["## Akty / Acts", ""]
        for entry in entries[:LLMS_LISTED_ACTS]:
            lines.append(f"- [{entry['adres']}: {entry['tytul']}]({root}{entry['md']})")
        if len(entries) > LLMS_LISTED_ACTS:
            lines.append(f"- … i {len(entries) - LLMS_LISTED_ACTS} kolejnych w indeksie.")
        lines.append("")
    return "\n".join(lines)


def data_terms(license_text_present: bool) -> str:
    return "\n".join([
        "# Dane: warunki użycia", "",
        "Ten katalog został wygenerowany programem polish-law-toolkit z tekstów ujednoliconych "
        "udostępnianych przez Sejm (api.sejm.gov.pl).", "",
        "* **Treść aktów prawnych.** Akty normatywne nie są przedmiotem prawa autorskiego "
        "(art. 4 pkt 1 ustawy o prawie autorskim i prawach pokrewnych). Wiążący jest tekst ogłoszony "
        "w dzienniku urzędowym; te pliki go nie zastępują.",
        "* **Układ, znaczniki zmian, indeksy, różnice.** Opracowanie programu, udostępnione na licencji "
        "Apache 2.0" + (" (plik LICENSE)." if license_text_present else "."),
        "* **Błędy.** Tekst powstał z automatycznego odczytu plików PDF i może zawierać błędy; "
        "porównaj z dziennikiem urzędowym, zanim na nim zaczniesz polegać.", ""])


def build(db, acts, out_dir: Path, *, versions: bool = True, base_url: str = "",
          progress=None) -> dict:
    """Write the layout for `acts` (rows of `list_unified_texts`) and the indexes over them; answer a summary.

    An act that fails is named and does not stop the rest, as in `writer.export_all`.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    entries, history, failed = [], {}, []
    for index, row in enumerate(acts, start=1):
        if progress:
            progress(index, len(acts), row["display_address"])
        act = db.get_act(row["eli"])
        current = db.unified_text(act["id"]) if act else None
        if current is None:
            failed.append(f"{row['eli']}: brak tekstu ujednoliconego")
            continue
        try:
            line, listed = write_act(db, act, current, out_dir, versions=versions)
        except Exception as exc:                          # noqa: BLE001 - one act must not stop the rest
            db.conn.rollback()
            failed.append(f"{row['eli']}: {type(exc).__name__}: {exc}")
            continue
        entries.append(line)
        if listed:
            history[act["eli"]] = listed
    entries.sort(key=lambda e: (-e["rok"], e["id"]))
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    head = {"schemat": records.SCHEMA_VERSION, "wygenerowano": stamp, "uwaga": DISCLAIMER}
    _dump(out_dir / "indeks" / "akty.json", head | {"akty": entries})
    for year in sorted({e["rok"] for e in entries}):
        _dump(out_dir / "indeks" / f"akty-{year}.json", head | {"akty": [e for e in entries if e["rok"] == year]})
    _dump(out_dir / "indeks" / "wersje.json", head | {"akty": history})
    _text(out_dir / "llms.txt", llms_txt(entries, base_url))
    _dump(out_dir / "schema.json", SCHEMA_DOC)
    licence = Path(__file__).with_name("LICENSE")
    if licence.is_file():
        shutil.copyfile(licence, out_dir / "LICENSE")
    _text(out_dir / "DANE.md", data_terms(licence.is_file()))
    return {"akty": entries, "nieudane": failed, "wygenerowano": stamp}
