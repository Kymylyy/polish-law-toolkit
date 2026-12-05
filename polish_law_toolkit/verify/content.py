"""The checks that ask whether the words came across.

Coverage, unit match, orphaned lines, the order and completeness of the source
lines, footnotes, page ranges, the recount of articles against the PDF's own
numbering - each reads the stored text back and sets it against the file.
Every one of them needs the PDF, which is why `verify_derived` records the
whole set as inapplicable rather than passing them.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Collection, Mapping, Sequence

from .. import PARSER_VERSION
from ..diffing import (KIND_LABELS, begins_the_new_wording, Difference, SourceLine, counts_by_kind,
                       line_order_problem, orphans)
from ..parsing.markers import (ARTICLE_RE, CONTENT_LEVEL, OwnArticleColumn,
                               number_sort_key)
from ..pdf.layout import Notice, PdfDocument
from ..text import INDEX_RE, SUPERSCRIPT_TO_PLAIN, QuoteSpan
from ..tree import group_children
from ..provenance import UNKNOWN_VERSION
from .labels import CHECK_LABELS
from ..ids import eli_citation
from ..words import plural, squash
from ..diffing.model import field
from .model import Check, MIN_COVERAGE


def _check_coverage(source: str, stored: str) -> Check:
    src = squash([source])
    got = squash([stored])
    ratio = (len(got) / len(src)) if src else 0.0
    return Check(
        name="coverage",
        label=CHECK_LABELS["coverage"],
        passed=ratio >= MIN_COVERAGE,
        value=round(ratio, 5),
        # A decimal comma: the page is Polish, and "99.98%" read as a typo.
        detail=(f"{ratio * 100:.2f}".replace(".", ",")
                + f"% znaków PDF-u ({len(got)} z {len(src)})"),
    )


_TEXT_FIELDS = ("heading", "intro_text", "text", "outro_text")

#: A symbol sitting between two letters of one word: "dzia∏alność".
_SYMBOL_IN_WORD = re.compile(r"[^\W\d_][^\w\s\-–—.,;:!?()\[\]{}'\"„”“«»/%§°±×÷‰<>=+*&@#|\\^~`$€£¥′″’‘…²³¹⁰-⁹]"
                             r"[^\W\d_]")
_WORD_WITH_LETTERS = re.compile(r"\S*[^\W\d_]\S*")


def _script_of(ch: str) -> str:
    try:
        return unicodedata.name(ch).split()[0]
    except ValueError:
        return "?"


def _check_foreign_chars(rows: Sequence[Mapping[str, Any]]) -> Check:
    """Characters in the stored text that a Polish act does not contain (B2).

    Independent of the second reader, and cheap.  Three things, told apart:

    * a symbol standing between two letters of one word - the footprint of a
      font decoded wrongly (`dzia∏alność`, K15.1's other face) - is a finding;
    * a word mixing letters of two scripts, Cyrillic among Latin, cannot be
      searched or cited and is a finding;
    * the invisible soft hyphen (U+00AD) is a finding, counted once for the
      text: it defeats search and quotation and was left in 1 190 times;
    * a Latin letter with a mark that Polish lacks (é, č, ö) in a word is a
      foreign proper name - counted in the detail, never a failure.
    """
    items: list[str] = []
    foreign_names = soft_hyphens = 0
    seen: set[tuple[str, str]] = set()
    for row in rows:
        page = field(row, "page_from") or 0
        for name in _TEXT_FIELDS:
            text = field(row, name) or ""
            soft_hyphens += text.count("\u00ad")
            for word in _WORD_WITH_LETTERS.findall(text.replace("\u00ad", "")):
                scripts = {_script_of(ch) for ch in word if ch.isalpha()}
                if len(scripts) > 1 and "CYRILLIC" in scripts:
                    key = ("mixed", word)
                    if key not in seen:
                        seen.add(key)
                        items.append(f"s. {page}: wyraz z mieszanką cyrylicy i łaciny „{word}”")
                    continue
                if _SYMBOL_IN_WORD.search(word):
                    key = ("symbol", word)
                    if key not in seen:
                        seen.add(key)
                        items.append(f"s. {page}: znak zamiast litery w wyrazie „{word}”")
                    continue
                if any(ord(ch) > 127 and ch.isalpha() and _script_of(ch) == "LATIN"
                       and ch not in "ąćęłńóśźżĄĆĘŁŃÓŚŹŻ" for ch in word):
                    foreign_names += 1
    if soft_hyphens:
        items.append(f"niewidoczny miękki łącznik (U+00AD) w treści: {soft_hyphens}× — "
                     "wczytaj tekst ponownie")
    detail = "brak" if not items else (
        f"{plural(len(items), 'znalezisko', 'znaleziska', 'znalezisk')} do przejrzenia")
    if foreign_names:
        detail += f"; {plural(foreign_names, 'wyraz', 'wyrazy', 'wyrazów')} z obcych liter (nazwy własne)"
    return Check(name="foreign_chars", label=CHECK_LABELS["foreign_chars"],
                 passed=not items, value=float(len(items)), detail=detail, items=items)


_BRACKET_PAIRS = {"traci_moc": ("[", "]"), "wejdzie_w_zycie": ("<", ">")}


def _check_bracket_closure(rows: Sequence[Mapping[str, Any]], margin_notes: Sequence[str]) -> Check:
    """Every bracket of a change closes, and every one has a dated note (N2).

    Modelled on `unclosed_citation`.  A "<" that is never closed means a lost
    end of a wording, a wrongly drawn edge between two provisions, or a note
    that was not read; a bracketed wording with no note naming it (with a date)
    cannot be told to apply or not on a given day.  Each bracketed *span* is
    judged once, at its outermost unit: the points inside it are covered by the
    bracket and the note of the provision they belong to.
    """
    from ..margin import read_notes, target_resolver

    by_id = {row["id"]: row for row in rows}
    children: dict[Any, list[Mapping[str, Any]]] = {}
    for row in rows:
        children.setdefault(field(row, "parent_id"), []).append(row)
    # A target is matched the way the reading view and the export match it - spelt as a unit
    # spells it ("art. 328⁴", not "art. 328[4]") and, where the note names it shortly, as the one
    # provision it can mean - so a note the export ties to a provision does not count as
    # missing here.
    resolve = target_resolver(rows)
    dated = {resolve(target) for r in read_notes(margin_notes)
             if r.kind == "zapowiedz_zmiany" and r.effective_date for target in r.targets}

    def wording(row: Mapping[str, Any]) -> str:
        parts = [" ".join(filter(None, (field(row, n) for n in _TEXT_FIELDS)))]
        for child in children.get(row["id"], ()):
            parts.append(wording(child))
        return " ".join(parts)

    items: list[str] = []
    for row in rows:
        bracket = field(row, "bracket")
        parent = by_id.get(field(row, "parent_id"))
        if not bracket or (parent is not None and field(parent, "bracket") == bracket):
            continue
        opener, closer = _BRACKET_PAIRS[bracket]
        text = INDEX_RE.sub("", wording(row))
        opens, closes = text.count(opener), text.count(closer)
        page = field(row, "page_from") or 0
        if opens != closes:
            items.append(f"s. {page}: {row['citation']}: nie domknięto nawiasu {opener} … {closer}"
                         f" ({opens}× otwarty, {closes}× zamknięty)")
        cursor, hops, covered = row, 0, False
        while cursor is not None and hops < 16 and not covered:
            covered = cursor["citation"] in dated
            cursor = by_id.get(field(cursor, "parent_id"))
            hops += 1
        if not covered:
            items.append(f"s. {page}: {row['citation']}: nawias bez noty z datą")
    detail = "brak" if not items else (
        f"{plural(len(items), 'znalezisko', 'znaleziska', 'znalezisk')} do przejrzenia")
    return Check(name="bracket_closure", label=CHECK_LABELS["bracket_closure"],
                 passed=not items, value=float(len(items)), detail=detail, items=items)


#: Below this share of a page's words accounted for, and with at least this many
#: missing, the page is a finding.  Provisional: calibrated on the corpus in K1.6.
_PAGE_FLOOR = 0.97
_PAGE_MIN_WORDS = 10


def _check_coverage_independent(stats: Mapping[str, Any] | None) -> Check:
    """How much of what PDFium reads on each page the stored text accounts for.

    The number `coverage` cannot give: that one counts the importer's own
    characters on both sides, so a line the importer set aside as furniture is
    in neither and its loss scores 100%.  Here the words are another engine's,
    matched to the stored words and not merely counted, and the shortfall is
    kept apart from the excess - words the program wrote that the file never
    printed - because the two cancel in a single percentage (K1.5).  Words the
    program explains itself (kept in notes, set aside at the edge) are not
    counted either way.
    """
    if not stats or "pdf_words" not in stats:
        return Check(name="coverage_independent", label=CHECK_LABELS["coverage_independent"],
                     passed=True, applicable=False,
                     detail="nie przekazano pliku PDF, więc nie było czego odczytać ponownie")
    words, missing, excess = stats["pdf_words"], stats["missing"], stats["excess"]
    total = sum(words.values())
    short = sum(missing.values())
    extra = sum(excess.values())
    ratio = 1.0 - short / total if total else 1.0
    items = []
    for page in sorted(set(words) | set(missing) | set(excess)):
        on_page, lacking, surplus = words.get(page, 0), missing.get(page, 0), excess.get(page, 0)
        share = 1.0 - lacking / on_page if on_page else 1.0
        if lacking >= _PAGE_MIN_WORDS and share < _PAGE_FLOOR:
            items.append(f"strona {page}: {share * 100:.0f}% słów z pliku ma odpowiednik w tekście "
                         f"({lacking} brakuje)".replace(".", ","))
        if surplus >= _PAGE_MIN_WORDS:
            items.append(f"strona {page}: nadmiar {surplus} słów zapisanych, których plik nie drukuje")
    # Per provision (K2.5): the same sum, by the provision the words belong to.
    # Only a provision with enough words to judge, and enough of them wrong.
    unit_words = stats.get("unit_words", {})
    for unit_id in sorted(set(stats.get("unit_missing", {})) | set(stats.get("unit_excess", {})),
                          key=lambda u: stats["unit_pages"].get(u, 0)):
        wrong = stats["unit_missing"].get(unit_id, 0) + stats["unit_excess"].get(unit_id, 0)
        size = max(unit_words.get(unit_id, 0), 1)
        if wrong >= _PAGE_MIN_WORDS and wrong / size > 1 - _PAGE_FLOOR:
            items.append(f"przepis {stats['unit_names'].get(unit_id) or '?'} (s. "
                         f"{stats['unit_pages'].get(unit_id, 0)}): {wrong} z {size} słów "
                         "bez odpowiednika w pliku albo w tekście")
    pages = sorted(words)
    span = f" (s. {pages[0]}–{pages[-1]})" if pages else ""
    detail = (f"{ratio * 100:.2f}".replace(".", ",")
              + f"% słów z pliku ma odpowiednik w tekście{span}; brak {short}, nadmiar {extra}")
    if items:
        detail += f"; {plural(len(items), 'strona do przejrzenia', 'strony do przejrzenia', 'stron do przejrzenia')}"
    return Check(name="coverage_independent", label=CHECK_LABELS["coverage_independent"],
                 passed=not items, value=round(ratio, 5), detail=detail, items=items)


def _check_unit_match(differences: Sequence[Difference], unit_count: int,
                      approved: Collection[str] = ()) -> Check:
    """Every provision must say what the PDF lines behind it say.

    A difference is not automatically a fault - most are transformations the
    importer makes on purpose - so the check reports what each one was, and only
    the unexplained ones fail it.

    An unexplained difference somebody has approved is explained: a person
    looked at both wordings and said which is right, which is the only thing
    that can explain one.  Without that this check went on failing over
    findings its own drilldown had already led the reviewer through and had
    them settle, which teaches a reader that settling anything changes
    nothing.
    """
    kinds = counts_by_kind(differences)
    unexplained = [d for d in differences if d.kind == "unexplained"]
    pending = [d for d in unexplained if d.fingerprint not in approved]
    affected = len({d.unit_id for d in differences})
    if not differences:
        detail = f"{unit_count} z {unit_count} przepisów zgodnych z PDF-em"
    else:
        named = ", ".join(f"{n}× {KIND_LABELS.get(k, k)}" for k, n in sorted(
            kinds.items(), key=lambda kv: -kv[1]))
        detail = (
            f"{unit_count - affected} z {unit_count} przepisów zgodnych; "
            f"{plural(len(differences), 'różnica', 'różnice', 'różnic')} ({named})"
        )
        if unexplained and not pending:
            detail += "; niewyjaśnione zatwierdzone"
    return Check(
        name="unit_match",
        label=CHECK_LABELS["unit_match"],
        passed=not pending,
        value=float(unit_count - affected),
        detail=detail,
    )


def _check_orphan_lines(lines: Sequence[SourceLine],
                        footnotes: Mapping[int, str] | None = None,
                        margin_notes: Mapping[int, str] | None = None) -> Check:
    """Lines of the PDF that reached no unit, and nothing explains why."""
    stray = orphans(lines, footnotes, margin_notes)
    items = [f"s. {ln.page}: {ln.text[:40]}" for ln in stray]
    sample = "; ".join(items[:3])
    return Check(
        name="orphan_lines",
        label=CHECK_LABELS["orphan_lines"],
        passed=not stray,
        value=float(len(stray)),
        detail=(
            f"żaden z {len(lines)} wierszy pliku nie został bez przepisu"
            if not stray
            else (f"{len(stray)} z {len(lines)} wierszy pliku nie trafiło do żadnego przepisu "
                  f"ani do przypisu (Z4.3), np. {sample}")
        ),
        items=items,
    )


#: Appended to a failing check's detail when the provenance it is reading was
#: written by an older parser - so "niezgodność" reads as "stale reading",
#: not as a fresh defect to chase in today's code.  See `_check_parser_freshness`.
_STALE_PROVENANCE_HINT = (" (tekst wczytano starszą wersją programu — wczytaj go ponownie "
                          "na karcie „Stan i działania”, Przetwarzanie od nowa)")

#: Where a stale reading is redone from the interface.  These details used to
#: name a command-line invocation, which nobody reading the page in a browser
#: could run.
_REREAD_HINT = "wczytaj go ponownie na karcie „Stan i działania” (Przetwarzanie od nowa)"


def _version_key(version: str) -> tuple[int, ...] | None:
    """A dotted version as numbers, or ``None`` when it is not one.

    Compared as numbers: as strings "2.10.0" would come before "2.9.0", and
    "different" cannot tell an older reading from one made by newer code.
    """
    try:
        return tuple(int(part) for part in version.split("."))
    except ValueError:
        return None


def _check_parser_freshness(parser_version: str | None) -> Check:
    """Whether this version's stored units still reflect the current parser.

    `parser_version` is set once, at import, and never touched again - a
    `verify` run updates the checks but not the units they check, so a
    version imported under an older parser stays exactly as that parser left
    it until `polish_law_toolkit reparse` re-reads its PDF.  Recorded as its own check
    rather than folded into another, because "the parser has moved on" is a
    fact about the *database*, not about this PDF.

    Four outcomes, not two, and recomputed on every view
    (`evidence.checks_with_items`), because the answer changes whenever the
    program does and a stored verdict would go on saying "current" over every
    text read before.

    * *aktualna* - read by today's parser.
    * *starsza* - read by an older one; reading it again is the remedy.
    * *nowsza niż program* - read by code this program does not have, typically
      from a branch not merged yet.  Reading it again now would *undo* that
      reading, so the detail says to leave it alone.  Not a failure.
    * *nieznana* - written before the column existed.  Not that the parser has
      moved on: we do not know what read this text, and saying so is the whole
      point of recording the version in the first place.
    """
    if not parser_version:
        return Check(
            name="parser_freshness",
            label=CHECK_LABELS["parser_freshness"],
            passed=False,
            detail=f"{UNKNOWN_VERSION} — tekst zapisano, zanim program notował "
                   f"swoją wersję; {_REREAD_HINT}",
        )
    if parser_version == PARSER_VERSION:
        return Check(name="parser_freshness", label=CHECK_LABELS["parser_freshness"],
                     passed=True, detail=f"odczyt PDF w wersji {parser_version}")
    recorded, today = _version_key(parser_version), _version_key(PARSER_VERSION)
    if recorded is not None and today is not None and recorded > today:
        return Check(
            name="parser_freshness",
            label=CHECK_LABELS["parser_freshness"],
            passed=True,
            detail=f"tekst wczytano wersją {parser_version} odczytu PDF, nowszą niż "
                   f"obecna {PARSER_VERSION} — wczytano go kodem z innej gałęzi; "
                   "ponowne wczytanie tym programem cofnęłoby ten odczyt",
        )
    return Check(
        name="parser_freshness",
        label=CHECK_LABELS["parser_freshness"],
        passed=False,
        detail=f"tekst wczytano starszą wersją {parser_version} odczytu PDF, "
               f"obecna to {PARSER_VERSION} — {_REREAD_HINT}",
    )


def _check_line_order(
    lines: Sequence[SourceLine], expected: int, *, stale: bool = False
) -> Check:
    """The stored lines must reproduce the PDF's sequence exactly.

    This is the check a whole-act diff cannot make: text filed under the wrong
    unit is still present, and still matches, so only its position gives it away.
    `stale` names a version whose provenance was written by an older parser
    (see `_check_parser_freshness`): a failure here then is not a fresh defect
    to chase, so the detail says where to look instead of what disagrees.
    """
    problem = line_order_problem(lines, expected)
    detail = problem or f"sekwencja {expected} wierszy PDF zachowana"
    if problem and stale:
        detail += _STALE_PROVENANCE_HINT
    return Check(
        name="line_order",
        label=CHECK_LABELS["line_order"],
        passed=problem is None,
        value=float(len(lines)),
        detail=detail,
    )


def article_order_breaks(
    rows: Sequence[Mapping[str, Any]]
) -> list[tuple[Mapping[str, Any], Mapping[str, Any]]]:
    """Consecutive articles whose numbering does not climb, as pairs.

    Split out of `_check_article_order` so that the review page showing the
    evidence for a break and the check counting them ask the same question of
    the same rows.  Two spellings of "the numbering fell here" would be two
    findings that could disagree, and the one with the evidence attached is
    the one a person would believe.
    """
    articles = [r for r in rows if r["unit_type"] == "article"]
    return [
        (prev, nxt)
        for prev, nxt in zip(articles, articles[1:])
        # `[Art. 5.` followed by `<Art. 5.` is one article printed twice (K9.7).
        if not begins_the_new_wording(prev, nxt)
        and number_sort_key("article", prev["number_raw"] or "")
        >= number_sort_key("article", nxt["number_raw"] or "")
    ]


def _check_article_order(rows: Sequence[Mapping[str, Any]]) -> Check:
    articles = [r for r in rows if r["unit_type"] == "article"]
    broken = [
        f"{prev['label']} → {nxt['label']}"
        for prev, nxt in article_order_breaks(rows)
    ]
    return Check(
        name="article_order",
        label=CHECK_LABELS["article_order"],
        passed=not broken,
        value=float(len(articles)),
        detail=(
            f"rosnąca, {len(articles)} art."
            if not broken
            else (f"{plural(len(broken), 'spadek', 'spadki', 'spadków')} numeracji, "
                  f"np. {', '.join(broken[:3])}")
        ),
        items=broken,
    )


#: An article header typeset in the middle of a line, right behind the full
#: stop of whatever came before it - "…spisu treści.Art. 86a. § 1." - which
#: `ARTICLE_RE` cannot see because it only matches a line's start.  No space
#: and a capital "Art." is what tells it from a cross-reference ("art. 86a"),
#: and is exactly what a header glued on by a stray text run looks like.
_GLUED_ARTICLE = re.compile(r"[.;:!?]Art\.\s*(?P<num>\d+[a-z]{0,3})\s*\.")


def _glued_note(missing: Sequence[str], glued: Mapping[str, str]) -> str:
    """Which of the missing articles stand in the middle of a line, and behind what.

    The reason is the part worth saying: a header glued to the sentence before
    it is not opened as an article, and the first one lost this way takes the
    rest of its chapter with it.
    """
    behind = [(number, glued[number]) for number in missing if number in glued]
    if not behind:
        return ""
    number, before = behind[0]
    return (f"; art. {number} stoi w środku wiersza, za zdaniem „{before[-60:]}” "
            "- nagłówek sklejony z poprzednim tekstem")


_BRACKET_BEFORE_HEADER = re.compile(r"^[\[<]\s*")


def _article_headers(doc: PdfDocument):
    """The article headers the PDF itself holds, read without the tree builder.

    `(found, glued, quoted)`: the numbers of this act's own headers; for those
    that were glued behind the sentence before them, what that sentence was; and
    each header a citation held back, as `(number, page, line)`.  One reading
    shared by the recount check and by `article_findings` (K9.6), so the two can
    never disagree about what the file says.
    """
    found: set[str] = set()
    glued: dict[str, str] = {}
    quoted: list[tuple[str, int, str]] = []
    # The builder's own fold, not a copy of it - including the rule that
    # breaks a citation the typesetting never closed on this act's own next
    # article header.  A copy is what made this check blind: it folded
    # quotations exactly as the builder did, so where the builder lost the
    # back half of an act to a stray `„`, this counted the same headers as
    # absent from the document rather than absent from the tree, and reported
    # "216 z 216 zachowanych" over 145 missing articles.
    span = QuoteSpan(OwnArticleColumn())
    for line in doc.lines:
        if line.kind != "body":
            continue
        text = line.text.strip()
        span.step(text, page=line.page, x0=line.x0, centered=line.centered)
        if span.opened_before and text:
            # Not this act's article but one it quotes (K9.3).  Counted apart and
            # named in the detail, so "nieliczone" is something a reader can see
            # rather than a silence.
            quoted_match = ARTICLE_RE.match(_BRACKET_BEFORE_HEADER.sub("", text))
            if quoted_match:
                quoted.append((quoted_match.group("num"), line.page, text))
        if span.opened_before or not text:
            continue
        # A header may stand behind the bracket that marks its wording as
        # losing force or not yet in force - "[Art. 5." / "<Art. 5." / "< Art.
        # 86a." with a space - and the pattern is anchored at the line start.
        # The Ordynacja lost 86a-86o with every check green while the count
        # was blind to exactly this.
        match = ARTICLE_RE.match(_BRACKET_BEFORE_HEADER.sub("", text))
        if match:
            found.add(match.group("num"))
            continue
        # Not at the start - but a header all the same, if one was glued on
        # behind the previous sentence.  Counted, so that the builder losing
        # it is a missing article here rather than a header nobody looked for.
        glued_match = _GLUED_ARTICLE.search(text)
        if glued_match:
            found.add(glued_match.group("num"))
            glued[glued_match.group("num")] = text[:glued_match.start() + 1].strip()
    return found, glued, quoted


def _check_article_recount(doc: PdfDocument, rows: Sequence[Mapping[str, Any]]) -> Check:
    """Count article headers straight from the PDF, without the tree builder.

    Every other check inspects the rows the builder already decided to
    produce, so a header the builder never opened a unit for - filed instead
    as plain continuation text of whatever came before it - is invisible to
    them: the line is still there, its words still match, `article_order`
    only checks what exists. Re-matching `ARTICLE_RE` against the raw lines
    is the one independent count that would still catch it.

    Independent of the tree builder, not ignorant of the language it reads.  An
    act that quotes new wording for *another* act - `„Art. 14t. § 1. …”` -
    gets no unit opened for it by the builder (`TreeBuilder._open`, guarded by
    `_in_structural_quote`).  Counting those headers as this act's own
    reported the ustawa o opodatkowaniu wyrównawczym as missing 43 articles it
    never had - `14t…14zw` and `119zfp…119zfzb`, every one of them an article
    this act inserts into the Ordynacja podatkowa - and that was enough to
    keep its text as first published from being placed at all.  So the same
    „…” fold the builder runs is run here too, over the raw lines rather than
    over the builder's state, which is what keeps the count independent.
    `diffing.swallowed_markers` re-derives it the same way.
    """
    found, glued, quoted_at = _article_headers(doc)
    quoted = [num for num, _page, _text in quoted_at]
    stored = {r["number_raw"] for r in rows if r["unit_type"] == "article"}
    missing = sorted(found - stored, key=lambda n: number_sort_key("article", n))
    detail = (
        f"{len(stored)} z {len(found)} nagłówków artykułów zachowanych"
        if not missing
        else (f"{plural(len(missing), 'nagłówek', 'nagłówki', 'nagłówków')} artykułu "
              f"z PDF-u bez przepisu w programie, np. {', '.join(missing[:5])}"
              + _glued_note(missing, glued))
    )
    if quoted:
        detail += (f"; {plural(len(quoted), 'nagłówek w cytacie', 'nagłówki w cytatach', 'nagłówków w cytatach')}"
                   f" nieliczonych jako artykuły tej ustawy, np. {', '.join(quoted[:3])}")
    return Check(
        name="article_recount",
        label=CHECK_LABELS["article_recount"],
        passed=not missing,
        value=float(len(found)),
        detail=detail,
        items=missing,
    )


def _check_unclosed_citation(doc: PdfDocument) -> Check:
    """Where a „…” the typesetting never closed had to be broken, or was not.

    The finding that had nowhere to go.  A citation left open suppresses every
    article and systematisation marker after it (`TreeBuilder._open`), and
    `_open` returns before the line can even be recorded as `swallowed`, so
    the lines it swallowed were indistinguishable from ordinary continuation
    text.  The parse went quiet, and every check that reads the tree agreed
    with it.

    Two findings, and they are not the same.  A citation *broken* on this
    act's own next article header is a repair: the articles are on the page
    and the rule put them back, and a person should still look, because the
    rule is a judgement about typesetting rather than a fact about the law.
    A file that ends with one still open is worse - no header in this act's
    own column came along to break it - and whatever it swallowed is still
    swallowed.

    Read from the document rather than from the tree, so it answers even when
    the tree came out looking perfectly consistent, which is precisely the
    case it exists for.
    """
    span = QuoteSpan(OwnArticleColumn())
    for line in doc.lines:
        if line.kind != "body":
            continue
        span.step(line.text.strip(), page=line.page, x0=line.x0,
                  centered=line.centered)
    # Each broken citation is told from its first line to its last (K10.1/K10.2):
    # where it opened, how many lines it covered, and which header-shaped lines it
    # held back.  Held-back headers are the ones that matter - those are
    # provisions the citation hid - so they are named; a citation that held back
    # none is a break with no consequences, which the item says in so many words.
    items = []
    harmless = 0
    for run in span.healed_runs:
        page, text = run["broken"]
        opened = run["opened"]
        origin = f"; otwarty na s. {opened[0]}: {opened[1][:40]}" if opened else ""
        if run["held_back"]:
            held = ", ".join(t.strip()[:20] for _, t in run["held_back"][:3])
            effect = f"stłumiono {len(run['held_back'])} nagłówków, np. {held}"
            items.append(f"s. {page}: {text[:60]}{origin} ({run['lines']} wierszy, {effect})")
        else:
            # Two classes (K10.1): a citation broken with nothing hidden behind it is
            # explained - counted in the detail and open in `/cytaty` - and only one
            # that held headers back is a finding for a person.
            harmless += 1
    # A second kind of break (K10.3): the citation was opened inside a "[ ]" or
    # "< >" wording and the bracket's end closed it.  Its own class, listed
    # beside the other so a person can see both rules at work.
    items += [f"s. {page}: {text[:60]} (cytat zamknięty razem z nawiasem)"
              for page, text in span.closed_by_bracket]
    if span.left_open:
        items.append("plik kończy się cytatem, którego nic nie zamyka")
    if not items:
        detail = "brak" if not harmless else (
            f"{plural(harmless, 'cytat przerwano', 'cytaty przerwano', 'cytatów przerwano')} "
            "bez stłumionych nagłówków (wyjaśnione; zob. „Urwane cytaty”)")
    elif span.left_open:
        detail = ("w pliku nie zamknięto cudzysłowu — artykuły po nim mogły "
                  "nie zostać rozpoznane")
        if span.healed:
            detail += f"; wcześniej przerwano {len(span.healed)}"
    else:
        parts = []
        if span.healed:
            parts.append(f"{plural(len(span.healed), 'cytat przerwano', 'cytaty przerwano', 'cytatów przerwano')}"
                         " na nagłówku artykułu tej ustawy"
                         + (f", z czego {harmless} bez stłumionych nagłówków" if harmless else ""))
        if span.closed_by_bracket:
            parts.append(f"{plural(len(span.closed_by_bracket), 'cytat zamknięto', 'cytaty zamknięto', 'cytatów zamknięto')}"
                         " razem z nawiasem zmiany")
        detail = "; ".join(parts)
    return Check(
        name="unclosed_citation", label=CHECK_LABELS["unclosed_citation"],
        passed=not items, value=float(len(items)), detail=detail, items=items,
    )


def basis_note_conflicts(note: str | None, own_eli: str) -> list[str]:
    """Addresses in an "Opracowano na podstawie: …" note other than the act's own.

    The Kancelaria prints that note to say which acts are already folded into
    this typesetting.  On a rendition being placed as the act as first published -
    the version everything else is built forward from - any address but the
    act's own means later changes are already in the text, so it is not the
    state before them at all.

    An `O`/`I` rendition carries no such note, which yields an empty list:
    there being nothing yet to have based it on is exactly what a genuine
    first printing looks like.

    One rule, two readers - a module's import orders its candidates by it and
    `_check_basis_note` reports it - so the ordering and the finding a person
    reads can never disagree about what the note says.
    """
    if not note:
        return []
    from ..ids import find_citations

    return sorted({c.eli for c in find_citations(note)} - {own_eli})


def _check_basis_note(note: str | None, own_eli: str | None, applicable: bool) -> Check:
    """Whether the text as first published is really the act before its changes.

    Not applicable to any other placement: a later consolidated printing is
    *supposed* to name the acts it consolidates, and flagging that would be
    flagging the document for being what it is.  Reported rather than enforced
    - the rendition is still placed, because an act whose history starts from a
    slightly later printing is worth incomparably more than an act with no
    history at all, and this says which one you are reading.
    """
    other = basis_note_conflicts(note, own_eli or "") if applicable else []
    return Check(
        name="basis_note",
        label=CHECK_LABELS["basis_note"],
        passed=not other,
        applicable=applicable,
        value=float(len(other)),
        detail=(
            "nie dotyczy tego wydania" if not applicable
            else "podstawa wymienia wyłącznie ten akt" if not other
            else f"w podstawie opracowania są też: {', '.join(map(eli_citation, other))} — "
                 "to może nie być brzmienie z dnia ogłoszenia"
        ),
        items=other,
    )


def _check_unit_text(rows: Sequence[Mapping[str, Any]]) -> Check:
    by_parent = group_children(rows)
    empty = [
        r["citation"]
        for r in rows
        if r["unit_type"] in CONTENT_LEVEL
        and not by_parent.get(r["id"])
        and not (r["intro_text"] or r["text"] or r["outro_text"])
    ]
    return Check(
        name="unit_text",
        label=CHECK_LABELS["unit_text"],
        passed=not empty,
        value=float(len(empty)),
        detail="brak" if not empty else f"{len(empty)}, np. {', '.join(empty[:5])}",
        items=empty,
    )


def _check_footnote_refs(rows: Sequence[Mapping[str, Any]], known: set[int]) -> Check:
    import json

    referenced: set[int] = set()
    for row in rows:
        raw = row["footnote_refs"]
        if raw:
            referenced.update(json.loads(raw))
    dangling = sorted(referenced - known)
    return Check(
        name="footnote_refs",
        label=CHECK_LABELS["footnote_refs"],
        passed=not dangling,
        value=float(len(referenced)),
        detail=(
            f"wszystkie rozwiązane ({len(referenced)})"
            if not dangling
            else f"{len(dangling)} bez przypisu: {', '.join(map(str, dangling[:8]))}"
        ),
        items=[str(n) for n in dangling],
    )


def _check_unique_paths(rows: Sequence[Mapping[str, Any]]) -> Check:
    seen: set[str] = set()
    duplicates: list[str] = []
    for row in rows:
        path = row["path"]
        if path in seen:
            duplicates.append(path)
        seen.add(path)
    return Check(
        name="unique_paths",
        label=CHECK_LABELS["unique_paths"],
        passed=not duplicates,
        value=float(len(seen)),
        detail=(
            f"{len(seen)} z {len(rows)}"
            if not duplicates
            else (f"{plural(len(duplicates), 'powtórzenie', 'powtórzenia', 'powtórzeń')}, "
                  f"np. {', '.join(duplicates[:5])}")
        ),
        items=duplicates,
    )


def unaccounted_lines(doc: PdfDocument, source_lines: Sequence[SourceLine]) -> list[Difference]:
    """Each line of the PDF with no record at all, as a finding with its place (K4.1).

    `line_accounting` names them in its detail; here each also carries the box it
    stands in, so the file opens on the line itself and a card can show it beside
    the lines around it - the evidence a check that is only a number never had.
    """
    accounted = {ln.ordinal for ln in source_lines}
    return [
        Difference(
            unit_id=None, page=line.page, kind="unaccounted_line",
            source_text=line.text or "",
            stored_text="wiersz odczytany z pliku, którego importer nigdzie nie zapisał",
            line_x0=line.x0, line_y0=line.bbox_y0, line_x1=line.x1, line_y1=line.bbox_y1)
        for i, line in enumerate(doc.lines) if i not in accounted and (line.text or "").strip()
    ]


def _check_line_accounting(
    doc: PdfDocument, source_lines: Sequence[SourceLine], *, stale: bool = False
) -> Check:
    """Every line of the PDF must land in exactly one bucket.

    `orphan_lines` only judges lines that already made it into `source_lines`;
    a line the classifier hands a `kind` nobody's role mapping recognises never
    gets a `LineAssignment` at all, and would otherwise vanish before either
    check could see it - which is exactly how a formula's numerator used to be
    lost.  This walks `doc.lines` itself, so a line with no home at all fails
    it regardless of what produced the gap.  `stale` - see `_check_line_order`.
    """
    accounted = {ln.ordinal for ln in source_lines}
    missing = [i for i in range(len(doc.lines)) if i not in accounted]
    # Every missing line is named, by page - not five of them (K4.1).  The sample
    # in the sentence stays short; the list behind "szczegóły" is the whole of it.
    named = [f"s. {doc.lines[i].page}: wiersz bez rozliczenia „{doc.lines[i].text[:60]}”"
             for i in missing]
    sample = [f"s. {doc.lines[i].page}: {doc.lines[i].text[:40]}" for i in missing[:5]]
    # The same line, a different text (K4.2): what was stored came from an older
    # reading than the one the file gives today.  Said line by line, instead of
    # one remark that the text is old.
    today = {i: line.text for i, line in enumerate(doc.lines)}
    rewritten = [f"s. {ln.page}: wiersz zapisany inaczej, niż dziś odczytany: "
                 f"„{(ln.text or '')[:50]}” → „{today[ln.ordinal][:50]}”"
                 for ln in sorted(source_lines, key=lambda l: l.ordinal)
                 if ln.ordinal in today and (ln.text or "") != today[ln.ordinal]]
    detail = (
        f"{len(doc.lines)} z {len(doc.lines)} wierszy PDF rozliczonych"
        if not missing
        else f"{len(missing)} z {len(doc.lines)} bez żadnego rozliczenia: {'; '.join(sample)}"
    )
    if rewritten:
        detail = (f"{plural(len(rewritten), 'wiersz zapisany inaczej', 'wiersze zapisane inaczej', 'wierszy zapisanych inaczej')}"
                  f", niż dziś odczytane" + ("; " + detail if missing else ""))
    if (missing or rewritten) and stale:
        detail += _STALE_PROVENANCE_HINT
    problems = len(missing) + len(rewritten)
    return Check(
        name="line_accounting",
        label=CHECK_LABELS["line_accounting"],
        passed=not problems,
        value=float(len(doc.lines) - len(missing)),
        detail=detail,
        items=named + rewritten,
    )


def _flat(parts: Sequence[str]) -> str:
    """`squash`, with a raised index read as the digits it stands for.

    The PDF line says `398[4]` and the stored note `398⁴`; both are the
    index 4, and `squash` alone drops the superscript sign altogether.
    """
    return squash(["".join(SUPERSCRIPT_TO_PLAIN.get(ch, ch) for ch in part) for part in parts])


def _footnote_lines_above_the_text(source_lines: Sequence[SourceLine]) -> list[str]:
    """Footnote lines that stand higher on the page than the text itself (K7.5).

    A footnote is printed in the zone under the rule at the foot of its page.  A
    line the importer filed as one that stands above the lowest line of the body
    is something else - a running head, a heading, a stray glyph - and the
    wording check cannot see it, because the lines of a footnote are chosen by
    the same mechanism that builds its text.  Measured on the stored library:
    20 such lines in 12 of 15 affected texts; the other three are files whose
    letters are mis-encoded, where this is one more symptom of that.
    """
    low: dict[int, float] = {}
    notes: list[SourceLine] = []
    for ln in source_lines:
        if ln.y0 is None:
            continue
        if ln.role == "footnote":
            notes.append(ln)
        elif ln.role in _BODY_ROLES:
            low[ln.page] = min(ln.y0, low.get(ln.page, ln.y0))
    return [f"s. {ln.page}: {ln.text.strip()[:50]}" for ln in notes
            if ln.page in low and ln.y0 > low[ln.page] + 2]


_BODY_ROLES = frozenset({"text", "marker", "heading", "heading_title", "reattached",
                         "annex"})


def _check_footnote_text(
    footnotes: Sequence[Mapping[str, Any]], source_lines: Sequence[SourceLine]
) -> Check:
    """Every footnote must be exactly what its own lines say, and nothing else.

    `footnote_refs` only asks whether a reference has an addressee; it cannot
    catch a note contaminated by a line that drifted in from somewhere else - a
    formula's denominator, glued on because a sticky assembler took the last
    open note as the default home for any small type with no number of its own.
    """
    by_number: dict[int, list[SourceLine]] = {}
    for ln in source_lines:
        if ln.role == "footnote" and ln.note_number is not None:
            by_number.setdefault(ln.note_number, []).append(ln)
    mismatched: list[str] = []
    misplaced = _footnote_lines_above_the_text(source_lines)
    for footnote in footnotes:
        own_lines = sorted(by_number.get(footnote["number"], []), key=lambda l: l.ordinal)
        # A number split onto a row of its own (see `_assemble_footnotes`) is
        # provenance for accounting, not wording - the stored note text never
        # includes it either, the same as a `lead_ref` line's number never
        # reaches `PdfLine.text` in the first place.
        bare_marker = f"{footnote['number']})"
        own_lines = [ln for ln in own_lines if ln.text.strip() != bare_marker]
        rebuilt = " ".join(ln.text for ln in own_lines)
        if _flat([rebuilt]) != _flat([footnote["text"]]):
            mismatched.append(str(footnote["number"]))
    wording = (
        f"{len(footnotes)} z {len(footnotes)} zgodnych z własnymi wierszami"
        if not mismatched
        else (f"{plural(len(mismatched), 'przypis niezgodny', 'przypisy niezgodne', 'przypisów niezgodnych')}: "
              f"{', '.join(mismatched[:8])}")
    )
    if misplaced:
        wording += (f"; {plural(len(misplaced), 'wiersz przypisu stoi', 'wiersze przypisu stoją', 'wierszy przypisu stoi')}"
                    f" nad treścią strony, np. {misplaced[0]}")
    return Check(
        name="footnote_text",
        label=CHECK_LABELS["footnote_text"],
        passed=not mismatched and not misplaced,
        value=float(len(footnotes) - len(mismatched)),
        detail=wording,
        items=mismatched + misplaced,
    )


def _notice_differences(
    notices: Sequence[Notice], source_lines: Sequence[SourceLine]
) -> list[Difference]:
    """Turn each unrepresentable bit of the PDF into a reviewable finding.

    Attributed to the provision open at that point in the document - the
    nearest earlier line that did reach a unit - since the notice's own line
    reached none by definition.
    """
    by_ordinal: list[tuple[int, Any]] = sorted(
        (ln.ordinal, ln.unit_id) for ln in source_lines if ln.unit_id is not None
    )

    def owner_of(line_index: int | None) -> Any:
        owner = None
        for ordinal, unit_id in by_ordinal:
            if ordinal > (line_index if line_index is not None else -1):
                break
            owner = unit_id
        return owner

    # A stray line of small print is a footnote line that reached no note, and
    # `orphan_lines` reports exactly that (K21.3).  Reporting it here as well put
    # one defect in two checks with two verdicts to give; it belongs to the one
    # that can say where it should have gone.
    return [
        Difference(
            unit_id=owner_of(notice.line_index),
            page=notice.page,
            # What the importer wrote down is listed, not charged (K21.4): a
            # formula it collapsed or an annex it kept verbatim is for looking
            # at; only what it could not write at all stays a finding.
            kind="atypical_listed" if notice.kind in ("formula_block", "annex_table") else "atypical",
            source_text=notice.detail,
            stored_text="",
            line_x0=notice.bbox[0], line_y0=notice.bbox[1],
            line_x1=notice.bbox[2], line_y1=notice.bbox[3],
        )
        for notice in notices
        if notice.kind != "stray_small_type"
    ]


def _check_page_ranges(rows: Sequence[Mapping[str, Any]], page_count: int,
                       source_lines: Sequence[SourceLine] = ()) -> Check:
    bad = [
        r["citation"]
        for r in rows
        if r["page_from"]
        and not (1 <= r["page_from"] <= (r["page_to"] or r["page_from"]) <= page_count)
    ]
    # And the range must be the pages the provision's own lines stand on, and
    # take in the ranges of what is nested in it (K8.1) - a range that merely
    # fits inside the file says nothing about whether it is the right one.
    if source_lines:
        pages_of: dict[Any, list[int]] = {}
        for line in source_lines:
            if line.unit_id is not None:
                pages_of.setdefault(line.unit_id, []).append(line.page)
        children: dict[Any, list[Mapping[str, Any]]] = {}
        for r in rows:
            if field(r, "parent_id") is not None:
                children.setdefault(r["parent_id"], []).append(r)
        for r in rows:
            own = pages_of.get(r["id"])
            if not own or not r["page_from"] or r["citation"] in bad:
                continue
            first, last = r["page_from"], r["page_to"] or r["page_from"]
            nested = [c["page_to"] or c["page_from"] for c in children.get(r["id"], ()) if c["page_from"]]
            if first > min(own) or last < max(own + nested):
                bad.append(r["citation"])
    return Check(
        name="page_ranges",
        label=CHECK_LABELS["page_ranges"],
        passed=not bad,
        value=float(page_count),
        detail=(
            f"w granicach 1–{page_count}"
            if not bad
            else f"{len(bad)} poza zakresem, np. {', '.join(bad[:5])}"
        ),
        items=bad,
    )


def article_findings(doc: PdfDocument, rows: Sequence[Mapping[str, Any]]) -> list[Difference]:
    """One finding per article defect, by class (K9.6).

    The recount used to say "2 headers without an article" and nothing about *why*.
    The classes: a header in the file with no article stored (`article_missing`, with
    the subclass in the sentence - glued behind a sentence, behind a bracket, or
    simply not opened); an article stored with no header in the file
    (`article_no_header`); and a header a quotation held back (`article_quoted`), which is explained - it belongs to the act being quoted, not to this one.
    """
    found, glued, quoted = _article_headers(doc)
    stored = {r["number_raw"] for r in rows if r["unit_type"] == "article"}
    by_number = {}
    for line in doc.lines:
        if line.kind != "body":
            continue
        match = ARTICLE_RE.match(_BRACKET_BEFORE_HEADER.sub("", line.text.strip()))
        if match:
            by_number.setdefault(match.group("num"), line)
    out: list[Difference] = []

    def difference(kind: str, number: str, line, said: str) -> Difference:
        return Difference(
            unit_id=None, page=line.page if line is not None else 0, kind=kind,
            source_text=(line.text if line is not None else f"Art. {number}."), stored_text=said,
            line_x0=getattr(line, "x0", None), line_y0=getattr(line, "bbox_y0", None),
            line_x1=getattr(line, "x1", None), line_y1=getattr(line, "bbox_y1", None))

    for number in sorted(found - stored, key=lambda n: number_sort_key("article", n)):
        line = by_number.get(number)
        if number in glued:
            why = f"nagłówek przyklejony do poprzedniego zdania („…{glued[number][-30:]}”)"
        elif line is not None and line.text.lstrip()[:1] in "[<":
            why = "nagłówek w nawiasie zmiany, którego program nie otworzył"
        else:
            why = "nagłówek, przy którym program nie otworzył artykułu"
        out.append(difference("article_missing", number, line, f"art. {number}: {why}"))
    for number in sorted(stored - found, key=lambda n: number_sort_key("article", n)):
        if number and number in {"", None}:
            continue
        out.append(difference("article_no_header", number, None,
                              f"art. {number} jest zapisany, a w pliku nie ma jego nagłówka"))
    seen = set()
    for number, page, text in quoted:
        if (number, page) in seen:
            continue
        seen.add((number, page))
        out.append(Difference(unit_id=None, page=page, kind="article_quoted", source_text=text,
                              stored_text=f"nagłówek art. {number} stoi w cytacie z ustawy zmienianej"))
    return out
