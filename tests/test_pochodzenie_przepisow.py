"""What became of each provision between two texts, said in the receiver's words."""

from polish_law_toolkit.db.node_history import STATUSES, status_of


def test_a_provision_kept_with_the_same_words_is_unchanged_and_with_other_words_reworded():
    assert status_of("kept", 1, "Podatnik płaci.", "Podatnik płaci.") == "bez_zmian"
    assert status_of("kept", 1, "Podatnik płaci.", "Podatnik zapłaci.") == "zmienione_brzmienie"


def test_every_other_pairing_has_its_own_status_and_an_unsure_one_stays_unsure():
    assert status_of("renumbered", 1, "a", "a") == "przenumerowany"
    assert status_of("added", 1, None, "a") == "dodany"
    assert status_of("removed", 1, "a", None) == "uchylony"
    assert status_of("demoted", 1, "a", "a") == "obnizony"
    assert status_of("kept", 0, "a", "a") == "niepewne"
    assert status_of("czegos-nowego", 1, "a", "a") == "niepewne"


def test_the_statuses_listed_are_the_ones_the_function_can_return():
    seen = {status_of(h, c, "a", t) for h in ("kept", "renumbered", "added", "removed", "demoted", "?")
            for c in (0, 1) for t in ("a", "b")}
    assert seen == set(STATUSES)


def test_the_queries_run_on_a_database_with_an_act_that_has_no_links(tmp_path):
    from helpers.acts import META
    from polish_law_toolkit.db import Database
    from polish_law_toolkit.db import node_history

    with Database(tmp_path / "acts.sqlite3") as db:
        act_id = db.upsert_act(META)
        assert node_history.provenance(db, act_id) == []
        assert "Powiązań: 0" in node_history.report(db)
