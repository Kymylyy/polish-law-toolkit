"""A correction that stopped matching is offered a new place (K21.1)."""

from __future__ import annotations

from types import SimpleNamespace

from polish_law_toolkit.corrections import Correction, anchor_of, locate, suggest_new_place


def lines(*texts):
    return [SimpleNamespace(text=t) for t in texts]


def correction(old_text):
    return Correction(kind="line_opens", anchor=anchor_of(old_text), value="2)",
                      parser_read={"text": old_text})


def test_a_line_that_was_reset_a_little_in_the_new_file_is_offered_as_the_new_place():
    old = "2) dochody z działalności rolniczej, z wyjątkiem działów specjalnych;"
    new = lines("Art. 1.", "2) dochody z działalności rolniczej, z wyjątkiem działów specjalnych ;", "3) inne")
    c = correction(old)
    assert locate([c], new).lapsed
    index, ratio = suggest_new_place(c, new)
    assert index == 1 and ratio >= 0.9


def test_nothing_is_offered_when_two_lines_are_equally_good_candidates():
    old = "2) dochody z działalności rolniczej, z wyjątkiem działów specjalnych;"
    new = lines("2) dochody z działalności rolniczej, z wyjątkiem działów specjalnych.",
                "2) dochody z działalności rolniczej, z wyjątkiem działów specjalnych,")
    assert suggest_new_place(correction(old), new) is None


def test_nothing_is_offered_for_a_line_that_is_no_longer_there_at_all():
    assert suggest_new_place(correction("zupełnie inne zdanie niż w pliku"), lines("Art. 1.", "2) coś")) is None
