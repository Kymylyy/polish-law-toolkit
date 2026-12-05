"""What a margin note of a consolidated text says (N4).

Kancelaria Sejmu sets a note beside every provision about to change, in a fixed
pattern: *what* ("Nowe brzmienie", "Dodany", "Zmiany w", "Przepis uchylający"),
*which provision* ("pkt 4 w ust. 1 w art. 3"), *from when* ("wejdzie w życie
z dn. 1.03.2017 r.") and *by which act* ("(Dz. U. z 2016 r. poz. 1948)").
Stored as plain text they could only be shown; read into fields they tell
whether a bracketed wording applies on a given day, which provision the note is
about, and which act it was changed by.

A note that does not read stays `inne` and is reported, rather than being
guessed at.  A note that names its provisions but no date ("... wejdzie w życie po upływie
7 dni od dnia ogłoszenia", "§ 4 w art. 6 skreślony") is `inne` too, since a wording cannot be
dated from it, but it still says which provisions it speaks about: the reading view and the
export print it beside them as it stands, instead of "nota nieodczytana".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from .text import canonical_superscripts, superscript_indices

KINDS = ("zapowiedz_zmiany", "opracowano_na_podstawie", "ad_obecnie", "utracila_moc", "inne")

#: The change, by the word that opens the note.
_CHANGES = (
    ("nowe_brzmienie", re.compile(r"^\s*Nowe\s+brzm", re.I)),
    ("dodany", re.compile(r"^\s*Dodan", re.I)),
    ("zmiana", re.compile(r"^\s*Zmian", re.I)),
    # "Ozn. ust. 1 oraz dodane ust. 2 i 3 w art. 45ba": the paragraph that was alone becomes
    # the first of several, and only its number changes.
    ("oznaczenie", re.compile(r"^\s*Ozn(?:\.|aczeni)", re.I)),
    ("uchylenie", re.compile(r"^\s*Przepis\w*\s+uchylaj", re.I)),
    # A provision that comes in whole, with its own bracket, is announced by naming it:
    # "Art. 85c wejdzie w życie z dn. 1.01.2027 r." - no "dodany" in front, since there is
    # no wording before it to be new beside.
    ("zmiana", re.compile(r"^\s*(?:art\.|ust\.|pkt|lit\.|§)\s*\d", re.I)),
)

_UNIT = re.compile(r"(art\.|ust\.|pkt|lit\.|§)\s*([0-9]+[a-zł]*(?:\[[0-9]+[a-z]*\])?)", re.I)
#: "wejdzie / wejdą w życie", and the older "wchodzi / wchodzą w życie" the Kancelaria set
#: in the texts it consolidated before about 2013 ("... wchodzi w życie z dn. 1.01.2003 r.
#: i obowiązuje do dnia przyjęcia RP do UE"), and "skreśla się z dn. ..." of the same texts.
#: Only the opening date is read; a note that also says when the wording ends is dated by
#: its start.  The date is "z dn. 1.01.2027 r." or "z dniem 1.01.2027 r.", and its parts are
#: separated by a full stop and, in some printings, a space after it: "1.07. 2029 r." (a
#: typo of the older texts, "wchodzie w życie", is read as well).
_DATE = re.compile(r"(?:w(?:ejd(?:zie|ą)|chod(?:zi|zą|zie))\s+w\s+życie|skreśla\s+się)\s+z\s+(?:dn\.?|dniem)\s*"
                   r"(\d{1,2})\s*\.\s*(\d{1,2})\s*\.\s*(\d{4})", re.I)
#: A note that dates its change by another note: "wchodzi w życie jw." ("jak wyżej").
_AS_ABOVE = re.compile(r"w\s+życie\s+jw\.", re.I)
#: Where the head of a note ends when it carries no date: at the words that say what comes
#: of the change, or at the act it cites.
_HEAD_END = re.compile(r"\s+(?:w(?:ejd(?:zie|ą)|chod(?:zi|zą|zie))\s+w\s+życie|skreśl\w*|pominięt\w*|uchylon\w*)\b"
                       r"|\s*\(Dz\b", re.I)
#: "Dz. U. z 2026 r. poz. 846" and the older "Dz.U. z 2002 r. Nr 188, poz. 1572", whose
#: issue number is dropped: the position is unique within the year.
_DZ_U = re.compile(r"Dz\.\s*U\.?\s*z\s*(\d{4})\s*r\.\s*(?:Nr\s*\d+\s*,\s*)?poz\.\s*(\d+)", re.I)

_PREFIX = {"art.": "art.", "ust.": "ust.", "pkt": "pkt", "lit.": "lit.", "§": "§"}


@dataclass(frozen=True, slots=True)
class NoteReading:
    kind: str
    change: str = ""
    target: str = ""          # a citation as units carry it: "art. 3 ust. 1 pkt 4"
    effective_date: str = ""  # ISO, or empty
    amending_eli: str = ""    # "DU/2016/1948", or empty
    targets: tuple[str, ...] = ()  # every provision the note names, `target` first


_STEP = re.compile(r"(art\.|ust\.|pkt|lit\.|§)\s+(\S+)")
_SLUG = {"art.": "art", "ust.": "ust", "pkt": "pkt", "lit.": "lit", "§": "par"}


def target_path(target: str) -> str:
    """The address a note's target has in a stored text: `art. 3 ust. 1 pkt 4` -> `art_3/ust_1/pkt_4`.

    The same slugs `parsing.markers.slug_fragment` gives a unit, kept as a plain string
    function so a note can be tied to its provision without a parse (N4).  A paragraph
    sign is `par`, and an article restarts the chain like it does in a unit's path.
    """
    steps = [f"{_SLUG[w]}_{n.replace('[', '-').replace(']', '')}" for w, n in _STEP.findall(target or "")]
    return "/".join(steps)


#: A provision number the way a note spells it: "35ca", "1a", or with a raised index in
#: brackets - "1[1]", "479[88a]".
_NUMBER = r"[0-9]+[a-zł]*(?:\[[0-9]+[a-z]*\])?"

#: "art. 35ca-35cc" / "ust. 2-4": a provision word followed by a range, the way the
#: Kancelaria names a run of provisions in one note.
#: A hyphen, and every dash a printing may use in its place: en and em dash, figure dash
#: ("§ 1‒5" in the KSH), hyphen, non-breaking hyphen and the minus sign ("art. 294−296").
_DASH = "-–—‒‐‑−"
_RANGE = re.compile(rf"(?P<word>art\.|ust\.|pkt|lit\.|§)\s*(?P<a>{_NUMBER})\s*[{_DASH}]\s*(?P<b>{_NUMBER})(?![0-9a-zł\[])", re.I)

#: A range that follows a joining word instead of a provision word: the "5–7" of "ust. 1–3 oraz 5–7".
_BARE_RANGE = re.compile(rf"(?P<joiner>(?:,|\boraz\b|\bi\b)\s+)(?P<a>{_NUMBER})\s*[{_DASH}]\s*(?P<b>{_NUMBER})(?![0-9a-zł\[])", re.I)

#: "art. 65a 65b": two numbers of one series with nothing between them - a note that
#: printed no "i" or dash at the line break ("Dodane art. 65a" / "65b wejdą w życie", the
#: PPSA).  Read as a list, but only for the same number with letters running on, never for
#: two figures that happen to stand side by side.
_SPACED = re.compile(r"(?P<word>art\.|ust\.|pkt|lit\.|§)\s*(?P<n>[0-9]+)(?P<a>[a-zł]+)\s+(?P=n)(?P<b>[a-zł]+)(?![0-9a-zł\[])", re.I)


def _run(first: str, last: str) -> list[str] | None:
    """The numbers from `first` to `last` when they can be counted, else `None`."""
    a, b = re.fullmatch(r"([0-9]+)([a-z]*)", first), re.fullmatch(r"([0-9]+)([a-z]*)", last)
    if not a or not b:
        return None
    if a[1] == b[1] and a[2] and len(a[2]) == len(b[2]) and a[2][:-1] == b[2][:-1] and a[2][-1] < b[2][-1]:
        return [f"{a[1]}{a[2][:-1]}{chr(c)}" for c in range(ord(a[2][-1]), ord(b[2][-1]) + 1)]
    if not a[2] and not b[2] and 0 < int(b[1]) - int(a[1]) <= 50:
        return [str(n) for n in range(int(a[1]), int(b[1]) + 1)]
    return None


def _span(first: str, last: str) -> list[str]:
    """The numbers from `first` to `last`: 35ca-35cc is 35ca, 35cb, 35cc; 2-4 is 2, 3, 4.

    Only a run that can be counted is spelled out - the same number with one last
    letter running on, or plain numbers close together; of two raised indices on the
    same number ("1[1]-1[3]") the indices are what runs.  Anything else (3-3a, 5-90)
    keeps its two ends, so the note still names both of them and no more.
    """
    index = [re.fullmatch(r"([0-9]+[a-z]*)\[([0-9a-z]+)\]", number) for number in (first, last)]
    if all(index):
        run = _run(index[0][2], index[1][2]) if index[0][1] == index[1][1] else None
        return [f"{index[0][1]}[{step}]" for step in run] if run else [first, last]
    return _run(first, last) or [first, last]


def _expand_ranges(head: str) -> str:
    """A range in a note's head as the list it stands for ("art. 35ca, 35cb, 35cc"), which the list reading takes on."""
    head = _SPACED.sub(lambda m: f"{m['word']} {m['n']}{m['a']}, {m['n']}{m['b']}", head)
    head = _RANGE.sub(lambda m: f"{m['word']} {', '.join(_span(m['a'].lower(), m['b'].lower()))}", head)
    # "ust. 1–3 oraz 5–7": the second range has no provision word of its own - it takes the one
    # the list opened with, so it is spelt out as the numbers it stands for.
    return _BARE_RANGE.sub(lambda m: f"{m['joiner']}{', '.join(_span(m['a'].lower(), m['b'].lower()))}", head)


#: "§ 5a i 5b" / "pkt 1, 2 i 3": one provision word followed by a list of numbers.
_LIST = re.compile(rf"^(?P<head>.*?(?:art\.|ust\.|pkt|lit\.|§)\s*{_NUMBER})"
                   rf"(?P<more>(?:\s*(?:,|\bi\b|\boraz\b)\s*{_NUMBER})+)(?P<rest>.*)$", re.I)


def _spread_lists(segments: list[str]) -> list[str]:
    """A list of numbers after one provision word ("§ 5a i 5b w art. 138") as a segment per number."""
    out = []
    for segment in segments:
        match = _LIST.match(segment)
        if not match:
            out.append(segment)
            continue
        word = _UNIT.findall(match["head"])[-1][0]
        out.append(match["head"] + match["rest"])
        out += [f"{word} {number} {match['rest']}".strip()
                for number in re.findall(_NUMBER, match["more"])]
    return out


def _segment_targets(segments: list[str]) -> list[str]:
    """One citation per provision a note names: the segments of its head, each closed by the shared outer chain.

    "Dodany § 3a oraz nowe brzmienie § 4 w art. 138" is two segments, and the
    "w art. 138" after the last belongs to both, so the result is `art. 138 § 3a`
    and `art. 138 § 4`.
    """
    parsed = [[(w.lower(), n) for w, n in _UNIT.findall(segment)]
              for segment in _spread_lists(segments)]
    if not parsed or not parsed[-1]:
        return []
    shared = parsed[-1][1:] if len(parsed) > 1 else []
    out = []
    for index, units in enumerate(parsed):
        if not units:
            continue
        steps = list(units)
        if index < len(parsed) - 1:
            steps += [step for step in shared if step[0] not in {w for w, _ in units}]
        # The note names the innermost first; a citation reads from the article down.
        out.append(" ".join(f"{_PREFIX[w]} {n}" if w != "§" else f"§ {n}"
                            for w, n in reversed(steps)))
    return out


def note_targets(note) -> list[str]:
    """Every provision a stored note row names, read from its text.

    The row keeps only the first (`target`), so the others are read again from the
    text, which also covers rows stored before a note could name several.  Falls
    back on `target` for a note whose text does not read.
    """
    if note["kind"] not in ("zapowiedz_zmiany", "inne"):
        return []
    try:
        named = list(read_note(note["text"]).targets)
    except (KeyError, IndexError):   # a caller's row without the text: only `target` is known
        named = []
    return named or ([note["target"]] if note["target"] else [])


def target_resolver(rows):
    """`resolve(target) -> citation`: the stored provision a note's target stands for.

    A note spells an index the way the PDF prints it ("art. 87[2]") while a unit
    carries it as a raised character ("art. 87²"), so the target is spelt as a unit
    is before it is looked up, and the citation handed back is the unit's own.

    The Kancelaria names a provision as shortly as it can: "pkt 8 w art. 1a" for
    what the parser holds as `art. 1a ust. 1 pkt 8`, since the article has a
    paragraph the note leaves out.  A target that is not a citation of the text is
    therefore read as the one provision whose citation has the same article, the
    same last step and the target's steps in between, in that order.  Where two
    provisions fit ("art. 1a ust. 1 pkt 8" and "art. 1a ust. 3 pkt 8") the note
    announces a change, so only a provision printed in "< >" - or under one - can be
    the one it means; if that still leaves two, or none, the target stays as it is:
    the note would be tied to a guess.
    """
    by_id = {row["id"]: row for row in rows}
    known: dict[str, str] = {}
    pending: set[str] = set()
    for row in rows:
        citation = row["citation"]
        if not citation:
            continue
        spelt = canonical_superscripts(citation)
        known.setdefault(spelt, citation)
        unit = row
        while unit is not None:
            if unit["bracket"] == "wejdzie_w_zycie":
                pending.add(spelt)
                break
            unit = by_id.get(unit["parent_id"])
    by_ends: dict = {}
    for spelt in known:
        steps = _STEP.findall(spelt)
        if len(steps) > 2:
            by_ends.setdefault((steps[0], steps[-1]), []).append((spelt, steps))

    def resolve(target: str) -> str:
        spelt = canonical_superscripts(superscript_indices(target or ""))
        if spelt in known:
            return known[spelt]
        steps = _STEP.findall(spelt)
        if len(steps) < 2:
            return target
        found = set()
        for citation, own in by_ends.get((steps[0], steps[-1]), ()):
            later = iter(own)
            if len(own) > len(steps) and all(step in later for step in steps):
                found.add(citation)
        if len(found) > 1:
            found &= pending
        return known[found.pop()] if len(found) == 1 else target

    return resolve


def change_line(text: str) -> str:
    """One line saying what a margin note announces, in a fixed pattern a later reader can parse.

    "Dodany § 3a oraz nowe brzmienie § 4 w art. 138 wejdą w życie z dn. 26.12.2026 r.
    (Dz. U. z 2026 r. poz. 846)." becomes "Zmiana od 26.12.2026 r. (Dz. U. 2026 poz. 846):
    dodany § 3a oraz nowe brzmienie § 4 w art. 138".  A note that does not read is
    returned as printed, since a change nobody can date must still be said.
    """
    text = re.sub(r"\s+", " ", text or "").strip()
    reading = read_note(text)
    date = _DATE.search(text)
    if reading.kind != "zapowiedz_zmiany" or not date:
        return text
    day, month, year = date.groups()
    head = text[:date.start()].strip()
    head = head[:1].lower() + head[1:]
    cited = _DZ_U.search(text[date.end():])
    source = f" (Dz. U. {cited.group(1)} poz. {cited.group(2)})" if cited else ""
    return f"Zmiana od {int(day)}.{int(month):02d}.{year} r.{source}: {head}"


def notes_by_citation(rows, notes) -> dict:
    """`{citation: note text}` for every provision a note speaks about, directly or from above.

    A note names the provision that changes ("nowe brzmienie § 4 w art. 138"), but
    the points under a rewritten paragraph are changed with it and carry no note of
    their own, so each unit takes the note of its nearest ancestor that has one.
    The first note naming a citation wins, as the reading view has always had it.
    """
    rows = list(rows)
    notes = list(notes)
    resolve = target_resolver(rows)
    named = {}
    for note in notes:
        for target in note_targets(note):
            named.setdefault(resolve(target), note["text"])
    by_id = {row["id"]: row for row in rows}

    def covered(row) -> bool:
        cursor, hops = row, 0
        while cursor is not None and hops < 16:
            if cursor["citation"] in named:
                return True
            cursor = by_id.get(cursor["parent_id"])
            hops += 1
        return False

    # A bracketed provision that no note names - the Kancelaria's own slips ("art. 13b" for
    # art. 3b, "ust." for a paragraph), a note cut short, a bracket set on the paragraph's
    # number alone - takes the note printed beside it, which is where the Kancelaria means it.
    def bracketed_chain(unit_id):
        row, hops = by_id.get(unit_id), 0
        while row is not None and not _field(row, "bracket") and hops < 16:
            row, hops = by_id.get(row["parent_id"]), hops + 1
        while row is not None and _field(row, "bracket") and hops < 32:
            yield row
            row, hops = by_id.get(row["parent_id"]), hops + 1

    readable = [note for note in notes if _kind(note) not in ("opracowano_na_podstawie", "ad_obecnie")]
    for note in readable:
        for unit_id in _beside(note):
            for row in bracketed_chain(unit_id):
                if not covered(row):
                    named[row["citation"]] = note["text"]
    # Failing that, the note printed closest above it on the page - but only a note whose own
    # naming went wrong: one that names a provision carrying no bracket cannot be about the
    # provisions that do, and so is free for them.  A note that named its provisions rightly
    # is never lent to another.
    bracketed = {row["citation"] for row in rows if _field(row, "bracket")}
    misnamed = {id(note) for note in readable
                if any(resolve(target) not in bracketed for target in note_targets(note))}
    latest: dict[int, dict] = {}
    for note in readable:
        for unit_id in _following(note):
            latest[unit_id] = note
    for unit_id, note in latest.items():
        if id(note) in misnamed:
            for row in bracketed_chain(unit_id):
                if not covered(row):
                    named[row["citation"]] = note["text"]
    # A bracket with nothing in it ("<> Opłaty są pobierane ...") is a paragraph whose wording
    # stands and whose number changes, because a paragraph was added beside it: the note of
    # that neighbour is the one that explains it ("dodany § 2 w art. 277").
    for index, row in enumerate(rows):
        if not (_field(row, "bracket") and _EMPTY_BRACKET.match(_field(row, "text") or "")) or covered(row):
            continue
        neighbours = [other for other in rows[index + 1:] + rows[:index][::-1]
                      if other["parent_id"] == row["parent_id"] and _field(other, "bracket") and covered(other)]
        if neighbours:
            cursor = neighbours[0]
            while cursor["citation"] not in named:
                cursor = by_id[cursor["parent_id"]]
            named[row["citation"]] = named[cursor["citation"]]
    out = {}
    for row in rows:
        cursor, hops = row, 0
        while cursor is not None and hops < 16:
            if cursor["citation"] in named:
                out.setdefault(row["citation"], named[cursor["citation"]])
                break
            cursor = by_id.get(cursor["parent_id"])
            hops += 1
    return out


#: The bracket pair a renumbered paragraph is printed with: its marker alone is bracketed.
_EMPTY_BRACKET = re.compile(r"^\s*(?:<>|\[\])")


def _field(row, name: str, default=""):
    """A column of `row`, or `default` for a row that does not carry it (a caller's own dict)."""
    try:
        return row[name]
    except (KeyError, IndexError):
        return default


def _kind(note) -> str:
    try:
        return note["kind"]
    except (KeyError, IndexError):
        return read_note(note["text"]).kind


def _following(note) -> list[int]:
    """The units whose lines stand below the note's own on the page (`Database.get_margin_notes`)."""
    try:
        return list(note["following"] or ())
    except (KeyError, IndexError):
        return []


def _beside(note) -> list[int]:
    """The units whose lines stand beside this note on the page (`Database.get_margin_notes`).

    Empty for a row that does not carry them: a note read from a file, or built by a test.
    """
    try:
        return list(note["beside"] or ())
    except (KeyError, IndexError):
        return []


#: Where a note's head turns from one named provision to the next: "ust. 1 i zmiana w ust. 2",
#: "ust. 2, nowe brzmienie ust. 4", "ust. 7 w art. 552 i we wprow. do wyliczenia w art. 552a".
#: Between the joining word and the next provision word stands whatever the Kancelaria says
#: about the change ("zmiana w", "nowe brzmienie zd. pierwszego w"); it holds no digit and no
#: provision word, so "pkt 5 i 6" and "§ 5a i 5b" stay one list and are read by `_spread_lists`.
_SEGMENT_BREAK = re.compile(r"(?:\s*,|\s+(?:oraz|i))\s+"
                            r"(?:(?!art\.|ust\.|pkt|lit\.|§)[^\d]){0,60}?"
                            r"(?=art\.|ust\.|pkt|lit\.|§)")


_ARTICLE_FIRST = re.compile(r"^w\s+(?P<art>art\.\s*\d+[a-zł]*(?:\[\d+[a-z]*\])?)\s*:\s*(?P<rest>.+)$", re.I)

#: "nowe brzmienie § 4 w art. 226 oraz w art. 227: nowe brzmienie § 1 i 3 wchodzi w życie z dn. …" -
#: one note for two articles, the second one written as the article-first form.
_AND_ARTICLE = re.compile(r"\s+oraz\s+w\s+(?P<art>art\.\s*\d+[a-zł]*(?:\[\d+[a-z]*\])?)\s*:\s*(?P<rest>.+)$", re.I)


def read_note(text: str) -> NoteReading:
    """Read one margin note into fields.

    `target` is built from the innermost provision outwards: "pkt 4 w ust. 1
    w art. 3" is `art. 3 ust. 1 pkt 4`.  Of several provisions a note names
    ("ust. 6a oraz dodany ust. 6b w art. 82") `target` is the first and `targets`
    lists all of them.
    """
    text = re.sub(r"\s+", " ", text or "").strip()
    # "nowe brzmienie § 3 w art, 147": a comma for the full stop, set so in the 2003 text of
    # the Prawo celne; read as the abbreviation it stands for.
    text = re.sub(r"\bart,\s*(?=\d)", "art. ", text)
    if re.match(r"^Opracowano\s+na\s+podstawie", text, re.I):
        return NoteReading(kind="opracowano_na_podstawie")
    # "Ad Ministra Finansów obecnie: Minister Rozwoju i Finansów" - the current name
    # of an authority or act the provision points to.  Material for references, not
    # for the wording (N9), so it is a kind of its own and not `inne`.
    if re.match(r"^Ad\b.*\bobecnie\b", text, re.I):
        return NoteReading(kind="ad_obecnie")
    # "Przepis utracił moc z dn. …" - a provision that is already repealed.
    if re.match(r"^Przepis\w*\s+utraci\w*\s+moc", text, re.I):
        return NoteReading(kind="utracila_moc")
    # "w art. 97: nowe brzmienie § 1 i 4 oraz skreślenie § 2 wchodzą w życie z dn. ..." - the
    # article stands ahead of the note, once, for everything it names; read as if it stood
    # after the last provision, where the other notes put it.
    compound = _AND_ARTICLE.search(text)
    if compound:
        first = read_note(text[:compound.start()])
        second = read_note(f"w {compound['art']}: {compound['rest']}")
        return replace(second, change=first.change or second.change, target=first.target or second.target,
                       targets=first.targets + second.targets)
    outer = ""
    opening = _ARTICLE_FIRST.match(text)
    if opening:
        outer, text = opening["art"], opening["rest"]
    change = next((name for name, pattern in _CHANGES if pattern.match(text)), "")
    date = _DATE.search(text)
    if not change:
        return NoteReading(kind="inne")
    if date:
        head = text[:date.start()]
    else:
        # No date to read ("wejdzie w życie po upływie 7 dni od dnia ogłoszenia", "§ 4 w
        # art. 6 skreślony", "... wchodzi w życie jw."): the head is what stands before
        # the words that say what comes of the change.
        stop = _HEAD_END.search(text)
        head = text[:stop.start()] if stop else text
    head = _expand_ranges(head)
    if outer:
        head = f"{head.rstrip()} w {outer} "
    # "<what> pkt 4 w ust. 1 w art. 3", or with a second target: "<what> ust. 6a
    # oraz dodany ust. 6b w art. 82" - where the outer "w art. 82" belongs to
    # both and stands only after the last of them.
    segments = _SEGMENT_BREAK.split(head)
    targets = _segment_targets(segments)
    target = targets[0] if targets else ""
    if not date:
        # Only the provisions are known, so the note stays `inne`: nothing is dated from it.
        return NoteReading(kind="inne", change=change, target=target, targets=tuple(targets))
    day, month, year = date.groups()
    effective = f"{int(year):04d}-{int(month):02d}-{int(day):02d}"
    cited = _DZ_U.search(text[date.end():])
    eli = f"DU/{cited.group(1)}/{cited.group(2)}" if cited else ""
    return NoteReading(kind="zapowiedz_zmiany", change=change, target=target,
                       effective_date=effective, amending_eli=eli, targets=tuple(targets))


def read_notes(texts) -> list[NoteReading]:
    """`read_note` of each text, in the order the notes stand in the file.

    A note that says "wchodzi w życie jw." takes the date and the act of the note before it
    that has them, since "jw." is "as above" - the older texts of the Kancelaria do not
    repeat the date beside every provision of one change.
    """
    out: list[NoteReading] = []
    last = None
    for text in texts:
        reading = read_note(text)
        if reading.change and not reading.effective_date and last is not None \
                and _AS_ABOVE.search(re.sub(r"\s+", " ", text or "")):
            reading = replace(reading, kind="zapowiedz_zmiany", effective_date=last.effective_date,
                              amending_eli=last.amending_eli)
        if reading.effective_date:
            last = reading
        out.append(reading)
    return out


#: What a bracketed wording is on a given day.  "nieznany" is its own answer,
#: never "obowiązuje": a bracket whose note carries no readable date says only
#: that a change is announced, not whether it has taken effect.
WORDING_STATES = ("obowiazuje", "oczekuje", "wygasle", "nieznany")


def wording_state(bracket: str, effective_date: str | None, on_day: str) -> str:
    """Whether a wording applies on `on_day` (ISO date).

    The bracket says which of the two it is - `traci_moc` for what stands in
    "[ ]", `wejdzie_w_zycie` for what stands in "< >" - and the note's date says
    when they swap.  Between republications of the file the dates pass, so a
    "< >" wording dated last July applies today although the file still sets it
    in a bracket; hence the day is an argument and not a constant.
    """
    if not bracket:
        return "obowiazuje"
    if not effective_date:
        return "nieznany"
    arrived = on_day >= effective_date
    if bracket == "wejdzie_w_zycie":
        return "obowiazuje" if arrived else "oczekuje"
    return "wygasle" if arrived else "obowiazuje"


def wording_states(rows, notes, on_day: str) -> dict:
    """`{unit_id: state}` for every bracketed unit of a text.

    A provision's date is the one in the note that names its citation; a unit
    inside a bracketed span that no note names takes the date of its nearest
    bracketed ancestor that has one.
    """
    resolve = target_resolver(rows)
    dated = {}
    for note in notes:
        if note["effective_date"]:
            for target in note_targets(note):
                dated.setdefault(resolve(target), note["effective_date"])
    by_id = {row["id"]: row for row in rows}
    out = {}
    for row in rows:
        if not row["bracket"]:
            continue
        date, cursor, hops = None, row, 0
        while cursor is not None and hops < 16 and date is None:
            date = dated.get(cursor["citation"])
            cursor = by_id.get(cursor["parent_id"])
            hops += 1
        out[row["id"]] = wording_state(row["bracket"], date, on_day)
    return out


#: A bracketed stretch of words inside a provision: `[old]` and `<new>` printed
#: side by side in one sentence (N1, N7).  Shorter, one-word brackets are footnote
#: indices ("398[4]") or lettered items and are left alone.
_INLINE = re.compile(r"\[([^\[\]]{4,}?)\]|<([^<>]{4,}?)>")


def inline_spans(text: str | None) -> list[tuple[int, int, str, str]]:
    """`(start, end, status, inner)` of each bracketed stretch of words in a text.

    `status` is `traci_moc` for "[ ]" and `wejdzie_w_zycie` for "< >", the same
    vocabulary a bracketed provision carries.  A stretch needs a space inside it,
    so an index like "[4]" or a single bracketed word is not taken for one.
    """
    out = []
    for match in _INLINE.finditer(text or ""):
        inner = match.group(1) if match.group(1) is not None else match.group(2)
        if " " not in inner.strip():
            continue
        status = "traci_moc" if match.group(1) is not None else "wejdzie_w_zycie"
        out.append((match.start(), match.end(), status, inner))
    return out


def text_on_day(text: str | None, effective_date: str | None, on_day: str) -> str:
    """The wording of a provision with bracketed words, as it stands on `on_day`.

    Where the date is known: before it the `[old]` words stand and the `<new>`
    ones are dropped; from it the reverse; the brackets themselves are removed,
    since they said which wording was which and the reading view now says so.
    With no date nothing is chosen - the text is returned as printed.
    """
    spans = inline_spans(text)
    if not spans or not effective_date:
        return text or ""
    pieces, at = [], 0
    for start, end, status, inner in spans:
        pieces.append((text or "")[at:start])
        state = wording_state(status, effective_date, on_day)
        if state == "obowiazuje":
            pieces.append(inner)
        at = end
    pieces.append((text or "")[at:])
    return re.sub(r"[ ]{2,}", " ", "".join(pieces)).strip()


def inline_wordings(rows, notes, on_day: str) -> tuple[dict, set]:
    """What to show for provisions that carry bracketed words, and which carry them.

    Returns `(chosen, carriers)`: `chosen` maps a unit id to its `text`,
    `intro_text` and `outro_text` as they stand on `on_day` (only for units whose
    date a note names, directly or through an ancestor); `carriers` is every unit
    with such words at all, dated or not, so the export can say a change is there
    even when it cannot say from when.
    """
    resolve = target_resolver(rows)
    dated = {}
    for note in notes:
        if note["effective_date"]:
            for target in note_targets(note):
                dated.setdefault(resolve(target), note["effective_date"])
    by_id = {row["id"]: row for row in rows}
    chosen, carriers = {}, set()
    for row in rows:
        fields = {name: row[name] for name in ("text", "intro_text", "outro_text")}
        if not any(inline_spans(value) for value in fields.values()):
            continue
        carriers.add(row["id"])
        date, cursor, hops = None, row, 0
        while cursor is not None and hops < 16 and date is None:
            date = dated.get(cursor["citation"])
            cursor = by_id.get(cursor["parent_id"])
            hops += 1
        if date:
            chosen[row["id"]] = {name: text_on_day(value, date, on_day) for name, value in fields.items()}
    return chosen, carriers
