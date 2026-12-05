"""Following a provision from one version of an act into the next.

A path is where a provision sits, not what it is.  These tests are mostly about
the cases where the two part company - which is why the module exists.
"""

from polish_law_toolkit.identity.assign import Assignment
from polish_law_toolkit.identity.match import (
    CONFIDENT, DEMOTION_FLOOR, MATCH_FLOOR, Link, reconcile)
from polish_law_toolkit.words import similarity


def unit(uid, unit_type, number, text=None, parent=None, path=None, **kw):
    """One stored unit.  `path` defaults to the obvious one for its number."""
    prefix = {"article": "art", "section": "ust", "point": "pkt", "letter": "lit",
              "chapter": "roz"}[unit_type]
    own = f"{prefix}_{number}"
    row = {
        "id": uid, "parent_id": parent, "unit_type": unit_type, "number": number,
        "path": path if path is not None else own,
        "citation": kw.get("citation", f"{prefix}. {number}"),
        "heading": kw.get("heading"), "intro_text": kw.get("intro_text"),
        "text": text, "outro_text": kw.get("outro_text"),
    }
    return row


def links_by_how(links):
    out = {}
    for link in links:
        out.setdefault(link.how, []).append(link)
    return out


# ------------------------------------------------------------ the easy cases


def test_an_untouched_act_keeps_every_provision():
    earlier = [unit(1, "article", "1", "Ustawa reguluje opodatkowanie.")]
    later = [unit(11, "article", "1", "Ustawa reguluje opodatkowanie.")]
    links = reconcile(earlier, later)
    assert [(l.earlier_id, l.later_id, l.how) for l in links] == [(1, 11, "kept")]


def test_a_reworded_provision_is_still_the_same_provision():
    earlier = [unit(1, "article", "1", "Ustawa reguluje opodatkowanie osób prawnych.")]
    later = [unit(11, "article", "1", "Ustawa reguluje opodatkowanie osób fizycznych.")]
    links = reconcile(earlier, later)
    assert [(l.earlier_id, l.later_id, l.how) for l in links] == [(1, 11, "kept")]
    assert links[0].confident


def test_a_new_article_is_added_not_matched_to_its_neighbour():
    earlier = [unit(1, "article", "1", "Pierwszy przepis.")]
    later = [unit(11, "article", "1", "Pierwszy przepis."),
             unit(12, "article", "1a", "Zupełnie inna materia, nowo dodana.")]
    by_how = links_by_how(reconcile(earlier, later))
    assert [l.later_id for l in by_how["added"]] == [12]
    assert [l.earlier_id for l in by_how["kept"]] == [1]


def test_a_removed_article_is_reported_never_dropped():
    earlier = [unit(1, "article", "1", "Pierwszy przepis."),
               unit(2, "article", "2", "Drugi przepis, o czymś innym.")]
    later = [unit(11, "article", "1", "Pierwszy przepis.")]
    by_how = links_by_how(reconcile(earlier, later))
    assert [l.earlier_id for l in by_how["removed"]] == [2]


def test_a_removed_subtree_reports_every_provision_in_it():
    """Nothing may vanish quietly - each child needs its own link."""
    earlier = [unit(1, "article", "1"),
               unit(2, "section", "1", "Pierwszy ustęp.", parent=1, path="art_1/ust_1"),
               unit(3, "section", "2", "Drugi ustęp.", parent=1, path="art_1/ust_2")]
    later = []
    by_how = links_by_how(reconcile(earlier, later))
    assert sorted(l.earlier_id for l in by_how["removed"]) == [1, 2, 3]


# --------------------------------------------------------------- renumbering


def test_a_renumbered_ustep_keeps_its_identity():
    """`dotychczasowy ust. 2 otrzymuje oznaczenie ust. 3`."""
    earlier = [unit(1, "article", "15"),
               unit(2, "section", "2", "Treść przenoszona bez zmian.",
                    parent=1, path="art_15/ust_2")]
    later = [unit(11, "article", "15"),
             unit(12, "section", "3", "Treść przenoszona bez zmian.",
                  parent=11, path="art_15/ust_3")]
    by_how = links_by_how(reconcile(earlier, later))
    assert [(l.earlier_id, l.later_id) for l in by_how["renumbered"]] == [(2, 12)]


def test_a_shuffle_follows_the_words_not_the_numbers():
    """The case that breaks path-based tracking.

    `ust. 1` becomes `ust. 2` and `ust. 2` becomes `ust. 3`.  Track by path and
    the new `ust. 2` looks like the old `ust. 2` reworded beyond recognition.
    """
    earlier = [unit(1, "article", "15"),
               unit(2, "section", "1", "Podatnikami są osoby prawne.",
                    parent=1, path="art_15/ust_1"),
               unit(3, "section", "2", "Przepisu nie stosuje się do spółek.",
                    parent=1, path="art_15/ust_2")]
    later = [unit(11, "article", "15"),
             unit(12, "section", "1", "Zupełnie nowy ustęp wstawiony na początku.",
                  parent=11, path="art_15/ust_1"),
             unit(13, "section", "2", "Podatnikami są osoby prawne.",
                  parent=11, path="art_15/ust_2"),
             unit(14, "section", "3", "Przepisu nie stosuje się do spółek.",
                  parent=11, path="art_15/ust_3")]
    by_how = links_by_how(reconcile(earlier, later))
    assert sorted((l.earlier_id, l.later_id) for l in by_how["renumbered"]) == [(2, 13), (3, 14)]
    assert [l.later_id for l in by_how["added"]] == [12]


def test_a_run_of_points_renumbered_together_loses_nothing():
    """`dotychczasowe pkt 1-3 otrzymują oznaczenie pkt 2-4`."""
    earlier = [unit(1, "article", "5")] + [
        unit(10 + i, "point", str(i), f"Pozycja numer {i} w wyliczeniu.",
             parent=1, path=f"art_5/pkt_{i}")
        for i in (1, 2, 3)
    ]
    later = [unit(100, "article", "5"),
             unit(101, "point", "1", "Nowa pozycja wstawiona na początku wyliczenia.",
                  parent=100, path="art_5/pkt_1")] + [
        unit(110 + i, "point", str(i + 1), f"Pozycja numer {i} w wyliczeniu.",
             parent=100, path=f"art_5/pkt_{i + 1}")
        for i in (1, 2, 3)
    ]
    by_how = links_by_how(reconcile(earlier, later))
    assert sorted((l.earlier_id, l.later_id) for l in by_how["renumbered"]) == [
        (11, 111), (12, 112), (13, 113)
    ]
    assert [l.later_id for l in by_how["added"]] == [101]
    assert "removed" not in by_how


def test_renumbering_records_where_the_provision_came_from():
    earlier = [unit(1, "article", "15"),
               unit(2, "section", "2", "Treść.", parent=1, path="art_15/ust_2",
                    citation="art. 15 ust. 2")]
    later = [unit(11, "article", "15"),
             unit(12, "section", "3", "Treść.", parent=11, path="art_15/ust_3",
                  citation="art. 15 ust. 3")]
    renumbered = links_by_how(reconcile(earlier, later))["renumbered"][0]
    assert renumbered.note == "art. 15 ust. 2 → art. 15 ust. 3"


def test_provisions_never_cross_over():
    """The property the whole matcher rests on.

    An amendment inserts, repeals, rewrites and renumbers - it never makes
    `ust. 3` come before `ust. 1`.  Where sibling provisions read alike, each
    one scores better against the wrong neighbour (which still agrees on the
    path) than against itself, so only the ban on crossing gets this right.
    """
    earlier = [unit(1, "article", "5")] + [
        unit(10 + i, "point", str(i), f"Pozycja numer {i} w wyliczeniu.",
             parent=1, path=f"art_5/pkt_{i}")
        for i in (1, 2, 3)
    ]
    later = [unit(100, "article", "5"),
             unit(101, "point", "1", "Nowa pozycja wstawiona na początku wyliczenia.",
                  parent=100, path="art_5/pkt_1")] + [
        unit(110 + i, "point", str(i + 1), f"Pozycja numer {i} w wyliczeniu.",
             parent=100, path=f"art_5/pkt_{i + 1}")
        for i in (1, 2, 3)
    ]
    matched = [(l.earlier_id, l.later_id) for l in reconcile(earlier, later)
               if l.earlier_id is not None and l.later_id is not None]
    earlier_order = [e for e, _ in matched]
    later_order = [l for _, l in matched]
    assert earlier_order == sorted(earlier_order)
    assert later_order == sorted(later_order), "a pairing made two provisions swap places"


# ------------------------------------------------------------------ demotion


def test_an_articles_own_text_becoming_ustep_1_is_not_a_new_provision():
    """`dotychczasową treść oznacza się jako ust. 1`.

    The article keeps its identity; the wording moves down a level.  Calling the
    new ustęp the old article would be wrong, but losing the connection would be
    worse, so the move is recorded.
    """
    earlier = [unit(1, "article", "15", "Podatnikami są osoby prawne.",
                    citation="art. 15")]
    later = [unit(11, "article", "15", citation="art. 15"),
             unit(12, "section", "1", "Podatnikami są osoby prawne.",
                  parent=11, path="art_15/ust_1", citation="art. 15 ust. 1")]
    by_how = links_by_how(reconcile(earlier, later))
    assert [(l.earlier_id, l.later_id) for l in by_how["kept"]] == [(1, 11)]
    assert [(l.earlier_id, l.later_id) for l in by_how["demoted"]] == [(1, 12)]
    assert "added" not in by_how
    assert by_how["demoted"][0].note == "treść art. 15 oznaczona jako art. 15 ust. 1"


def test_a_demoted_text_is_found_among_several_new_ustepy():
    """The instruction usually adds a further ustęp in the same breath."""
    earlier = [unit(1, "article", "15", "Podatnikami są osoby prawne.")]
    later = [unit(11, "article", "15"),
             unit(12, "section", "1", "Podatnikami są osoby prawne.",
                  parent=11, path="art_15/ust_1"),
             unit(13, "section", "2", "Minister właściwy określi tryb postępowania.",
                  parent=11, path="art_15/ust_2")]
    by_how = links_by_how(reconcile(earlier, later))
    assert [(l.earlier_id, l.later_id) for l in by_how["demoted"]] == [(1, 12)]
    assert [l.later_id for l in by_how["added"]] == [13]


def test_every_provision_gets_exactly_one_link():
    """A demoted child must not also be counted as an addition."""
    earlier = [unit(1, "article", "15", "Podatnikami są osoby prawne.")]
    later = [unit(11, "article", "15"),
             unit(12, "section", "1", "Podatnikami są osoby prawne.",
                  parent=11, path="art_15/ust_1")]
    links = reconcile(earlier, later)
    later_ids = [l.later_id for l in links if l.later_id is not None]
    assert sorted(later_ids) == [11, 12]
    assert len(later_ids) == len(set(later_ids))


# ------------------------------------------------------- guards and judgement


def test_units_of_different_kinds_are_never_the_same_provision():
    """An ustęp and a punkt reading alike are still different provisions."""
    earlier = [unit(1, "article", "5"),
               unit(2, "section", "1", "Identyczne brzmienie w obu.",
                    parent=1, path="art_5/ust_1")]
    later = [unit(11, "article", "5"),
             unit(12, "point", "1", "Identyczne brzmienie w obu.",
                  parent=11, path="art_5/pkt_1")]
    by_how = links_by_how(reconcile(earlier, later))
    assert [l.earlier_id for l in by_how["removed"]] == [2]
    assert [l.later_id for l in by_how["added"]] == [12]


def test_a_replaced_provision_at_the_same_path_is_not_forced_to_match():
    """Same number, unrelated words: this is a repeal and a fresh enactment."""
    earlier = [unit(1, "article", "7", "Zwalnia się od podatku dochody z gospodarki leśnej.")]
    later = [unit(11, "article", "7", "Minister właściwy do spraw finansów określi wzór.")]
    links = reconcile(earlier, later)
    assert {l.how for l in links} == {"kept"}
    assert not links[0].confident, "a weak pairing must be put to a person"


def test_a_doubtful_pairing_is_flagged_rather_than_trusted():
    """Same place, under half the words in common: paired, because the number
    stayed put, but put to a person rather than taken as settled."""
    earlier = [unit(1, "article", "1"),
               unit(2, "section", "1", "Alfa beta gamma delta epsilon.",
                    parent=1, path="art_1/ust_1")]
    later = [unit(11, "article", "1"),
             unit(12, "section", "1", "Alfa beta zeta eta theta iota kappa.",
                  parent=11, path="art_1/ust_1")]
    by_pair = {(l.earlier_id, l.later_id): l for l in reconcile(earlier, later)}
    assert set(by_pair) == {(1, 11), (2, 12)}
    doubtful = by_pair[(2, 12)]
    assert doubtful.how == "kept"
    assert MATCH_FLOOR <= doubtful.score < CONFIDENT
    assert doubtful.needs_review and not doubtful.confident
    assert not by_pair[(1, 11)].needs_review, "the article itself is not in doubt"


def test_an_assignment_sorts_its_pairings_by_what_happened_to_them():
    """What the summary line and the review queue are counted from."""
    links = [Link(1, 11, "kept"), Link(2, 12, "renumbered", confident=False),
             Link(None, 13, "added"), Link(4, None, "removed"),
             Link(5, 15, "demoted")]
    done = Assignment(links=links, minted=2, inherited=2)
    assert [l.later_id for l in done.renumbered] == [12]
    assert [l.later_id for l in done.added] == [13]
    assert [l.earlier_id for l in done.removed] == [4]
    assert [l.later_id for l in done.demoted] == [15]
    assert [l.later_id for l in done.doubtful] == [12]
    assert done.summary() == ("2 zachowanych, 2 nowych, 1 przenumerowanych, "
                              "1 uchylonych, 1 do potwierdzenia")


# ------------------------------------------------ how alike a demotion must be


#: One word apart in eighteen: a demotion that also fixed a word on the way.
LONG = ("Podatnikami są osoby prawne mające siedzibę lub zarząd na terytorium "
        "Rzeczypospolitej Polskiej oraz spółki kapitałowe w organizacji.")
ONE_WORD_OFF = LONG.replace("kapitałowe", "komandytowe")
#: The same subject, rewritten: about 0.6 alike.
REWRITTEN = ("Podatnikami są osoby prawne oraz spółki kapitałowe w organizacji, "
             "a także fundacje rodzinne.")


def _demotion(child_text):
    earlier = [unit(1, "article", "15", LONG)]
    later = [unit(11, "article", "15"),
             unit(12, "section", "1", child_text, parent=11, path="art_15/ust_1")]
    return links_by_how(reconcile(earlier, later))


def test_a_demotion_that_changed_a_word_on_the_way_is_still_a_demotion():
    assert similarity(LONG, ONE_WORD_OFF) > DEMOTION_FLOOR
    by_how = _demotion(ONE_WORD_OFF)
    assert [(l.earlier_id, l.later_id) for l in by_how["demoted"]] == [(1, 12)]


def test_a_new_ustep_only_somewhat_like_the_old_text_is_not_a_demotion():
    """Between a third and nine tenths alike is a new provision on the same
    subject, not the old wording moved down a level - calling it descended
    from the article would give it a history it does not have."""
    assert 0.3 < similarity(LONG, REWRITTEN) < DEMOTION_FLOOR
    by_how = _demotion(REWRITTEN)
    assert "demoted" not in by_how
    assert [l.later_id for l in by_how["added"]] == [12]


# ------------------------------------------------ renumbered parents, demoted subtrees


def test_children_of_a_renumbered_ustep_keep_their_identity_by_their_own_place():
    earlier = [
        unit(1, "article", "1", "Przepisy ogólne obowiązują.", citation="art. 1"),
        unit(2, "section", "2", "Podatnik jest obowiązany do:", parent=1,
             path="art_1/ust_2", citation="art. 1 ust. 2"),
        unit(3, "point", "1", "prowadzenia ewidencji zdarzeń gospodarczych",
             parent=2, path="art_1/ust_2/pkt_1", citation="art. 1 ust. 2 pkt 1"),
    ]
    later = [
        unit(11, "article", "1", "Przepisy ogólne obowiązują.", citation="art. 1"),
        unit(12, "section", "3", "Podatnik jest obowiązany do:", parent=11,
             path="art_1/ust_3", citation="art. 1 ust. 3"),
        unit(13, "point", "1", "zupełnie przeredagowane brzmienie tego punktu",
             parent=12, path="art_1/ust_3/pkt_1", citation="art. 1 ust. 3 pkt 1"),
    ]
    pairs = {(l.earlier_id, l.later_id) for l in reconcile(earlier, later)}
    assert (3, 13) in pairs


def test_the_children_of_a_demoted_unit_are_linked_not_left_without_a_node():
    earlier = [unit(1, "article", "15", "Podatnikami są osoby prawne:",
                    citation="art. 15")]
    later = [
        unit(11, "article", "15", citation="art. 15"),
        unit(12, "section", "1", "Podatnikami są osoby prawne:", parent=11,
             path="art_15/ust_1", citation="art. 15 ust. 1"),
        unit(13, "point", "1", "spółki kapitałowe", parent=12,
             path="art_15/ust_1/pkt_1", citation="art. 15 ust. 1 pkt 1"),
    ]
    links = reconcile(earlier, later)
    assert {l.later_id for l in links if l.later_id is not None} == {11, 12, 13}
