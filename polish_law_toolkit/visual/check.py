"""The stored visual result, shaped as a check so `/kontrola` can draw it."""

from __future__ import annotations

from ..db import Database
from ..verify import CHECK_LABELS, Check
from ..words import plural
from . import MAX_OCR_MISSING_WORDS, MAX_UNREAD_INK
from .chars import confusions
from .judge import judge


#: How a finding's level and kind are said on the page and in `/kontrola`.
#: The level is a statement about the evidence - how sure the second reader
#: was - so it is named for that.  "mocne" said strength without saying of
#: what, and read as a verdict on the act.
LEVEL_LABELS = {
    "potwierdzone": "potwierdzone przez dwa czytniki",
    "mocne": "OCR pewny (≥ 85%)",
    "wskazowka": "wskazówka",
    "wyjasnione": "wyjaśnione na podstawie OCR",
    "poprawione": "poprawione ręcznie",
    "informacja": "informacja",
    "tusz": "nieodczytany tusz",
}
#: One sentence per level, for the legend on `/wizualna` and under each group
#: on the page view.
LEVEL_HELP = {
    "potwierdzone": "OCR i PDFium (drugi czytnik pliku) widzą to samo, a w bazie jest inaczej — "
                    "to wymaga uwagi.",
    "mocne": "OCR odczytał to inaczej, niż jest w bazie, i jest pewny odczytu. Może to być błąd "
             "importu albo pomyłka samego OCR — rozstrzyga człowiek, patrząc na stronę.",
    "wskazowka": "OCR odczytał to inaczej, ale to za mało na znalezisko: odczyt był niepewny "
                 "(poniżej 85%) albo to liczba, którą widzi tylko OCR, bez potwierdzenia przez "
                 "PDFium. Podpowiedź, nie znalezisko.",
    "wyjasnione": "Program uznał to za pomyłkę OCR; zatwierdza człowiek na karcie "
                  "„Wyjaśnione przez program”.",
    "poprawione": "W tym miejscu ktoś już poprawił odczyt, więc różnica jest rozstrzygnięta.",
    "informacja": "Wiersz, który ktoś postanowił pominąć.",
    "tusz": "Na stronie jest druk, którego nie objął żaden zapisany wiersz ani narysowany "
            "kształt — może to być tekst, który import zgubił.",
}

#: The filters of the visual tab: which levels each one lists, in its order.
#: "tusz" is not a level of a stored finding but of the card `visual_findings`
#: makes for a page flagged by its unread ink.
FINDING_FILTERS = {
    "przejrzenia": ("Do przejrzenia", ("potwierdzone", "mocne", "tusz")),
    "wskazowki": ("Wskazówki", ("wskazowka",)),
    "wszystkie": ("Wszystkie", ("potwierdzone", "mocne", "tusz", "wskazowka",
                                "poprawione", "informacja")),
}
#: What the page was set against, in one sentence: the question the page view
#: could not answer ("parser's reading or what is in the database?").
COMPARED_WITH = (
    "Obraz strony (odczytany OCR-em i sprawdzony pod kątem nieodczytanego tuszu) jest "
    "zestawiany z wierszami tej strony zapisanymi w bazie przy imporcie: tekstem warstwy "
    "tekstowej pliku PDF, wiersz po wierszu, z przepisem, do którego każdy wiersz trafił, "
    "a oznaczenia przepisów — z numerem przepisu w bazie. Nie z ostatecznym brzmieniem "
    "przepisu: ręczna poprawka nie zmienia zapisanego wiersza, tylko oznacza różnicę jako "
    "rozstrzygniętą.")

#: The kinds whose `stored` is "<what the database holds> — <the line>": a
#: marker's number, or the number a figure was found in.
_STORED_PAIR = ("marker_mismatch", "number_differs")
KIND_LABELS = {
    "word_missing": "brak słowa",
    "number_missing": "brak liczby",
    "number_differs": "inna liczba",
    "unrecorded_text": "tekst poza jednostkami",
    "skipped_text": "pominięty wiersz",
    "outside_lines": "tekst poza zapisanymi wierszami",
    "uncovered_line": "wiersz bez odpowiednika na obrazie",
    "page_unaligned": "strona nie pasuje do wierszy",
    "marker_mismatch": "inne oznaczenie przepisu",
    "marker_not_opened": "oznaczenie nieotwarte w tekście",
    "marker_unseen": "oznaczenia nieodczytane z obrazu",
    "truncated": "pominięte znaleziska",
    "unread_ink": "nieodczytany tusz",
    "ocr_misread": "słowo, które OCR odczytał inaczej niż jest w tekście",
}

#: Why the program counts an OCR word as the OCR's own misreading (`align.OCR_*`),
#: in words for the "Wyjaśnione" tab.  Each ends by saying what the explanation
#: rests on, because it rests on the OCR alone: nothing in the file confirms it.
OCR_WHY = {
    "cyfra_jako_litera": "OCR pomylił cyfrę z literą (np. „1b” przeczytał jako „lb”). W zapisanym "
                         "tekście stoi cyfra, a ten wiersz OCR poza tym zgadza się z tekstem. "
                         "To wyjaśnienie opiera się tylko na odczycie z obrazu.",
    "slowa_razem": "OCR nie zauważył odstępu między dwoma wyrazami (np. „a w” przeczytał jako „aw”). "
                   "Oba wyrazy stoją w zapisanym tekście obok siebie. "
                   "To wyjaśnienie opiera się tylko na odczycie z obrazu.",
}

#: The levels that put a page on the list for a person to look at.  A hint, a
#: decision already made and a note do not: they are on the page for whoever
#: opens it.
FLAGGING = ("potwierdzone", "mocne")


def strong_findings(page: dict) -> list[dict]:
    return [f for f in page.get("findings") or [] if f["level"] in FLAGGING]


def flagged(page: dict) -> bool:
    """Whether a stored page is one a person should look at.

    A single blob is enough however little ink it holds: the share is a
    measure of how bad a page is, the blob is what makes it a finding.

    A page compared line by line is flagged by ink or by a strong finding and
    by nothing else; the page-wide word and number lists it also stores are no
    longer what decides.  A page compared as a whole (`strona`), and a row
    written before lines were compared at all, keep the older rule.
    """
    ink = bool(page["blobs"]) and page["ink_ratio"] > MAX_UNREAD_INK
    if page.get("ocr_method") == "wiersze":
        return ink or bool(strong_findings(page))
    return (ink or bool(page["numbers_missing"])
            or len(page["ocr_missing"]) > MAX_OCR_MISSING_WORDS)


def _what(finding: dict) -> str:
    """The thing a finding is about, in a few words."""
    kind = finding["kind"]
    if kind in ("word_missing", "number_missing", "number_differs") and finding["words"]:
        return f"„{finding['words'][0]}”"
    text = finding["ocr"] if kind in ("unrecorded_text", "outside_lines")         else finding["stored"]
    return f"„{text[:36]}”" if text else ""


def _where(db: Database, unit_ids: set[int]) -> dict[int, str]:
    """`unit id -> citation`, for the units some findings name."""
    return {uid: citation for uid, (citation, _path) in _units(db, unit_ids).items()}


def _units(db: Database, unit_ids: set[int]) -> dict[int, tuple[str, str]]:
    """`unit id -> (citation, path)`, for the units some findings name."""
    if not unit_ids:
        return {}
    marks = ", ".join(["%s"] * len(unit_ids))
    return {row[0]: (row[1], row[2]) for row in db.conn.execute(
        f"SELECT id, citation, path FROM units WHERE id IN ({marks})", sorted(unit_ids))
        if row[1]}


def split_stored(finding: dict) -> tuple[str | None, str]:
    """`(what the database holds, the stored line)` of one finding.

    A marker's finding stores "13 — 13) ubezpieczycielu…": the number of the
    provision in the database, then the line it was read from.  Printed as one
    string beside "OCR: 3" nobody could tell which side was which.
    """
    stored = finding.get("stored") or ""
    if finding["kind"] in _STORED_PAIR and " — " in stored:
        value, line = stored.split(" — ", 1)
        return value, line
    return None, stored


def _finding_items(page: dict, citations: dict[int, str]) -> str:
    said = []
    for f in strong_findings(page)[:6]:
        where = citations.get(f["unit_id"])
        said.append(f"{LEVEL_LABELS[f['level']]}: {KIND_LABELS.get(f['kind'], f['kind'])} "
                    f"{_what(f)}".rstrip() + (f" ({where})" if where else ""))
    more = len(strong_findings(page)) - len(said)
    return "; ".join(said) + (f"; …i {more} więcej" if more > 0 else "")


def voted_pages(db: Database, text_id: int) -> list[dict]:
    """The stored pages, with findings PDFium agrees with raised (`vote`).

    Applied on every read rather than stored: the differences it reads are
    rewritten by each verification.
    """
    from .vote import vote

    pages = db.get_page_visual(text_id)
    if not any(p["findings"] for p in pages):
        return pages
    return vote(pages, db.diffs_on_pages(text_id, ("pdf_only", "program_only")))


def ocr_explained(db: Database, text_id: int) -> list[dict]:
    """What the program explained away on the OCR's word alone, for a person to look at.

    The "Wyjaśnione" tab's counterpart for the second reader (K18.1, Z8): a word
    OCR read that the text lacks, which the program takes for the OCR's own
    misreading.  The explanation is the program's judgement of a reader that
    makes mistakes of its own, so it is never left unseen - and never settles
    anything by itself: `ocr_explained_fingerprint` is what a person's approval
    is keyed to, and the stored text is not touched either way.
    """
    pages = db.get_page_visual(text_id)
    wanted = {f["unit_id"] for p in pages for f in p.get("findings") or []
              if f["level"] == "wyjasnione" and f["unit_id"]}
    citations = _where(db, wanted)
    out = []
    for page in pages:
        for f in page.get("findings") or []:
            if f["level"] != "wyjasnione":
                continue
            out.append({"page": page["page"], "kind": f["kind"], "why": f.get("why") or "",
                        "words": f["words"], "ocr": f["ocr"], "stored": f["stored"],
                        "citation": citations.get(f["unit_id"]),
                        "reason": OCR_WHY.get(f.get("why") or "", "")})
    return out


def ocr_explained_fingerprint(items: list[dict]) -> str:
    """What one approval of the whole list is keyed to: change the list, lose the approval."""
    import hashlib

    lines = sorted(f"{i['page']}|{i['why']}|{','.join(i['words'])}|{i['ocr']}|{i['stored']}"
                   for i in items)
    return "ocr-wyjasnione:" + hashlib.sha256("\n".join(lines).encode()).hexdigest()[:32]


def ocr_attention(db: Database, act_id: int, text_id: int) -> int:
    """What the OCR tab asks of a person on one version, as the number its badge shows.

    The pages `review_pages` lists, plus one for the OCR's explanations when
    nobody has approved exactly that list yet.  Counted without the rest of
    `review_pages` (units, confusions): the navigation asks on every page.
    """
    pages = voted_pages(db, text_id)
    count = sum(1 for page in pages if flagged(page))
    explained = [f for page in pages for f in page.get("findings") or []
                 if f["level"] == "wyjasnione"]
    if explained:
        items = ocr_explained(db, text_id)
        if db.approved_checks(act_id).get(ocr_explained_fingerprint(items)) is None:
            count += 1
    return count


def review_pages(db: Database, text_id: int) -> dict | None:
    """What the visual check found on one version, page by page, as data.

    `None` where nobody looked.  The same reading `visual_check` turns into
    sentences for `/kontrola`; `/wizualna` draws it as a table - a page, and
    under it each finding with the provision it is about, what the OCR saw and
    what the database holds - because a list of glued sentences ("strona 16 —
    mocne: inne oznaczenie przepisu „13 — 13) …”") could not be read.
    """
    pages = voted_pages(db, text_id)
    if not pages:
        return None
    units = _units(db, {f["unit_id"] for p in pages for f in strong_findings(p)
                        if f["unit_id"]})
    flagged_pages = []
    for page in pages:
        if not flagged(page):
            continue
        by_lines = page.get("ocr_method") == "wiersze"
        ink = (bool(page["blobs"]) and page["ink_ratio"] > MAX_UNREAD_INK if by_lines
               else bool(page["blobs"]))
        findings, legacy = [], []
        if by_lines:
            for f in strong_findings(page):
                value, line = split_stored(f)
                citation, path = units.get(f["unit_id"], (None, None))
                findings.append({**f, "citation": citation, "path": path,
                                 "stored_value": value, "stored_line": line,
                                 "level_label": LEVEL_LABELS[f["level"]],
                                 "kind_label": KIND_LABELS.get(f["kind"], f["kind"])})
        else:
            if page["numbers_missing"]:
                legacy.append("liczby widoczne na stronie, a nieobecne w tekście: "
                              + ", ".join(page["numbers_missing"][:8]))
            if page["ocr_missing"]:
                legacy.append(f"{plural(len(page['ocr_missing']), 'słowo', 'słowa', 'słów')} "
                              "z obrazu bez odpowiednika w tekście")
        flagged_pages.append({"page": page["page"], "by_lines": by_lines,
                              "ink_ratio": page["ink_ratio"] if ink else None,
                              "blobs": len(page["blobs"]) if ink else 0,
                              "findings": findings, "legacy": legacy, "raw": page})
    # Which reader is wrong about a character (K15.1): the OCR reads the picture,
    # so it is the judge where PDFium shares the importer's decoding or has no
    # reading at all - but the OCR alone is one reader against one, and only a
    # second one agreeing (PDFium's own `encoding_error`) makes it a finding.
    verdicts = judge(confusions(pages), db.diffs_on_pages(text_id, ("encoding_error",)))

    def count(level: str) -> int:
        return sum(1 for p in pages for f in p.get("findings") or [] if f["level"] == level)

    waiting = sum(1 for page in pages if page["ocr_status"] == "w_kolejce")
    orphaned = False
    if waiting:
        act = db.get_act_by_id(db.get_text(text_id)["act_id"])
        # A restart takes the queue with it, and so does a command run with
        # `--bez-ocr`: the pages stay marked, with nobody left to read them.
        orphaned = act is not None and not db.visual_run_waiting(act["id"])
    return {
        "pages": flagged_pages, "verdicts": verdicts, "seen": len(pages),
        "hints": count("wskazowka"), "decided": count("poprawione"),
        "explained": count("wyjasnione"),
        # Two readers agreeing against the importer (K18.1).
        "confirmed": count("potwierdzone") + sum(1 for v in verdicts if v.confirmed),
        "waiting": waiting, "orphaned": orphaned,
        "unavailable": sum(1 for page in pages if page["ocr_status"] == "niedostepny"),
        "failed": sum(1 for page in pages if page["ocr_status"] == "blad"),
        "skipped": sum(1 for page in pages if page["ocr_status"] == "pominieto"),
        "version": pages[0]["visual_version"],
    }


def visual_findings(db: Database, text_id: int) -> list[dict] | None:
    """Every finding of one version, each with its page, for the cards of `/wizualna`.

    `None` where nobody looked.  A page flagged by unread ink alone gets a card
    of its own (`kind` "unread_ink", level "tusz") with the ink's box, so a
    page on the list is never without a card.  The OCR's own misreadings
    ("wyjaśnione") are left out: they have their tab among the differences,
    and the cap marker (`truncated`) is not a finding.
    """
    pages = voted_pages(db, text_id)
    if not pages:
        return None
    out = []
    for page in pages:
        found = [{**f, "page": page["page"]} for f in page.get("findings") or []
                 if f["level"] != "wyjasnione" and f["kind"] != "truncated"]
        ink = bool(page["blobs"]) and page["ink_ratio"] > MAX_UNREAD_INK
        if ink:
            blobs = page["blobs"]
            out.append({"kind": "unread_ink", "level": "tusz", "page": page["page"],
                        "ordinal": None, "unit_id": None, "ocr": "", "stored": "",
                        "words": [], "confidence": None,
                        "box": [min(b["x0"] for b in blobs), min(b["top"] for b in blobs),
                                max(b["x1"] for b in blobs), max(b["bottom"] for b in blobs)],
                        "ink_ratio": page["ink_ratio"], "blobs": len(blobs)})
        out += found
    return out


def _confusion_sentence(v) -> str:
    c = v.confusion
    # An element of the act, not of a page: the pattern only shows over all
    # of them.  Said without a link (`_kontrole.html` links `strona N` ones).
    said = (f"znaki — „{c.stored}” w tekście, na obrazie „{c.seen}” "
            f"({c.times} z {c.of}, {plural(c.pages, 'strona', 'strony', 'stron')}): "
            "dekodowanie fontu")
    return said + ("; PDFium i OCR czytają „" + c.seen + "”, importer zapisał „"
                   + c.stored + "” — potwierdzone przez dwa czytniki"
                   if v.confirmed else
                   "; czyta tak tylko OCR, PDFium tego nie potwierdza (brak odczytu "
                   "albo czyta tak samo jak importer) — wskazówka, nie rozstrzygnięcie")


def visual_check(db: Database, text_id: int) -> Check | None:
    """What looking at the page's pixels found, or `None` where nobody looked.

    `None` for every derived version and for every act imported before this
    existed: not an inapplicable check, which would read as "we tried and could
    not".  `soft`, so it moves no badge, queue or verdict - the ink may be a
    stamp or a signature the parser was right to leave out, and the OCR is a
    second reader with faults of its own.  BETA in its caption for the same
    reason.

    `detail` is the state in one line.  The findings themselves are drawn on
    `/wizualna` from `review_pages`; `items` keeps them as sentences for the
    export and the act page, one per page.
    """
    found = review_pages(db, text_id)
    if found is None:
        return None
    items: list[str] = []
    for page in found["pages"]:
        parts = []
        if page["ink_ratio"] is not None:
            parts.append(f"nieodczytany tusz {page['ink_ratio']:.1%} "
                         f"({plural(page['blobs'], 'plama', 'plamy', 'plam')})")
        if page["by_lines"]:
            parts.append(_finding_items(page["raw"], {f["unit_id"]: f["citation"]
                                                      for f in page["findings"] if f["citation"]}))
        parts += page["legacy"]
        items.append(f"strona {page['page']} — " + "; ".join(p for p in parts if p))
    items += [_confusion_sentence(v) for v in found["verdicts"]]

    detail = f"{plural(found['seen'], 'strona', 'strony', 'stron')} obejrzanych"
    detail += (f", do przejrzenia: {len(items)}" if items else
               ", na razie bez uwag" if found["waiting"] else ", bez uwag")
    if found["hints"]:
        detail += f"; wskazówek: {found['hints']}"
    if found["decided"]:
        detail += f"; poprawionych ręcznie: {found['decided']}"
    if found["unavailable"]:
        detail += "; OCR niedostępny (nie sprawdzono słów ani liczb)"
    elif found["skipped"] == found["seen"]:
        detail += "; słów i liczb z OCR nie sprawdzano"
    elif found["skipped"]:
        detail += f"; OCR pominięto na {plural(found['skipped'], 'stronie', 'stronach', 'stronach')}"
    if found["failed"]:
        detail += f"; OCR zawiódł na {plural(found['failed'], 'stronie', 'stronach', 'stronach')}"
    if found["waiting"]:
        detail += f"; OCR w kolejce ({plural(found['waiting'], 'strona', 'strony', 'stron')})"
        if found["orphaned"]:
            detail += ", ale żadne zadanie go nie czeka"
    if found["explained"]:
        detail += f"; wyjaśnione na podstawie samego OCR: {found['explained']}"
    # Two readers agreeing against the importer (K18.1): PDFium and the OCR both read
    # something the stored text lacks.  That is no longer one reader's misreading,
    # so the check stops being soft for it and counts as a finding that needs a
    # person - who is still the only one who can settle it.  A finding of the OCR
    # alone stays soft, as before.
    confirmed = found["confirmed"]
    if confirmed:
        detail += (f"; potwierdzone przez dwa czytniki (PDFium i OCR): {confirmed} — "
                   "to wymaga uwagi")
    return Check(
        # Not passed while pages wait: a check that has not looked at everything
        # must not read as one that found nothing (`audit_check` does the same).
        name="visual", label=CHECK_LABELS["visual"],
        passed=not items and not found["waiting"],
        detail=detail, value=float(len(items)), items=items, soft=not confirmed,
    )
