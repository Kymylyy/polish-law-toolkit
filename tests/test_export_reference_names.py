"""`data-name` in `plain.html`: which units a reference can point at, and the tree they make.

The file is the common input of the processes that build a law from it, so both sides
are tested here: the export writes a name on the units it is asked to name, and the
reading of a `ul > li` file (`references.read_references`) turns the names into a tree
and leaves every word of the unnamed units in the law.
"""

from __future__ import annotations

from polish_law_toolkit.web.export import render_plain_html
from polish_law_toolkit.web.export.references import read_references
from polish_law_toolkit.web.export.single import unit_name


ALL_NAMED = """
<ul>
  <li data-name="Rozdział I">
    Rozdział I
    <ul>
      <li data-name="Dział I">
        Dział I
        <ul>
          <li data-name="Art. 1.">Art. 1. Lorem</li>
          <li data-name="Art. 2.">
            Art. 2. Lorem
            <ul>
              <li data-name="- Lorem ipsum">- Lorem ipsum</li>
            </ul>
          </li>
        </ul>
      </li>
    </ul>
  </li>
</ul>
"""

ONLY_ARTICLES = """
<ul>
  <li>
    Rozdział I
    <ul>
      <li>
        Dział I
        <ul>
          <li data-name="Art. 1.">Art. 1. Lorem</li>
          <li data-name="Art. 2.">
            Art. 2. Lorem
            <ul>
              <li>- Lorem ipsum</li>
            </ul>
          </li>
        </ul>
      </li>
    </ul>
  </li>
</ul>
"""


class Node(dict):
    """A unit as `render_plain_html` walks it, without a database behind it."""

    made = 0

    def __init__(self, unit_type, children=(), **fields):
        Node.made += 1
        base = {"id": Node.made, "parent_id": None, "citation": None, "unit_type": unit_type,
                "number": None, "label": None, "heading": None,
                "intro_text": None, "text": None, "outro_text": None}
        super().__init__({**base, **fields})
        self.children = list(children)


def _act_tree():
    """Rozdział I > Dział I > Art. 1., Art. 2. with a tiret - the format's own example as units."""
    return [Node("chapter", label="Rozdział I", children=[
        Node("division", label="Dział I", children=[
            Node("article", number="1", text="Lorem"),
            Node("article", number="2", intro_text="Lorem", children=[
                Node("tiret", text="Lorem ipsum"),
            ]),
        ]),
    ])]


ACT = {"title": "Ustawa o próbie"}


def test_a_document_where_every_unit_down_to_the_tiret_is_named_gives_the_whole_tree():
    tree = read_references(ALL_NAMED)

    assert tree.outline() == [
        "[ ] Rozdział I",
        "    [ ] Dział I",
        "        [ ] Art. 1.",
        "        [ ] Art. 2.",
        "            [ ] - Lorem ipsum",
    ]


def test_a_document_where_only_articles_are_named_puts_them_at_the_top_of_the_tree():
    tree = read_references(ONLY_ARTICLES)

    assert tree.outline() == ["[ ] Art. 1.", "[ ] Art. 2."]


def test_the_words_of_units_with_no_name_stay_in_the_law_and_in_their_named_ancestor():
    tree = read_references(ONLY_ARTICLES)

    for words in ("Rozdział I", "Dział I", "Art. 1. Lorem", "Art. 2. Lorem", "- Lorem ipsum"):
        assert words in tree.text
    # The tiret is no target of its own, but it is part of the fragment of its article.
    article_2 = tree.roots[1]
    assert article_2.text == "Art. 2. Lorem - Lorem ipsum"


def test_an_empty_data_name_is_the_same_as_none_at_all():
    missing = read_references('<ul><li>Rozdział I<ul><li data-name="Art. 1.">Art. 1. Lorem</li></ul></li></ul>')
    empty = read_references('<ul><li data-name="">Rozdział I<ul><li data-name="Art. 1.">Art. 1. Lorem</li>'
                            '</ul></li></ul>')
    blank = read_references('<ul><li data-name="  ">Rozdział I<ul><li data-name="Art. 1.">Art. 1. Lorem</li>'
                            '</ul></li></ul>')

    assert missing.outline() == empty.outline() == blank.outline() == ["[ ] Art. 1."]
    assert missing.text == empty.text == blank.text == "Rozdział I Art. 1. Lorem"


def test_a_named_unit_under_an_unnamed_one_hangs_from_its_nearest_named_ancestor():
    tree = read_references('<ul><li data-name="Art. 5.">Art. 5.<ul><li>1. Ustęp<ul>'
                           '<li data-name="1)">1) punkt</li></ul></li></ul></li></ul>')

    assert tree.outline() == ["[ ] Art. 5.", "    [ ] 1)"]
    assert tree.roots[0].text == "Art. 5. 1. Ustęp 1) punkt"


def test_the_export_names_every_unit_but_a_tiret_and_a_chapter_by_its_label_alone():
    html = render_plain_html(ACT, _act_tree())

    assert '<li data-name="Rozdział I">Rozdział I<ul><li data-name="Dział I">Dział I' in html
    assert '<li data-name="art. 1">Art. 1. Lorem</li>' in html
    assert "<li>– Lorem ipsum</li>" in html
    assert read_references(html).outline() == [
        "[ ] Rozdział I",
        "    [ ] Dział I",
        "        [ ] art. 1",
        "        [ ] art. 2",
    ]
    # The tiret is no target, but its words are the law and part of its article.
    assert read_references(html).roots[0].children[0].children[1].text == "Art. 2. Lorem – Lorem ipsum"


def test_the_export_asked_to_name_only_articles_keeps_the_other_units_in_the_text_unnamed():
    html = render_plain_html(ACT, _act_tree(), named={"article"})
    tree = read_references(html)

    assert tree.outline() == ["[ ] art. 1", "[ ] art. 2"]
    assert "<li>Rozdział I<ul><li>Dział I" in html and "<li>– Lorem ipsum</li>" in html
    for words in ("Rozdział I", "Dział I", "Art. 1. Lorem", "Art. 2. Lorem", "– Lorem ipsum"):
        assert words in tree.text


def test_a_wrzutka_is_never_named_since_it_is_words_between_units_not_a_unit():
    point = Node("section", number="2", intro_text="Środki trwałe:", children=[
        Node("point", number="3", text="budynki;"),
        Node("interlude", text="– zwane także środkami trwałymi;"),
    ])
    html = render_plain_html(ACT, [Node("article", number="1", children=[point])])

    assert "<li data-no-marker>– zwane także środkami trwałymi;</li>" in html
    assert read_references(html).outline() == ["[ ] art. 1", "    [ ] ust. 2", "        [ ] pkt 3"]


def test_an_article_of_changes_is_named_though_the_units_inside_its_paragraph_are_not():
    article = Node("article", number="146", intro_text="W ustawie wprowadza się następujące zmiany:",
                   children=[Node("point", number="1", text="art. 2 otrzymuje brzmienie: „…”;")])
    html = render_plain_html(ACT, [article])

    assert '<li data-name="art. 146"><p>Art. 146.' in html
    assert read_references(html).outline() == ["[ ] art. 146"]


def test_a_name_is_escaped_as_an_attribute():
    quoted = Node("chapter", label='Rozdział "A" & <B>')

    html = render_plain_html(ACT, [quoted])
    assert 'data-name="Rozdział &quot;A&quot; &amp; &lt;B&gt;"' in html
    assert read_references(html).roots[0].name == 'Rozdział "A" & <B>'


def test_a_provision_is_named_by_the_step_of_its_citation_so_the_name_says_what_kind_of_unit_it_is():
    assert [unit_name(Node(unit_type, number=number)) for unit_type, number in (
        ("article", "5"), ("paragraph", "3"), ("section", "1"), ("point", "2"), ("letter", "a"), ("article", "4¹"),
    )] == ["art. 5", "§ 3", "ust. 1", "pkt 2", "lit. a", "art. 4¹"]
    # A ustęp the act prints with no number has no step of its own to be cited by.
    assert unit_name(Node("section", number=None, text="Jedyny ustęp.")) == ""


def test_a_whole_article_exports_as_a_tree_of_citation_steps():
    article = Node("article", number="5", children=[
        Node("section", number="1", intro_text="Zwalnia się:", children=[
            Node("point", number="2", intro_text="dochody:", children=[Node("letter", number="a", text="rolne,")]),
        ]),
    ])
    html = render_plain_html(ACT, [article])

    assert ('<li data-name="art. 5">Art. 5.<ul><li data-name="ust. 1">1. Zwalnia się:<ul>'
            '<li data-name="pkt 2">2) dochody:<ul><li data-name="lit. a">a) rolne,</li>') in html
    assert read_references(html).outline() == [
        "[ ] art. 5", "    [ ] ust. 1", "        [ ] pkt 2", "            [ ] lit. a"]


def test_a_unit_above_the_article_is_named_without_the_provisions_it_holds():
    division = Node("division", label="Dział I", children=[
        Node("chapter", label="Rozdział 1", children=[Node("article", number="5"), Node("article", number="6")]),
        Node("subdivision", label="Oddział 2", children=[Node("article", number="67")]),
    ])
    regulation_part = Node("part", label="Część I", children=[Node("paragraph", number="1"), Node("paragraph", number="4")])

    assert unit_name(division) == "Dział I"
    assert unit_name(division.children[0]) == "Rozdział 1"
    assert unit_name(division.children[1]) == "Oddział 2"
    assert unit_name(regulation_part) == "Część I"
    for unit_type in ("book", "title"):
        assert unit_name(Node(unit_type, label="X", children=[Node("article", number="2")])) == "X"
    assert "(art." not in render_plain_html(ACT, [division])


def test_an_index_in_a_number_or_a_cross_reference_is_sup_over_plain_characters_in_plain_html():
    """Unicode has no one block of superscripts (`¹²³`, `⁴-⁹`, `ᵃ`, `ʰ` come from four),
    and a font that lacks some draws them from another face.  In the file the index is
    a `<sup>` over plain characters, so every index looks alike - and its `data-name`,
    which names the unit, keeps the Unicode form it always had."""
    article = Node("article", number="505¹ᵃ", intro_text="Zwalnia się, o którym mowa w art. 477⁸ § 2:",
                   children=[Node("point", number="1", text="dochody.")])
    html = render_plain_html(ACT, [article])

    assert '<li data-name="art. 505¹ᵃ">Art. 505<sup>1a</sup>.' in html
    assert "o którym mowa w art. 477<sup>8</sup> § 2:" in html
    assert not any(ch in html.replace('data-name="art. 505¹ᵃ"', "") for ch in "¹²³⁴⁵⁶⁷⁸⁹ᵃ")


def test_the_title_tag_of_plain_html_stays_text_and_the_heading_gets_the_sup():
    html = render_plain_html({"title": "Ustawa o art. 5¹"}, [Node("article", number="1")])

    assert "<title>Ustawa o art. 5¹</title>" in html
    assert "<h1>Ustawa o art. 5<sup>1</sup></h1>" in html


def test_reading_plain_html_gives_an_index_back_as_the_superscript_it_was():
    """"art. 505" and "art. 505¹" are two articles: read through the tag, 505 and 1 would
    be the number 5051."""
    article = Node("article", number="505¹ᵃ", text="Treść.")
    tree = read_references(render_plain_html(ACT, [article]))

    assert tree.roots[0].name == "art. 505¹ᵃ"
    assert tree.roots[0].text == "Art. 505¹ᵃ. Treść."
    assert "Art. 505¹ᵃ." in tree.text


def test_superscripts_as_sup_changes_only_the_text_between_tags_and_one_run_is_one_sup():
    from polish_law_toolkit.text import superscripts_as_sup

    assert superscripts_as_sup('<li data-name="art. 4¹">art. 4¹ i 130¹ᵃ, 12⁴ʰ</li>') == (
        '<li data-name="art. 4¹">art. 4<sup>1</sup> i 130<sup>1a</sup>, 12<sup>4h</sup></li>')
    assert superscripts_as_sup("bez indeksu") == "bez indeksu"
    assert superscripts_as_sup("") == ""


def test_a_superscript_in_a_name_is_spelt_with_the_one_canonical_code_point():
    from polish_law_toolkit.text import canonical_superscripts

    # "ª" and "º" are how some typesetting spells a raised a and o; the name has to
    # carry the same "ᵃ" and "ᵒ" as every other unit, and the digits stay as they are.
    assert canonical_superscripts("art. 130¹ª, art. 5ᵃ, art. 2º") == "art. 130¹ᵃ, art. 5ᵃ, art. 2ᵒ"
    assert canonical_superscripts("art. 505¹ᵃ") == "art. 505¹ᵃ"
    assert canonical_superscripts("art. 505") == "art. 505"
