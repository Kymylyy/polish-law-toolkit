"""Facts about real acts, checked by a person, that a regression must not break.

Each `KnownFact` pins one small, verifiable claim about a real consolidated
text - the first article's number, how many articles it has, a phrase that
must be somewhere in it, a pattern that must be nowhere in it - to the exact
PDF that was open when the claim was checked (`sha256`). A change to the
parser that breaks the claim shows up in `pytest`, on the same run as
everything else, instead of waiting for the next audit or a person noticing
during a manual comparison.

A fact whose PDF is not on this machine, or whose `sha256` no longer matches
what is on disk (the Kancelaria republished it), is skipped rather than
failed - `data/cache` is a cache, not a fixture, and can legitimately be
smaller, or newer, than what was checked when a fact was written.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from ..parsing.model import Unit

#: `<publisher>/<year>/<position>` under here, matching `EliClient._cache_dir_for`.
CACHE_ROOT = Path(__file__).resolve().parents[2] / "data" / "cache"


@dataclass(frozen=True, slots=True)
class KnownFact:
    """One human-checked claim about one PDF.

    `eli` (e.g. ``"DU/1991/350"``) and `text_type` (``"O"``, ``"U"``, ``"I"``)
    locate the file under `CACHE_ROOT`; `sha256` pins the exact copy the claim
    was checked against. Exactly one of the five claim fields is set - see
    `check_fact` for how each is read.
    """

    eli: str
    text_type: str
    sha256: str
    note: str
    first_article: str | None = None
    article_count: int | None = None
    #: (citation, fragment) - the fragment must appear somewhere in that
    #: unit's own wording (heading excluded: a heading is not wording).
    unit_text_contains: tuple[str, str] | None = None
    #: A fragment that must appear somewhere in *some* unit's wording -
    #: for a fact known only by its own words, not by which unit carries
    #: it (a cross-reference list split across changes, say), where
    #: pinning a citation would be guessing rather than checking.
    anywhere_contains: str | None = None
    #: A regex that must match nowhere in any unit's heading or wording -
    #: for page furniture (a Dziennik Ustaw running head, a page number)
    #: that must never end up inside a provision.
    nowhere_matches: str | None = None
    #: Articles that must exist as articles of their own, by number - for a
    #: loss the other claims would not notice, such as the Ordynacja's 86a-86o,
    #: which stood behind a bracket and vanished with every count green.
    articles_present: tuple[str, ...] | None = None
    #: (citation, how many units carry it).  Two for a provision Kancelaria
    #: Sejmu prints twice, the wording in "[ ]" and the one in "< >": they are
    #: sibling units under one citation, not one unit swallowing the other.
    copies: tuple[str, int] | None = None


def resolve_file(fact: KnownFact, cache_root: Path = CACHE_ROOT) -> Path | None:
    """Where `fact`'s PDF would be on disk, or `None` if it is not there."""
    act_dir = cache_root / fact.eli
    if not act_dir.is_dir():
        return None
    matches = sorted(act_dir.glob(f"{fact.text_type}_*.pdf"))
    return matches[0] if matches else None


def matches_disk(fact: KnownFact, path: Path) -> bool:
    """Whether the file at `path` is still the one the fact was checked against."""
    return hashlib.sha256(path.read_bytes()).hexdigest() == fact.sha256


def _flatten(unit: Unit) -> Iterable[Unit]:
    yield unit
    for child in unit.children:
        yield from _flatten(child)


def check_fact(fact: KnownFact, root: Unit) -> None:
    """Assert `fact` against a tree read from the PDF it names.

    Raises `AssertionError`, with `fact.note` in the message, on failure.
    """
    units = list(_flatten(root))
    if fact.first_article is not None or fact.article_count is not None:
        articles = [u for u in units if u.unit_type == "article"]
        if fact.first_article is not None:
            assert articles, f"{fact.note}: brak artykułów"
            assert articles[0].number == fact.first_article, (
                f"{fact.note}: pierwszy artykuł to {articles[0].number!r}, "
                f"oczekiwano {fact.first_article!r}")
        if fact.article_count is not None:
            assert len(articles) == fact.article_count, (
                f"{fact.note}: {len(articles)} artykułów, oczekiwano {fact.article_count}")
    if fact.unit_text_contains is not None:
        citation, fragment = fact.unit_text_contains
        hit = next((u for u in units if u.citation == citation), None)
        assert hit is not None, f"{fact.note}: brak jednostki {citation}"
        text = " ".join(part for part in (hit.intro_text, hit.text, hit.outro_text) if part)
        assert fragment in text, f"{fact.note}: {citation} nie zawiera {fragment!r}"
    if fact.anywhere_contains is not None:
        found = any(
            fact.anywhere_contains in part
            for unit in units
            for part in (unit.intro_text, unit.text, unit.outro_text)
            if part
        )
        assert found, f"{fact.note}: {fact.anywhere_contains!r} nie znaleziono w żadnej jednostce"
    if fact.articles_present is not None:
        have = {u.number for u in units if u.unit_type == "article"}
        missing = [n for n in fact.articles_present if n not in have]
        assert not missing, f"{fact.note}: brak artykułów {', '.join(missing)}"
    if fact.copies is not None:
        citation, expected = fact.copies
        found_copies = sum(1 for u in units if u.citation == citation)
        assert found_copies == expected, (
            f"{fact.note}: {citation} występuje {found_copies}×, oczekiwano {expected}×")
    if fact.nowhere_matches is not None:
        pattern = re.compile(fact.nowhere_matches)
        for unit in units:
            for part in (unit.heading, unit.intro_text, unit.text, unit.outro_text):
                if part and pattern.search(part):
                    raise AssertionError(
                        f"{fact.note}: wzorzec {fact.nowhere_matches!r} znaleziony w "
                        f"{unit.citation or unit.unit_type}: {part!r}")


#: Seeded from acts already in `data/cache` on this machine, verified against
#: the working tree at the point each fact was added - not from an audit
#: report, so a fact here is only ever as old as its own `git blame`.
FACTS: list[KnownFact] = [
    KnownFact(
        eli="DU/1989/175", text_type="O",
        sha256="c3cad0914509d0890e7069b7260d02d8473b33e444a8a53bf92bdef83fdb4efa",
        note="DU/1989/175 (O): 65 artykułów, pierwszy to art. 1",
        first_article="1", article_count=65,
    ),
    KnownFact(
        eli="DU/1989/175", text_type="O",
        sha256="c3cad0914509d0890e7069b7260d02d8473b33e444a8a53bf92bdef83fdb4efa",
        note="DU/1989/175 (O): winieta Dziennika Ustaw nie trafia do treści przepisów",
        nowhere_matches=r"Dziennik Ustaw Nr",
    ),
    KnownFact(
        eli="DU/1991/350", text_type="O",
        sha256="29389cc5cb8c522dedc92dd7f1e28461798a676c951fc56b7603e3a36b1c5089",
        note="DU/1991/350 (O), ustawa o podatku dochodowym od osób fizycznych: "
             "58 artykułów, pierwszy to art. 1",
        first_article="1", article_count=58,
    ),
    KnownFact(
        eli="DU/1991/350", text_type="O",
        sha256="29389cc5cb8c522dedc92dd7f1e28461798a676c951fc56b7603e3a36b1c5089",
        note="DU/1991/350 (O) art. 1: przedmiot ustawy",
        unit_text_contains=(
            "art. 1",
            "Ustawa reguluje opodatkowanie podatkiem dochodowym dochodów osób fizycznych.",
        ),
    ),
    KnownFact(
        eli="DU/1993/50", text_type="O",
        sha256="63c10ada58e0e0dd46cace1babdd515d90ab507a35ca06c597d8cb24806f25e5",
        note="DU/1993/50 (O): 44 artykuły, pierwszy to art. 1",
        first_article="1", article_count=44,
    ),
    KnownFact(
        eli="DU/2026/622", text_type="U",
        sha256="7712afcc9568cd033e9f11c5fe41c45c156944f99be7f4d1785d48cf33087cba",
        note="DU/2026/622 (U), art. 119zt pkt 6a: odesłanie do dwóch pozycji "
             "Dziennika Ustaw z 2026 r. dopisanych na końcu wyliczenia",
        anywhere_contains="poz. 187 i 421);",
    ),
    KnownFact(
        eli="DU/1997/926", text_type="U",
        sha256="4025e1ce8eabef447bbf8215639919e233d32aa35166398479ea9116c7f53604",
        note="DU/1997/926 (U), Ordynacja podatkowa: rozdział o schematach podatkowych "
             "ma art. 86a-86o jako osobne artykuły (K9.1; nagłówki w nawiasie, ze spacją, "
             "po obcym tekście)",
        articles_present=("86a", "86b", "86c", "86d", "86da", "86e", "86f", "86g", "86h",
                          "86i", "86ia", "86j", "86k", "86l", "86m", "86n", "86na", "86o"),
    ),
    KnownFact(
        eli="DU/1997/926", text_type="U",
        sha256="4025e1ce8eabef447bbf8215639919e233d32aa35166398479ea9116c7f53604",
        note="DU/1997/926 (U), Ordynacja podatkowa: art. 299c jest wydrukowany trzy razy "
             "([stare] i dwa <nowe>, bo dwie zmiany wchodzą w różnych dniach) i ma trzy "
             "jednostki o tym samym numerze (N1, K6.3)",
        copies=("art. 299c", 3),
    ),
    KnownFact(
        eli="DU/1997/926", text_type="U",
        sha256="4025e1ce8eabef447bbf8215639919e233d32aa35166398479ea9116c7f53604",
        note="DU/1997/926 (U), Ordynacja podatkowa: komunikat błędu Worda „Nie znaleziono "
             "żadnych pozycji spisu treści.” z warstwy tekstowej nie trafia do żadnego przepisu (K17.2)",
        nowhere_matches=r"Nie znaleziono żadnych pozycji spisu treści",
    ),
    KnownFact(
        eli="DU/1993/482", text_type="U",
        sha256="7c9afd10cd1153f3b036e9651156e91ddf34ec9f913a6635223240196c6755e3",
        note="DU/1993/482 (U), CIT t.j. 1993: tabela stawek amortyzacji w załączniku jest "
             "treścią załącznika, a nie przypisami bez numeru (K3.1; podpis załącznika w nawiasie)",
        anywhere_contains="Lokale mieszkalne",
    ),
    KnownFact(
        eli="DU/2012/361", text_type="U",
        sha256="16c32370fc06e4aa1f3c58972561c0fd15bcd7ad7d68911e8a72286420e0471a",
        note="DU/2012/361 (U), PIT t.j. 2012: art. 25a ust. 1 ma dwa brzmienia ([ ] i < >), "
             "a art. 25a ust. 1a jest osobnym przepisem, nie częścią pkt 6 ust. 1 (N1, K6.3)",
        copies=("art. 25a ust. 1", 2),
    ),
    KnownFact(
        eli="DU/2012/361", text_type="U",
        sha256="16c32370fc06e4aa1f3c58972561c0fd15bcd7ad7d68911e8a72286420e0471a",
        note="DU/2012/361 (U), PIT t.j. 2012: art. 25a ust. 1a istnieje i zaczyna się od "
             "dokumentacji za rok następny",
        unit_text_contains=("art. 25a ust. 1a", "Podatnicy, o których mowa w ust. 1 pkt 1"),
    ),
    KnownFact(
        eli="DU/2021/408", text_type="U",
        sha256="1e08d60bc7a77927c1bf62970347d71405866b03977177792d6f68022e4ebc54",
        note="DU/2021/408 (U), KKS: cytat otwarty w § 30d w nawiasie nie połyka nagłówków "
             "działu II i rozdziału 6, więc art. 53 § 41 kończy się na „przyjęte.” (K10.3, K10.4)",
        unit_text_contains=("art. 53 § 41", "zgłoszenie to zostało przyjęte."),
    ),
    KnownFact(
        eli="DU/2011/626", text_type="U",
        sha256="100f63dcb14c47d8aa83d96c95465cca94c0deb754dea961789c9618a01cd2f7",
        note="DU/2011/626 (U), akcyza t.j. 2011: odsyłacz „1)” z tytułu ustawy nie tworzy "
             "punktu na szczycie drzewa (K7.3, K11.3)",
        copies=("pkt 1", 0),
    ),
    KnownFact(
        eli="DU/2013/186", text_type="U",
        sha256="e22dfd3871712f11c203c8971fcd1411b263b6b41bb87dcde8f9eae4fe1b142d",
        note="DU/2013/186 (U), KKS: art. 125 § 4 kończy się na odesłaniu „art. 24 § 5.”, "
             "przeniesionym do nowego wiersza, a nie otwiera drugiego § 5 (K14.2)",
        unit_text_contains=("art. 125 § 4", "art. 24 § 5."),
    ),
    KnownFact(
        eli="DU/2020/722", text_type="U",
        sha256="cfa6147b46be8b07518b97bc57fe0ee99d741b83367fbc7fe74063c1d98886d3",
        note="DU/2020/722 (U), akcyza: art. 77 ust. 1 i 2 stoją razem w jednym nawiasie „[…]” "
             "(wersja tracąca moc) i oba są przepisami, a nie tekstem art. 77 (K11.6)",
        unit_text_contains=("art. 77 ust. 1", "uproszczonego dokumentu towarzyszącego"),
    ),
    KnownFact(
        eli="DU/2023/1570", text_type="U",
        sha256="f19ce92cf3aa3e48fe4a522de3ad1b30b249ef2a2f15915ef92cc47a1c6bcbda",
        note="DU/2023/1570 (U), VAT 2023: art. 106nd ust. 2 pkt 8a stoi po „< ” z odstępem i "
             "jest punktem, a nie tracą go nawias z odstępem (K11.6)",
        unit_text_contains=("art. 106nd ust. 2 pkt 8a", "identyfikatora zbiorczego"),
    ),
    KnownFact(
        eli="DU/2004/535", text_type="O",
        sha256="1338f4016b7e2d0a0cad38af78dab8b0edad2612d883e96345bf16677c1c517a",
        note="DU/2004/535 (O), VAT 2004: czcionka z błędnie zakodowanymi literami jest czytana "
             "z mapą — „spółdzielcze”, a nie „spó∏dzielcze” (K15.2)",
        anywhere_contains="spółdzielcze",
    ),
    KnownFact(
        eli="DU/2004/535", text_type="O",
        sha256="1338f4016b7e2d0a0cad38af78dab8b0edad2612d883e96345bf16677c1c517a",
        note="DU/2004/535 (O), VAT 2004: żadna litera „∏” nie zostaje w treści przepisów (K15.2)",
        nowhere_matches="∏",
    ),
    KnownFact(
        eli="DU/1992/86", text_type="U",
        sha256="c717ef074406d617ce3c6ba29e12b9499f55eaffcc6fce03c2c3ce089dedd4c0",
        note="DU/1992/86 (U), CIT: „– w części niezaliczonej…” to część wspólna art. 15 ust. 1k, a jego ciąg dalszy „przychodów.” nie wyciąga jej do pkt 2 (K22)",
        unit_text_contains=("art. 15 ust. 1k", "do kosztów uzyskania przychodów."),
    ),
    KnownFact(
        eli="DU/1992/86", text_type="U",
        sha256="c717ef074406d617ce3c6ba29e12b9499f55eaffcc6fce03c2c3ce089dedd4c0",
        note="DU/1992/86 (U), CIT: myślnik w środku zdania w art. 9 ust. 1f nie otwiera tiretu, zdanie „…miejsca siedziby. W przypadku gdy…” jest jedno (K22)",
        unit_text_contains=("art. 9 ust. 1f", "według miejsca siedziby. W przypadku gdy nie jest możliwe"),
    ),
    KnownFact(
        eli="DU/1992/86", text_type="U",
        sha256="c717ef074406d617ce3c6ba29e12b9499f55eaffcc6fce03c2c3ce089dedd4c0",
        note="DU/1992/86 (U), CIT: wzór i legenda po „– poniesionych…” są częścią wspólną art. 24ca ust. 3 pkt 4, nie lit. c (K22)",
        unit_text_contains=("art. 24ca ust. 3 pkt 4", "w którym poszczególne symbole oznaczają"),
    ),
    KnownFact(
        eli="DU/1992/86", text_type="U",
        sha256="c717ef074406d617ce3c6ba29e12b9499f55eaffcc6fce03c2c3ce089dedd4c0",
        note="DU/1992/86 (U), CIT: tiret bez dwukropka przed nim, ale z wcięciem wiszącym, jest tiretem (art. 12 ust. 4 pkt 15 lit. c) (K22)",
        unit_text_contains=("art. 12 ust. 4 pkt 15 lit. c tiret 1", "wierzytelności z tytułu kredytów (pożyczek)"),
    ),
    KnownFact(
        eli="DU/2004/535", text_type="U",
        sha256="5615b93c066d6ef32368de320d382e537f7ea86f6309aa688a8b99620ba879c3",
        note="DU/2004/535 (U), VAT: „– w kwocie otrzymanej na rachunek VAT…” to część wspólna art. 108a ust. 6 (K22)",
        unit_text_contains=("art. 108a ust. 6", "– w kwocie otrzymanej na rachunek VAT"),
    ),
    KnownFact(
        eli="DU/2000/959", text_type="U",
        sha256="574a828b34f84fc42fcccb98522cc73a1bf223701a23050de06d17cefaae0ec2",
        note="DU/2000/959 (U), PCC: „zakładowego;” z utraconym wcięciem zostaje przy pkt 1 art. 6 ust. 9 (strażnik K22)",
        unit_text_contains=("art. 6 ust. 9 pkt 1", "kapitału zakładowego;"),
    ),
]
