"""A bracket alone on its line belongs to the provision on the line after it.

The Ordynacja of 2026-09-09 prints the old art. 86a as `[` on a line of its
own and `Art. 86a. § 1. …` on the next, then the wording taking effect on
1.10.2026 as `< Art. 86a. § 1. …`.  The old article got no bracket of its own,
so the new one - the same number - was taken for a repeat, turned down and
filed under the last point of the old article, with every paragraph after it.
"""

from __future__ import annotations

from conftest import build, find, line

#: The columns of the Ordynacja of 2026 (s. 48): ustęp and litera 82, punkt 57, tiret 106 and its text 126.
REAL_LADDER = [57.0, 82.0, 106.0, 126.0]


def articles(root):
    return [(u.number, u.bracket) for u in root.walk() if u.unit_type == "article"]


def test_a_wording_in_force_printed_after_a_lone_bracket_and_the_wording_to_come_are_two_articles():
    root = build([
        line(244, "Rozdział 11a", centered=True),
        line(176, "Informacje o schematach podatkowych", centered=True),
        line(97, "["),
        line(97, "Art. 86a. § 1. Ilekroć w niniejszym rozdziale jest mowa o:"),
        line(120, "1) innej cesze rozpoznawczej – rozumie się przez to właściwość;"),
        line(97, "§ 10. Minister ogłasza w drodze obwieszczenia:"),
        line(120, "1) listę krajów,"),
        line(120, "2) dzień przyjęcia wykazu – w terminie 7 dni od dnia przyjęcia tego wykazu.]"),
        line(97, "< Art. 86a. § 1. Przepisy niniejszego rozdziału mają zastosowanie do uzgodnień."),
        line(97, "§ 2. Ilekroć w niniejszym rozdziale jest mowa o:"),
        line(120, "1) cesze rozpoznawczej – rozumie się przez to typową właściwość;"),
        line(120, "2) czynnościach wspomagających – rozumie się przez to pomoc;"),
    ])
    assert articles(root) == [("86a", "traci_moc"), ("86a", "wejdzie_w_zycie")]


def test_the_paragraphs_of_the_wording_to_come_are_not_filed_under_the_old_article():
    root = build([
        line(97, "["),
        line(97, "Art. 86a. § 1. Stare brzmienie."),
        line(97, "§ 2. Drugi paragraf starego.]"),
        line(97, "< Art. 86a. § 1. Nowe brzmienie."),
        line(97, "§ 2. Drugi paragraf nowego."),
    ])
    old, new = [u for u in root.walk() if u.unit_type == "article"]
    assert [c.number for c in old.children] == ["1", "2"]
    assert [c.number for c in new.children] == ["1", "2"]
    assert "Nowe brzmienie" not in " ".join(filter(None, (c.text for c in old.children)))


def test_a_lone_bracket_before_text_that_opens_nothing_stays_text_of_the_open_unit():
    root = build([
        line(97, "Art. 1. Zdanie, które się zaczyna"),
        line(97, "["),
        line(97, "dokończone słowami w nawiasie]."),
    ])
    article = find(root, "art. 1")
    assert "[" in (article.text or "")
    assert article.bracket == ""


def test_the_line_holding_the_bracket_is_accounted_to_the_provision_it_fences():
    from helpers.pdf import built
    lines = [line(97, "["), line(97, "Art. 86a. § 1. Treść.")]
    _root, builder = built(lines)
    roles = [(a.role, a.unit.unit_type if a.unit else None) for a in builder.assignments]
    assert roles[0][1] in ("article", "paragraph")


def test_a_dzial_that_prints_only_the_repealed_note_is_marked_repealed():
    root = build([
        line(97, "Art. 20. Do czasu rozstrzygnięcia sporu organ podejmuje czynności."),
        line(234, "DZIAŁ IIA", centered=True),
        line(57, "(uchylony)"),
        line(234, "DZIAŁ IIB", centered=True),
        line(223, "Współdziałanie", centered=True),
    ])
    divisions = {u.number: u for u in root.walk() if u.unit_type == "division"}
    assert divisions["IIA"].text == "(uchylony)"
    assert divisions["IIA"].status == "repealed"
    assert divisions["IIB"].status == "in_force"


def test_a_paragraph_number_broken_off_a_reference_is_not_a_paragraph_of_its_own():
    """Art. 282a of the Ordynacja: `z zastrzeżeniem` / `§ 2.` / `§ 2. Przepisu § 1 …`."""
    root = build([
        line(97, "Art. 282a. § 1. W zakresie spraw rozstrzygniętych decyzją ostateczną organu"),
        line(71, "podatkowego kontrola podatkowa nie może być ponownie wszczęta, z zastrzeżeniem"),
        line(71, "§ 2."),
        line(97, "§ 2. Przepisu § 1 nie stosuje się, jeżeli kontrola podatkowa jest niezbędna dla"),
        line(71, "przeprowadzenia postępowania w:"),
        line(71, "1) sprawie stwierdzenia nieważności;"),
        line(71, "2) sprawie stwierdzenia nadpłaty."),
    ])
    article = find(root, "art. 282a")
    assert [c.number for c in article.children] == ["1", "2"]
    assert article.children[0].text.endswith("z zastrzeżeniem § 2.")
    assert article.children[1].intro_text.startswith("Przepisu § 1 nie stosuje się")


def test_a_tiret_that_wraps_back_to_its_dash_column_keeps_its_own_sentence():
    """Art. 86a § 1 pkt 13 lit. f tiret 3: the lines after "oraz" stand under the dash."""
    root = build([
        line(82, "Art. 86a. § 1. Ilekroć w rozdziale jest mowa o:"),
        line(57, "13) innej cesze – uzgodnienie, w którym:"),
        line(82, "f) występuje nieprzejrzysta struktura, w tym:"),
        line(106, "– które są zarejestrowane,"),
        line(126, "konstrukcji lub struktur prawnych"),
        line(106, "– jeżeli nie można wskazać beneficjenta rzeczywistego osób prawnych oraz"),
        line(106, "jednostek organizacyjnych niemających osobowości prawnej, konstrukcji"),
        line(106, "lub struktur prawnych, w rozumieniu przepisów ustawy,"),
        line(82, "g) wykorzystuje wprowadzone jednostronnie uproszczenie;"),
    ], REAL_LADDER)
    letter = find(root, "art. 86a § 1 pkt 13 lit. f")
    assert not letter.outro_text
    last = letter.children[-1]
    assert "jednostek organizacyjnych" in last.text and last.text.endswith("ustawy,")
    assert find(root, "art. 86a § 1 pkt 13 lit. g") is not None


def test_a_common_part_after_a_tiret_that_ended_its_sentence_is_still_a_common_part():
    root = build([
        line(82, "Art. 86a. § 1. Ilekroć w rozdziale jest mowa o:"),
        line(57, "13) innej cesze – uzgodnienie, w którym:"),
        line(82, "f) występuje nieprzejrzysta struktura, w tym:"),
        line(106, "– które są zarejestrowane;"),
        line(126, "konstrukcji lub struktur prawnych"),
        line(106, "– jeżeli nie można wskazać beneficjenta rzeczywistego osób prawnych;"),
        line(106, "w zakresie przewidzianym ustawą."),
        line(82, "g) wykorzystuje wprowadzone jednostronnie uproszczenie;"),
    ], REAL_LADDER)
    letter = find(root, "art. 86a § 1 pkt 13 lit. f")
    assert letter.outro_text and letter.outro_text.startswith("w zakresie przewidzianym")
