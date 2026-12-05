"""Genuinely short acts import, and a dashed preamble no longer swallows the act.

DU/2006/648-650 are one or two articles long and DU/2009/741 opens with a
dashed "mając na względzie" list; the bulk importer refused all four as "a
structure this thin".
"""

from __future__ import annotations

from conftest import build, line


def test_a_dashed_list_in_the_preamble_does_not_stop_the_articles_after_it_from_opening():
    root = build([
        line(97.0, "W trosce o pamięć obywateli oraz mając na względzie:"),
        line(97.0, "– czyny obywateli podejmowane w trakcie wystąpień,"),
        line(97.0, "– oddanie należnej sprawiedliwości, uchwala się, co następuje:"),
        line(245.7, "Art. 1.", centered=True),
        line(71.0, "1. Ustawa określa zasady."),
        line(245.7, "Art. 2.", centered=True),
        line(71.0, "Ustawa wchodzi w życie z dniem ogłoszenia."),
    ])
    kinds = [u.unit_type for u in root.children]
    assert kinds.count("article") == 2
    assert "tiret" not in kinds
    assert "czyny obywateli" in next(u for u in root.children if u.unit_type == "preamble").text


def test_a_two_article_act_passes_the_thickness_guard_but_a_long_thin_parse_does_not(
        monkeypatch):
    from polish_law_toolkit import graph

    class Parsed:
        def __init__(self, stats):
            self.stats = stats

    def validate(stats):
        owner = graph.ImportNodes.__new__(graph.ImportNodes)
        return owner.validate({"parsed": Parsed(stats)})

    short = validate({"total_units": 2, "unit_counts": {"article": 2}, "body_lines": 13})
    assert "error" not in short and short.get("failed_stage") is None
    long_thin = validate({"total_units": 4, "unit_counts": {"preamble": 1, "tiret": 3},
                          "body_lines": 126})
    assert long_thin["failed_stage"] == "validate"
    no_article = validate({"total_units": 1, "unit_counts": {"preamble": 1}, "body_lines": 5})
    assert no_article["failed_stage"] == "validate"
