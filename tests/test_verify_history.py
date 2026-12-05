"""The check that asks the version before this one what it had.

Built against a database rather than the `stored` fixture, for the same reason
`verify_identity`'s tests are: the question is about two versions, and neither
a PDF nor a parse can answer it.
"""

import pytest

from conftest import build, line
from helpers.acts import META
from polish_law_toolkit.db import Database
from polish_law_toolkit.parsing.markers import covered_numbers
from polish_law_toolkit.verify import verify_against_history
from polish_law_toolkit.identity.assign import assign_nodes


@pytest.fixture
def db(tmp_path):
    with Database(tmp_path / "acts.sqlite3") as database:
        yield database


def version(db, act_id, file_name, lines, valid_from, previous=None,
            kind="official"):
    """One dated version, reconciled against the one before it."""
    text_id = db.replace_text(
        act_id, text_type="U", text_type_label=f"t.j. {valid_from}",
        file_name=file_name, source_url="", source_format="pdf",
        sha256=file_name * 4, byte_size=1, page_count=1, basis_note=None,
        stats={}, warnings=[], make_primary=False,
    )
    db.insert_units(act_id, text_id, build(lines))
    db.place_version(text_id, kind=kind, valid_from=valid_from)
    assign_nodes(db, act_id, text_id, db.get_units(text_id),
                 db.get_units(previous) if previous else None, previous)
    db.conn.commit()
    return text_id


def lost(db, act_id, text_id):
    return next(c for c in verify_against_history(db, act_id, text_id)
                if c.name == "articles_lost")


THREE = [
    line(97, "Art. 1. Ustawa reguluje opodatkowanie."),
    line(97, "Art. 2. Zwalnia się dochody z gospodarki leśnej."),
    line(97, "Art. 3. Ustawa wchodzi w życie z dniem ogłoszenia."),
]


def test_an_article_the_previous_version_had_and_this_one_lacks_is_reported(db):
    """The shape of the VAT 2023 defect: a reader that stopped part way."""
    act_id = db.upsert_act(META)
    first = version(db, act_id, "a.pdf", THREE, "2010-01-01")
    second = version(db, act_id, "b.pdf", THREE[:1], "2020-01-01", previous=first)

    check = lost(db, act_id, second)

    assert not check.passed
    assert check.items == ["2", "3"]
    assert check.value == 2.0
    assert "2 z 3 artykułów" in check.detail


def test_an_article_the_act_repealed_is_still_printed_and_not_reported_as_lost(db):
    """`(uchylony)` is the act's own word and keeps the designation on the page.

    This is the whole reason the check can be this blunt: repeal does not take
    an article out of a tekst jednolity, so absence is never the law speaking.
    """
    act_id = db.upsert_act(META)
    first = version(db, act_id, "a.pdf", THREE, "2010-01-01")
    second = version(db, act_id, "b.pdf", [
        line(97, "Art. 1. Ustawa reguluje opodatkowanie."),
        line(97, "Art. 2. (uchylony)"),
        line(97, "Art. 3. Ustawa wchodzi w życie z dniem ogłoszenia."),
    ], "2020-01-01", previous=first)

    assert lost(db, act_id, second).passed


def test_articles_the_newer_version_adds_are_not_reported_as_lost(db):
    act_id = db.upsert_act(META)
    first = version(db, act_id, "a.pdf", THREE[:2], "2010-01-01")
    second = version(db, act_id, "b.pdf", THREE, "2020-01-01", previous=first)

    check = lost(db, act_id, second)

    assert check.passed
    assert "są wszystkie artykuły z wersji 2010-01-01 (2)" in check.detail


def test_the_first_version_of_an_act_is_not_asked_about_lost_articles(db):
    act_id = db.upsert_act(META)
    only = version(db, act_id, "a.pdf", THREE, "2010-01-01")

    check = lost(db, act_id, only)

    assert not check.applicable
    assert not check.passed          # inapplicable, never a silent pass


def test_a_derived_version_is_asked_about_lost_articles(db):
    """Unlike `identity` and `chain`, which a derived version cannot answer.

    Applying an amendment never deletes a provision - it writes `(uchylony)`
    into the wording or marks the row `removed` - so a derived version missing
    an article is missing it to a defect, and the question is a fair one.
    """
    act_id = db.upsert_act(META)
    first = version(db, act_id, "a.pdf", THREE, "2010-01-01")
    second = version(db, act_id, "b.pdf", THREE[:1], "2020-01-01",
                     previous=first, kind="derived")

    check = lost(db, act_id, second)

    assert check.applicable
    assert not check.passed
    assert check.items == ["2", "3"]


def test_a_range_printed_as_one_header_matches_the_same_articles_printed_apart(db):
    """`Art. 29-36` is one row standing for eight, and the next text may print
    all eight - a difference between typesetters, not between versions."""
    act_id = db.upsert_act(META)
    first = version(db, act_id, "a.pdf", [
        line(97, "Art. 1. Ustawa reguluje opodatkowanie."),
        line(97, "Art. 29-36. (uchylone)"),
    ], "2010-01-01")
    second = version(db, act_id, "b.pdf", [
        line(97, "Art. 1. Ustawa reguluje opodatkowanie."),
        *[line(97, f"Art. {n}. (uchylony)") for n in range(29, 37)],
    ], "2020-01-01", previous=first)

    assert lost(db, act_id, second).passed


def test_a_range_still_reports_the_articles_that_really_went_missing(db):
    """Expanding the range must not turn the check off for the span it covers."""
    act_id = db.upsert_act(META)
    first = version(db, act_id, "a.pdf", [
        line(97, "Art. 1. Ustawa reguluje opodatkowanie."),
        line(97, "Art. 29-36. (uchylone)"),
    ], "2010-01-01")
    second = version(db, act_id, "b.pdf", [
        line(97, "Art. 1. Ustawa reguluje opodatkowanie."),
    ], "2020-01-01", previous=first)

    check = lost(db, act_id, second)

    assert not check.passed
    assert check.items == ["29", "30", "31", "32", "33", "34", "35", "36"]


def test_the_lost_articles_are_named_so_a_verdict_outlives_a_reimport(db):
    """The fingerprint is computed from `items` and `value`, so a settled
    finding must not go on covering a later, larger one."""
    act_id = db.upsert_act(META)
    first = version(db, act_id, "a.pdf", THREE, "2010-01-01")
    one_gone = version(db, act_id, "b.pdf", THREE[:2], "2020-01-01", previous=first)
    two_gone = version(db, act_id, "c.pdf", THREE[:1], "2030-01-01",
                       previous=one_gone)

    assert lost(db, act_id, one_gone).fingerprint != lost(db, act_id, two_gone).fingerprint


def test_a_range_that_cannot_be_read_with_certainty_stays_one_designation():
    """`expand_range` refuses rather than guesses, and the caller keeps the
    printing - an invented article would be worse than an unexpanded one."""
    assert covered_numbers("29-36") == tuple(str(n) for n in range(29, 37))
    assert covered_numbers("27c-27e") == ("27c", "27d", "27e")
    assert covered_numbers("36-29") == ("36-29",)      # does not climb
    assert covered_numbers("4[1]") == ("4[1]",)        # a superscript index
    assert covered_numbers("5") == ("5",)


def test_an_article_whose_header_the_print_no_longer_has_is_explained_not_lost(db):
    """K22.1: the Kancelaria drops a long-repealed article from a later edition."""
    from polish_law_toolkit.verify.model import Check
    act_id = db.upsert_act(META)
    first = version(db, act_id, "a.pdf", THREE, "2010-01-01")
    second = version(db, act_id, "b.pdf", THREE[:1], "2020-01-01", previous=first)

    # The independent recount found no header for art. 2 or 3 in the file.
    asked = [Check(name="article_recount", label="x", passed=True, detail="")]
    check = next(c for c in verify_against_history(db, act_id, second, asked)
                 if c.name == "articles_lost")
    assert check.passed and "pominięte w druku" in check.detail

    # With the header of art. 3 in the file and missing from the tree, it is a loss.
    asked = [Check(name="article_recount", label="x", passed=False, detail="", items=["3"])]
    check = next(c for c in verify_against_history(db, act_id, second, asked)
                 if c.name == "articles_lost")
    assert not check.passed and check.items == ["3"]
    assert "artykuł pominięty w druku" in check.detail


def test_a_predecessor_much_poorer_in_articles_than_this_version_makes_the_comparison_unreliable(db):
    act_id = db.upsert_act(META)
    first = version(db, act_id, "a.pdf", THREE[:1], "2010-01-01")
    second = version(db, act_id, "b.pdf", THREE, "2020-01-01", previous=first)

    check = lost(db, act_id, second)

    assert not check.applicable and "niewiarygodne" in check.detail
