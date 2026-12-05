"""Approving the differences a check is about settles that check.

Some checks say nothing except how many differences of one kind are still
unsettled - `unit_match`, `reattached`, and the structural ones - and each
is answered by the buttons `/kontrola` puts under its own drilldown.  They were
written once, at verification, and never again: approving every difference of a
kind left the card reading "3 do przeglądu" beside a table reading that all
three were approved, and the version went on carrying a finding that had in
fact been settled.  A verdict that changes nothing a reader can see teaches the
reader not to give one.
"""

from __future__ import annotations

import re
import pytest
from fastapi.testclient import TestClient

from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.diffing import Difference
from polish_law_toolkit.verify import Report, checks_from_diffs
from polish_law_toolkit.web.app import create_app
from helpers.acts import META, store

APPROVE = "/act/DU/1992/86/kontrola/approve"
UNAPPROVE = "/act/DU/1992/86/kontrola/unapprove"

#: check name -> the `kind` of difference it is a verdict on.
COVERED = {
    "reattached": "reattached",
    "reading_order": "reading_order",
    "unit_ending": "unit_ending",
    "split_tail": "split_tail",
    "swallowed_marker": "swallowed_marker",
    "numbering_gap": "numbering_gap",
    "section_sequence": "section_sequence",
    "atypical_content": "atypical",
    "unit_match": "unexplained",
}


def _differences(db, text_id: int) -> list[Difference]:
    """Two findings of every kind a check is a verdict on."""
    first = db.get_unit_by_path(text_id, "art_1/ust_2/pkt_1")
    second = db.get_unit_by_path(text_id, "art_1/ust_2/pkt_2")
    out = []
    for kind in COVERED.values():
        for unit in (first, second):
            out.append(Difference(unit["id"], 3, kind,
                                  kind + " w " + unit["citation"],
                                  "co zapisano (" + kind + ")"))
    # An explained difference, which never failed anything and must not start.
    out.append(Difference(first["id"], 3, "hyphenation",
                          "zakłado-wego", "zakładowego"))
    return out


@pytest.fixture
def client(tmp_path):
    """An act with two unsettled findings for each diff-backed check."""
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db, META)
        db.replace_diffs(act_id, text_id, _differences(db, text_id))
        db.replace_checks(act_id, text_id,
                          Report(checks=checks_from_diffs(db.get_diffs(text_id), 7)))
        db.conn.commit()
    app = TestClient(create_app(settings))
    app.settings = settings
    return app


def stored(settings, name: str):
    with Database(settings.database_url) as db:
        act = db.get_act("DU/1992/86")
        text_id = db.primary_text(act["id"])["id"]
        row = next(c for c in db.get_checks(text_id) if c["name"] == name)
        return dict(row)


def outstanding(settings) -> int:
    with Database(settings.database_url) as db:
        act = db.get_act("DU/1992/86")
        return db.outstanding_checks(db.primary_text(act["id"])["id"])


def fingerprints(settings, kind: str) -> list[str]:
    with Database(settings.database_url) as db:
        act = db.get_act("DU/1992/86")
        text_id = db.primary_text(act["id"])["id"]
        return [r["fingerprint"] for r in db.get_diffs(text_id, kind=kind)]


# ------------------------------------------------------- what the act starts as


@pytest.mark.parametrize("name", sorted(COVERED))
def test_every_covered_check_starts_out_failing(client, name):
    assert not stored(client.settings, name)["passed"]


def test_the_version_carries_one_outstanding_finding_per_check(client):
    assert outstanding(client.settings) == len(COVERED)


# ------------------------------------------------------------------- settling


@pytest.mark.parametrize("name,kind", sorted(COVERED.items()))
def test_approving_every_difference_settles_its_check(client, name, kind):
    """The report the user was shown: all approved, and the card said so too."""
    client.post(APPROVE, data={"kind": kind}, follow_redirects=False)
    row = stored(client.settings, name)
    assert row["passed"]
    assert "zatwierdzon" in row["detail"]


@pytest.mark.parametrize("name,kind", sorted(COVERED.items()))
def test_a_check_is_settled_only_by_its_own_differences(client, name, kind):
    """Approving one kind answers one check, not the page."""
    client.post(APPROVE, data={"kind": kind}, follow_redirects=False)
    others = [other for other in COVERED if other != name]
    assert not any(stored(client.settings, other)["passed"] for other in others)
    assert outstanding(client.settings) == len(COVERED) - 1


@pytest.mark.parametrize("name,kind", sorted(COVERED.items()))
def test_half_the_differences_leaves_the_check_failing(client, name, kind):
    """Half-settled is not settled, and the count says how much is left."""
    first, _second = fingerprints(client.settings, kind)
    client.post(APPROVE, data={"fingerprint": first}, follow_redirects=False)
    assert not stored(client.settings, name)["passed"]


@pytest.mark.parametrize("name,kind", sorted(COVERED.items()))
def test_taking_an_approval_back_reopens_the_check(client, name, kind):
    """A verdict withdrawn is a finding open again, not a green line kept."""
    client.post(APPROVE, data={"kind": kind}, follow_redirects=False)
    first, _second = fingerprints(client.settings, kind)
    client.post(UNAPPROVE, data={"fingerprint": first}, follow_redirects=False)
    assert not stored(client.settings, name)["passed"]
    assert outstanding(client.settings) == len(COVERED)


def test_settling_every_check_leaves_the_version_with_nothing_outstanding(client):
    for kind in COVERED.values():
        client.post(APPROVE, data={"kind": kind}, follow_redirects=False)
    assert outstanding(client.settings) == 0


# --------------------------------------------------------------- what is said


def test_a_structural_check_counts_what_is_left_rather_than_what_was_found(client):
    """`value` is the badge, and the badge has to be the open count."""
    before = stored(client.settings, "unit_ending")
    assert before["value"] == 2.0
    first, _second = fingerprints(client.settings, "unit_ending")
    client.post(APPROVE, data={"fingerprint": first}, follow_redirects=False)
    after = stored(client.settings, "unit_ending")
    assert after["value"] == 1.0
    assert "1 z 2 do przeglądu" in after["detail"]


def test_a_version_nobody_has_been_through_is_counted_without_a_settled_share(client):
    """No "z N" until something has been approved - and the count names what
    it counts, rather than the bare "2, np." it used to print."""
    assert stored(client.settings, "numbering_gap")["detail"].startswith(
        "2 miejsca do przeglądu, np. ")


def test_a_settled_check_carries_a_new_fingerprint(client):
    """The finding changed, so a verdict recorded against the old one lapses -
    the contract `Check.fingerprint` keeps everywhere else."""
    before = stored(client.settings, "reading_order")["fingerprint"]
    client.post(APPROVE, data={"kind": "reading_order"}, follow_redirects=False)
    after = stored(client.settings, "reading_order")["fingerprint"]
    assert after and after != before


def test_an_explained_difference_is_not_asked_about(client):
    """`unit_match` fails on the unexplained ones; approving a hyphenation
    settles nothing, because nothing was open."""
    client.post(APPROVE, data={"kind": "hyphenation"}, follow_redirects=False)
    assert not stored(client.settings, "unit_match")["passed"]


def test_the_review_page_stops_asking_for_the_settled_findings(client):
    """The card and the table now agree, which is what was reported."""
    for kind in COVERED.values():
        client.post(APPROVE, data={"kind": kind}, follow_redirects=False)
    page = client.get("/act/DU/1992/86/kontrola").text
    assert "do przeglądu, np." not in page
    assert "wszystkie zatwierdzone" in page


# --------------------------------- what needs a person and what is explained, apart (Z3, Z8)


def test_the_explained_differences_stand_on_their_own_tab_with_the_reason(client):
    page = client.get("/act/DU/1992/86/roznice?karta=wyjasnione").text
    assert "Wyjaśnione przez program (" in page and "Wymaga uwagi (" in page
    assert "Wyraz był przeniesiony" in page          # the reason, in plain words


def test_the_default_tab_shows_what_needs_a_person_and_hides_the_explained(client):
    page = client.get("/act/DU/1992/86/roznice").text
    # The legend of kinds explains every kind in a tooltip, the explained ones
    # too; what may not appear is the reason beside a difference on the tab.
    assert "Wyraz był przeniesiony" not in re.sub(r'title="[^"]*"', "", page)
    assert "brakuje numeru w numeracji" in page


def test_the_two_counts_are_never_summed(client):
    import re

    page = client.get("/act/DU/1992/86/roznice").text
    counts = re.search(r"Wymaga uwagi \((\d+)\).*?Wyjaśnione przez program \((\d+)\)", page, re.S)
    assert counts and counts.group(1) != "0" and counts.group(2) == "1"


# ------------------------------ the tabs narrow the list, not only the table


ROZNICE = "/act/DU/1992/86/roznice"


def cards(page: str) -> int:
    """How many difference cards a page lists."""
    return page.count('class="panel diff-card" id="d-')


def tab_count(page: str, label: str) -> int:
    import re

    return int(re.search(re.escape(label) + r" \((\d+)\)", page).group(1))


def test_the_attention_tab_lists_only_differences_nobody_has_approved(client):
    page = client.get(ROZNICE, params={"karta": "uwaga", "na_stronie": 200}).text
    assert cards(page) == 2 * len(COVERED) == tab_count(page, "Wymaga uwagi")
    assert "zakłado-wego" not in page        # the explained hyphenation is not here


def test_the_explained_tab_lists_only_what_the_program_explained(client):
    page = client.get(ROZNICE, params={"karta": "wyjasnione"}).text
    assert cards(page) == 1 == tab_count(page, "Wyjaśnione przez program")


def test_an_approved_difference_moves_to_the_tab_of_user_approvals(client):
    fingerprint = fingerprints(client.settings, "split_tail")[0]
    client.post(APPROVE, data={"fingerprint": fingerprint}, follow_redirects=False)
    attention = client.get(ROZNICE, params={"karta": "uwaga", "na_stronie": 200}).text
    approved = client.get(ROZNICE, params={"karta": "zatwierdzone"}).text
    assert f'id="d-{fingerprint}"' not in attention
    assert f'id="d-{fingerprint}"' in approved
    assert tab_count(attention, "Wymaga uwagi") == 2 * len(COVERED) - 1
    assert tab_count(approved, "Zatwierdzone przez użytkownika") == cards(approved) == 1


def test_taking_an_approval_back_returns_the_difference_to_the_attention_tab(client):
    fingerprint = fingerprints(client.settings, "split_tail")[0]
    client.post(APPROVE, data={"fingerprint": fingerprint}, follow_redirects=False)
    client.post(UNAPPROVE, data={"fingerprint": fingerprint}, follow_redirects=False)
    attention = client.get(ROZNICE, params={"karta": "uwaga", "na_stronie": 200}).text
    assert f'id="d-{fingerprint}"' in attention


def test_unticking_a_program_explanation_moves_it_to_the_attention_tab(client):
    """A kind the program ticks itself, unticked by a person, is an objection."""
    with Database(client.settings.database_url) as db:
        act = db.get_act("DU/1992/86")
        text_id = db.primary_text(act["id"])["id"]
        unit = db.get_unit_by_path(text_id, "art_1/ust_2/pkt_1")
        db.replace_diffs(act["id"], text_id, [
            *_differences(db, text_id),
            Difference(unit["id"], 3, "reference_end", "poz. 12)", "koniec odesłania")])
        db.conn.commit()
        explained = [r["fingerprint"] for r in db.get_diffs(text_id, kind="reference_end")][0]
    before = client.get(ROZNICE, params={"karta": "wyjasnione"}).text
    assert f'id="d-{explained}"' in before
    client.post(UNAPPROVE, data={"fingerprint": explained}, follow_redirects=False)
    after = client.get(ROZNICE, params={"karta": "uwaga", "na_stronie": 200}).text
    assert f'id="d-{explained}"' in after


def test_paging_keeps_the_tab(client):
    page = client.get(ROZNICE, params={"karta": "uwaga"}).text
    pager = page.split('<div class="pager">', 1)[1].split("</div>", 1)[0]
    assert "roznice?karta=uwaga&amp;na_stronie=50" in pager




# ------------------------------------------------- the summary, and the old address


def test_the_summary_does_not_list_the_differences(client):
    page = client.get("/act/DU/1992/86/kontrola").text
    assert cards(page) == 0
    assert "Co tu sprawdzamy" in page
    assert f'<span class="liczba">{2 * len(COVERED)}</span>' in page




def test_the_export_of_the_differences_carries_every_one_and_that_of_kontrola_none(client):
    page = client.get("/act/DU/1992/86/roznice", params={"export": 1}).text
    assert cards(page) == 2 * len(COVERED) + 1
    assert cards(client.get("/act/DU/1992/86/kontrola", params={"export": 1}).text) == 0


def test_a_check_settled_by_differences_offers_no_separate_verdict(client):
    """`reattached` is answered by approving its differences, not by a second
    "oznacz jako sprawdzone"; a check that is not, still offers one."""
    import re

    page = client.get("/act/DU/1992/86/kontrola").text
    forms = re.findall(r'name="name" value="([a-z_]+)"', page)
    assert not set(forms) & set(COVERED)
    assert "Rozstrzygane w różnicach" in page
