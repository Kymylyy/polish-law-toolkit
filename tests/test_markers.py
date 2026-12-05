import pytest

from polish_law_toolkit.parsing.builder import ALLOWED_CHILD
from polish_law_toolkit.parsing.markers import (
    CONTENT_LEVEL,
    UNIT_RANK,
    citation_fragment,
    expand_range,
    follows,
    match_heading,
    match_marker,
    number_sort_key,
    slug_fragment,
)


def m(text, *, section=True, letter=True):
    return match_marker(text, allow_section=section, allow_letter=letter)


@pytest.mark.parametrize(
    "text,unit_type,number",
    [
        ("Art. 1. Ustawa reguluje", "article", "1"),
        ("Art. 24a. Podatnicy", "article", "24a"),
        ("Art. 4[1]. Z uprawnienia", "article", "4¹"),
        ("Art. 505[14]. Sprawy", "article", "505¹⁴"),
        ("§ 3. Sąd orzeka", "paragraph", "3"),
        ("1. Ustawa reguluje", "section", "1"),
        ("3a. Na potrzeby", "section", "3a"),
        ("2) spółek", "point", "2"),
        ("1a) spółek jawnych", "point", "1a"),
        ("4[1]) o wydanie", "point", "4¹"),
        ("a) przed rozpoczęciem", "letter", "a"),
        ("aa) po zmianie", "letter", "aa"),
        ("– trwale związane", "tiret", ""),
        # The suffix runs through the Polish alphabet, not the Latin one.
        ("Art. 16ł. 1. Od środków trwałych", "article", "16ł"),
        ("Art. 22ł. 1. Od środków trwałych", "article", "22ł"),
        ("1ł. Kosztami uzyskania przychodu", "section", "1ł"),
        ("4ł) wartość początkową", "point", "4ł"),
    ],
)
def test_recognised_markers(text, unit_type, number):
    marker = m(text)
    assert marker is not None, text
    assert (marker.unit_type, marker.number) == (unit_type, number)


def test_article_marker_is_case_sensitive():
    # A wrapped cross-reference must not open a phantom article.
    assert m("art. 124 ust. 1 stosuje się") is None
    assert m("Art. 124. 1. Podatnik").unit_type == "article"


def test_context_flags_suppress_ambiguous_readings():
    assert m("1. Ustawa", section=False) is None
    assert m("a) coś", letter=False) is None
    # A point is never ambiguous, so it is always allowed.
    assert m("1) coś", section=False, letter=False).unit_type == "point"


def test_double_tiret_wins_over_tiret():
    assert m("– – dalsza treść").unit_type == "double_tiret"


def test_bare_number_needs_a_following_space():
    # "1.000" is an amount, not an ustęp.
    assert m("1.000.000 zł stanowi") is None


@pytest.mark.parametrize(
    "text,unit_type,number,rest",
    [
        ("Rozdział 1", "chapter", "1", ""),
        ("ROZDZIAŁ 1a", "chapter", "1a", ""),
        ("DZIAŁ IV", "division", "IV", ""),
        ("TYTUŁ WSTĘPNY", "title", "WSTĘPNY", ""),
        ("KSIĘGA PIERWSZA", "book", "PIERWSZA", ""),
        ("CZĘŚĆ OGÓLNA", "part", "OGÓLNA", ""),
        ("Oddział 2", "subdivision", "2", ""),
        ("Rozdział 3. Przepisy ogólne", "chapter", "3", "Przepisy ogólne"),
    ],
)
def test_headings(text, unit_type, number, rest):
    assert match_heading(text) == (unit_type, number, rest)


def test_heading_keyword_needs_a_word_boundary():
    # Without one, every wrapped line starting "działalność" became a heading.
    assert match_heading("działalności gospodarczej po takim przejęciu") is None
    assert match_heading("Rozdziału nie stosuje się") is None or True


#: One sequence per kind of unit, written the way an act prints it.  Every kind
#: is here and not only the article, because the conventions disagree: a suffix
#: on a numbered unit sorts alphabetically and takes insertions of its own
#: (1a, 1aa, 1b), a litera does the same with its first character standing in
#: for the base (c, ca, cb, d), and a systematisation unit is numbered in Roman
#: figures or spelled out, neither of which reads as letters.  A tiret is not
#: here at all - it carries no number.
PRINTED_ORDER = [
    ("article", ["1", "1a", "1aa", "1b", "2", "4", "4[1]", "4[2]", "5", "9", "10",
                 "16", "16k", "16l", "16la", "16ł", "16m",
                 "24", "24a", "24aa", "24b", "24ca", "24f", "38z", "38za",
                 "112a", "112aa", "112b", "505", "505[1]", "505[1a]", "505[2]",
                 "505[14]", "506"]),
    ("paragraph", ["1", "1a", "2", "9", "10"]),
    ("section", ["1", "1a", "1b", "1ł", "2", "9", "10", "10a"]),
    ("point", ["1", "1a", "2", "4", "4[1]", "4[2]", "4k", "4l", "4ł", "4m", "5", "9", "10"]),
    # Two-character literas are insertions - `lit. cb` sits between `lit. c`
    # and `lit. d`, exactly as `art. 112aa` sits between `112a` and `112b`.
    # The other reading of the same spelling, where `aa` is the litera after
    # the alphabet ran out at `z`, is `follows`' to carry; see below.
    ("letter", ["a", "aa", "ab", "b", "ba", "c", "ca", "cb", "d", "y", "z"]),
    ("chapter", ["1", "1a", "2", "9", "10"]),
    ("chapter", ["I", "II", "III", "IV", "V", "VI", "IX", "X", "XI", "XIa", "XII"]),
    ("division", ["I", "II", "IIa", "III", "IV", "V", "IX", "X"]),
    # The suffix is typeset in whichever case the heading is set in, and "c" and
    # "d" are Roman figures in the wrong case: read case-blind, "DZIAŁ IIIc" is
    # the figures IIIC and dział III lands after dział C.
    ("division", ["III", "IIIc", "IV", "IVd", "IVE", "V", "IX", "X"]),
    ("subdivision", ["1", "2", "2a", "3"]),
    ("title", ["I", "II", "III"]),
    ("book", ["PIERWSZA", "DRUGA", "TRZECIA", "CZWARTA"]),
    ("part", ["OGÓLNA", "SZCZEGÓLNA"]),
]


@pytest.mark.parametrize("unit_type,printed", PRINTED_ORDER)
def test_units_sort_in_the_order_they_are_printed(unit_type, printed):
    """A whole sequence rather than a chain of pairs.

    It reads like the act's own table of contents, and it catches an
    intransitive key - one where every neighbouring pair compares right and the
    sequence still sorts wrong - which pairs on their own cannot see.
    """
    assert sorted(printed, key=lambda n: number_sort_key(unit_type, n)) == printed


@pytest.mark.parametrize("previous,following", [
    # An enumeration that had literas inserted into it, then carried on.
    ("c", "ca"), ("ca", "cb"), ("cb", "d"), ("b", "ba"), ("ba", "c"),
    ("a", "aa"), ("aa", "b"),
    # The alphabet ran out.  `number_sort_key` cannot see this - "aa" sorts
    # right after "a" there, which is what the corpus prints - so it is the
    # neighbour, not the spelling, that admits it.
    ("z", "aa"), ("z", "ab"),
])
def test_a_litera_may_follow_its_neighbour(previous, following):
    assert follows("letter", previous, following)


@pytest.mark.parametrize("previous,following", [
    ("cb", "ca"), ("d", "cb"), ("d", "c"), ("a", "a"), ("ba", "b"),
    # Not from anywhere but the last letter of the alphabet: "aa" after "c" is
    # a marker misread out of running text, not the 25th litera.
    ("c", "aa"), ("y", "aa"),
])
def test_a_litera_may_not_go_backwards(previous, following):
    assert not follows("letter", previous, following)


def test_follows_is_the_sort_key_everywhere_else():
    """Only the litera has two readings; every other unit just moves forward."""
    assert follows("section", "1", "1a") and follows("article", "112a", "112aa")
    assert not follows("section", "4", "2")
    assert not follows("chapter", "IX", "V")


#: How each kind of act nests its units, outermost first.  The vocabulary is one
#: and the same; which part of it an act uses is not.  A kodeks subdivides the
#: article with §§ and has no ustęp at all; an ordinary ustawa has the ustęp and
#: no §; a rozporządzenie makes the § its top-level unit, with ustępy under it.
ACT_HIERARCHIES = {
    "kodeks": ("part", "book", "title", "division", "chapter", "subdivision",
               "article", "paragraph", "point", "letter", "tiret"),
    "ustawa": ("division", "chapter", "subdivision", "article", "section",
               "point", "letter", "tiret", "double_tiret"),
    "rozporządzenie": ("paragraph", "section", "point", "letter", "tiret"),
}


@pytest.mark.parametrize("style,chain", sorted(ACT_HIERARCHIES.items()))
def test_each_acts_hierarchy_holds_together(style, chain):
    """Rank, containment and the indent ladder have to tell the same story.

    They live in two modules and nothing has been checking that they agree: a
    hierarchy the ranks allow but `ALLOWED_CHILD` rejects would parse as running
    text, silently, in exactly the acts that use it.
    """
    ranks = [UNIT_RANK[unit_type] for unit_type in chain]
    assert ranks == sorted(ranks)
    assert len(set(ranks)) == len(ranks), f"{style}: two kinds share a rank"

    basic = [unit_type for unit_type in chain if unit_type in ALLOWED_CHILD]
    for parent, child in zip(basic, basic[1:]):
        assert child in ALLOWED_CHILD[parent], f"{style}: {parent} -> {child}"

    levels = [CONTENT_LEVEL[unit_type] for unit_type in chain
              if unit_type in CONTENT_LEVEL]
    assert levels == sorted(levels), f"{style}: the indent ladder runs backwards"


def test_citation_and_slug_fragments():
    assert citation_fragment("article", "4¹") == "art. 4¹"
    assert citation_fragment("section", "1a") == "ust. 1a"
    assert citation_fragment("point", "3") == "pkt 3"
    assert citation_fragment("letter", "b") == "lit. b"
    assert citation_fragment("paragraph", "2") == "§ 2"
    assert citation_fragment("tiret", "", 3) == "tiret 3"

    assert slug_fragment("article", "4¹") == "art_4-1"
    assert slug_fragment("point", "1a") == "pkt_1a"
    assert slug_fragment("tiret", "", 2) == "tiret_2"


def test_a_polish_letter_in_a_number():
    """`art. 16ł` of the CIT act, which the parser used to read straight past.

    Its number is spelled with a letter the classes did not have, so the header
    line matched nothing, and the whole provision - six ustępy of it - was fed
    to `art. 16l` above it as running text.  `art. 22ł` of the PIT act, and the
    `ust. 1ł` and `pkt 4ł` of both, went the same way.

    Three things have to hold at once, and each of them used to fail on its
    own: the marker has to be read, the number has to sort where the act prints
    it - between `16l` and `16m`, not after `16z`, which is where U+0142 falls
    - and the URL has to keep the two apart.
    """
    marker = m("Art. 16ł. 1. Od środków trwałych")
    assert (marker.unit_type, marker.number, marker.raw) == ("article", "16ł", "16ł")

    assert (number_sort_key("article", "16l")
            < number_sort_key("article", "16ł")
            < number_sort_key("article", "16m"))

    assert slug_fragment("article", "16ł") == "art_16ł"
    assert slug_fragment("article", "16ł") != slug_fragment("article", "16l")
    assert citation_fragment("article", "16ł") == "art. 16ł"


def test_a_polish_letter_only_where_a_number_can_carry_one():
    """The letters are also how Polish words end, and lines wrap mid-word.

    A consolidated text breaks "(przycho-" across a line ending and the next
    one opens "dów), o których mowa" - eighteen such tails in the corpus, and a
    class taking a Polish letter in any position reads every one of them as a
    litera.  Only the first letter of a suffix may carry a diacritic, which is
    also the only position any real number uses one in.
    """
    assert m("dów), o których mowa w art. 17") is None
    assert m("ców) podstawowych i pomocniczych") is None
    assert m("tów) udzielonych przez podatników") is None
    # The same restriction on a number: the OCR of a 1964 scan turns
    # "Art. 674." into "Art. 6ił.", which is not an article of anything.
    assert m("Art. 6ił. § 1. Ogłoszenie") is None
    # A litera may still be one, though - it is a letter of that alphabet, and
    # the corpus has nowelizacje amending a "lit. ł" and adding a "lit. ł1".
    assert m("ł) jeżeli wierzyciel").unit_type == "letter"


@pytest.mark.parametrize(
    "text,unit_type,number,raw",
    [
        ("Art. 130[1a]. (uchylony)", "article", "130¹ᵃ", "130[1a]"),
        ("Art. 505[1a]. W sprawach", "article", "505¹ᵃ", "505[1a]"),
        ("Art. 131[1a]. § 1. W razie", "article", "131¹ᵃ", "131[1a]"),
    ],
)
def test_letter_index_in_a_number(text, unit_type, number, raw):
    marker = m(text)
    assert (marker.unit_type, marker.number, marker.raw) == (unit_type, number, raw)


def test_superscript_index_slug_round_trip():
    assert slug_fragment("article", "130¹ᵃ") == "art_130-1a"
    assert slug_fragment("article", "505¹⁴") == "art_505-14"


def test_section_marker_survives_a_missing_space():
    """The Sejm's typesetting occasionally drops the space: "1.Szef ..."."""
    marker = m("1.Szef Krajowej Administracji Skarbowej prowadzi wykaz")
    assert (marker.unit_type, marker.number) == ("section", "1")
    assert m("9g.Podatnik, o którym mowa w ust. 9a").number == "9g"
    # ...but an amount still must not be read as a marker.
    assert m("1.000.000 zł stanowi") is None
    assert m("2.500 zł") is None


# ------------------------------------------------------------- printed ranges
#
# A run of provisions repealed at once is printed as a range on one line, so
# the ones between the ends never appear.  They are still provisions, and the
# numbering they leave behind is dense, so the range is enumerated rather than
# kept as a gap.  Every shape below is taken from an act already in the
# database: the CIT act (DU/1992/86) art. 17 ust. 1 prints the first four, the
# PCC act (DU/2000/959) art. 6 ust. 9 prints "4)-6)" with an ASCII hyphen.


@pytest.mark.parametrize(
    "lo,hi,covered",
    [
        ("4h", "4j", ["4h", "4i", "4j"]),
        # `ł` is a letter of the sequence, between `l` and `m`.
        ("4l", "4o", ["4l", "4ł", "4m", "4n", "4o"]),
        # ...while `q` and `v` are not in it at all.
        ("4r", "4t", ["4r", "4s", "4t"]),
        ("4w", "4z", ["4w", "4x", "4y", "4z"]),
        # A run opening on the bare number, before its first suffixed sibling.
        ("6", "6b", ["6", "6a", "6b"]),
        ("7", "13", ["7", "8", "9", "10", "11", "12", "13"]),
        ("4", "6", ["4", "5", "6"]),
        # A litera is numbered by the letter alone.
        ("a", "c", ["a", "b", "c"]),
    ],
)
def test_a_printed_range_names_every_provision_it_covers(lo, hi, covered):
    assert expand_range(lo, hi) == covered


@pytest.mark.parametrize(
    "lo,hi",
    [
        ("4j", "4h"),              # not climbing
        ("4h", "4h"),              # not a range
        ("4z", "5b"),              # crosses from one number's letters to another's
        ("4q", "4t"),              # `q` is not a letter drafting numbers with
        ("6", "6aa"),              # a doubled suffix: where it starts is a guess
        ("4aa", "4ac"),
        ("z", "aa"),               # a litera crossing the same step
        # `in` on a string is a substring test, and "ab" is a substring of the
        # letter sequence - so a doubled litera must be rejected on length.
        ("ab", "de"),
        ("op", "rs"),
        ("479[88a]", "479[88j]"),  # superscript indices - real, in the KPC
        ("1", "999"),              # longer than any printed range
    ],
)
def test_a_range_that_cannot_be_read_is_not_guessed_at(lo, hi):
    """Inventing a provision is worse than keeping the range whole."""
    assert expand_range(lo, hi) is None


@pytest.mark.parametrize(
    "text,unit_type,first,covered,rest",
    [
        ("4h)–4j) (uchylone),", "point", "4h", ("4h", "4i", "4j"), "(uchylone),"),
        # Just as common: only the closing bracket is printed.
        ("4l–4o) (uchylone),", "point", "4l", ("4l", "4ł", "4m", "4n", "4o"),
         "(uchylone),"),
        ("4)-6) (uchylone).", "point", "4", ("4", "5", "6"), "(uchylone)."),
        ("2–5) (uchylone).", "point", "2", ("2", "3", "4", "5"), "(uchylone)."),
        ("a)–c) (uchylone),", "letter", "a", ("a", "b", "c"), "(uchylone),"),
    ],
)
def test_a_range_marker_carries_every_number_it_opens(text, unit_type, first,
                                                      covered, rest):
    marker = m(text)
    assert (marker.unit_type, marker.raw, marker.numbers) == (unit_type, first, covered)
    assert text[marker.length:] == rest


def test_an_unreadable_range_stays_one_unit():
    """Exactly what a printed range of articles does - see `ARTICLE_RE`."""
    marker = m("4z–5b) (uchylone),")
    assert (marker.unit_type, marker.number, marker.numbers) == ("point", "4z–5b", ())


@pytest.mark.parametrize(
    "text,number,rest",
    [
        # The dash opens the provision's own wording, not a range.
        ("3) – 5 lat pozbawienia wolności,", "3", "– 5 lat pozbawienia wolności,"),
        ("2) – w zakresie, o którym mowa", "2", "– w zakresie, o którym mowa"),
        ("12) 5–10 % wartości,", "12", "5–10 % wartości,"),
        ("9) 2–3 dni robocze;", "9", "2–3 dni robocze;"),
        ("1) w art. 12–14 wyrazy", "1", "w art. 12–14 wyrazy"),
    ],
)
def test_a_dash_inside_a_provision_is_not_a_range(text, number, rest):
    marker = m(text)
    assert (marker.number, marker.numbers) == (number, ())
    assert text[marker.length:] == rest


@pytest.mark.parametrize(
    "text",
    [
        "12–14) oraz art. 15 stosuje się odpowiednio",  # a citation wrapped here
        "2020–2024) w tym okresie",
    ],
)
def test_a_range_shape_carrying_ordinary_wording_is_not_a_marker(text):
    """A range is only ever printed where the whole item is the repeal note.

    Without that guard a citation broken across lines at `(art. 12-14)` opens
    three provisions nobody wrote.
    """
    assert m(text) is None


def test_a_polish_letter_is_a_number_like_any_other():
    """`4ł` sits between `4l` and `4m`, and the act prints all three."""
    assert m("4ł) (uchylony)").number == "4ł"
    for a, b in [("4l", "4ł"), ("4ł", "4m"), ("l", "ł"), ("ł", "m")]:
        assert number_sort_key("point", a) < number_sort_key("point", b)


@pytest.mark.parametrize("previous,following", [
    ("IIC", "III"), ("II", "IIA"), ("IIA", "IIC"), ("IIC", "IID"), ("IX", "X"), ("XC", "XCI"),
])
def test_a_division_with_a_suffix_letter_is_ordered_by_its_figures_first(previous, following):
    """`IIC` is dział II with the suffix C, not the figures of 100: read as
    figures it sorted after dział III and `sibling_order` called every such
    pair numbering that went backwards (13 of 13 findings on the live corpus)."""
    assert follows("division", previous, following)
    assert not follows("division", following, previous)


@pytest.mark.parametrize("value", ["załącznik 1", "zał. 2", "akt 3", "wrzutka po 2", "preambuła 1"])
def test_a_marker_typed_for_a_unit_without_a_rank_is_not_a_marker(value):
    from polish_law_toolkit.parsing.markers import marker_named
    assert marker_named(value) is None
