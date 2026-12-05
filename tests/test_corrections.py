"""Correcting the parser's reading of a file, and the record of having done it.

Three things are being asserted here, and they are three different claims.

That a correction **changes the reading**: the builder consults it at the
points where it decides anything about a line, so a line filed under the wrong
provision moves, a unit the parser invented goes away, one it never saw comes
into being, a stamp read as text drops out and a title set flush left is read
as one.

That it **survives**: a correction lives beside the units rather than in them
and is replayed at every parse, so a re-import - which deletes every unit and
every source line of the text - leaves it in force.  And that when it stops
matching it **lapses out loud**, because a correction that quietly stopped
applying is worse than one that never did.

That the **history is kept**: what the parser had read when somebody disagreed
with it, which finding they were answering, and what the parser has said about
that fragment at every parse since.
"""

import json

import pytest

from helpers.acts import TREE_LINES, store
from helpers.pdf import LADDER, built, line, numbered
from polish_law_toolkit import corrections as C
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.db.corrections import scope_key_of
from polish_law_toolkit.graph import import_act
from polish_law_toolkit.parsing import build_tree
from polish_law_toolkit.pdf.model import PdfDocument
from polish_law_toolkit.verify import verify_corrections
from test_pipeline import StubClient


def run(lines=TREE_LINES, fixes=None):
    """The tree the builder makes of these lines, with corrections replayed."""
    root, builder = built(numbered(list(lines)), LADDER, fixes)
    return root, builder


def placed(corrections, lines=TREE_LINES):
    return C.locate(corrections, numbered(list(lines)))


def cited(root, citation):
    return next((u for u in root.walk() if u.citation == citation), None)


def fix(kind, text, value, **kw):
    return C.Correction(kind=kind, anchor=C.anchor_of(text), value=value, **kw)


# --------------------------------------------------------------- overriding


def test_a_line_goes_where_the_operator_says():
    """The case the editor exists for: a line filed under the wrong provision.

    The parser reads the dash line as the *część wspólna* of the ustęp, which
    is what its indentation says.  The operator says it is the tail of `lit. b`.
    Both readings are available; only one of them is right, and until now the
    only thing anybody could say about it was "approved".
    """
    before, _ = run()
    assert "w zakresie" in cited(before, "art. 1 ust. 2").own_text()

    after, _ = run(fixes=placed([
        fix("line_goes_to", TREE_LINES[6].text, "art. 1 ust. 2 pkt 2 lit. b")]))
    assert "w zakresie" not in cited(after, "art. 1 ust. 2").own_text()
    assert "w zakresie" in cited(after, "art. 1 ust. 2 pkt 2 lit. b").own_text()


def test_the_parsers_own_choice_is_kept_beside_the_correction():
    """`source_lines.intended_unit_id` goes on recording both readings.

    Not decoration: it is what lets the editor show, at every later parse and
    not only at the one where somebody said it, which reading was overridden.
    """
    _root, builder = run(fixes=placed([
        fix("line_goes_to", TREE_LINES[6].text, "art. 1 ust. 2 pkt 2 lit. b")]))
    overridden = [a for a in builder.assignments if a.reattached_from is not None]
    assert [a.reattached_from.label for a in overridden] == ["Ustęp 2"]


def test_a_tiret_the_operator_says_opens_is_not_refused_as_a_dash_in_a_sentence():
    """The parser reads a dash after a line with no colon as part of the
    sentence; a person who has looked at the page says otherwise."""
    lines = [
        line(97, "Art. 1. 1. Zwalnia się od podatku dochody"),
        line(71, "– rolnicze;"),
        line(97, "2. Drugi ustęp."),
    ]
    root, builder = run(lines)
    assert cited(root, "art. 1 ust. 1 tiret 1") is None
    forced, _ = run(lines, placed([fix("line_opens", lines[1].text, "tiret 1")], lines))
    assert cited(forced, "art. 1 ust. 1 tiret 1") is not None


def test_a_unit_the_parser_invented_can_be_removed():
    """An empty `line_opens` says the line opens nothing.

    Which is the only way to undo a marker read where there was none - the
    `swallowed_marker` and `unit_text` findings both describe this and neither
    could be acted on.
    """
    after, _ = run(fixes=placed([fix("line_opens", TREE_LINES[5].text, "")]))
    assert cited(after, "art. 1 ust. 2 pkt 2 lit. b") is None
    assert "z hodowli" in cited(after, "art. 1 ust. 2 pkt 2").own_text()


def test_a_unit_the_parser_never_saw_can_be_created():
    after, _ = run(fixes=placed([fix("line_opens", TREE_LINES[6].text, "pkt 3")]))
    created = cited(after, "art. 1 ust. 2 pkt 3")
    assert created is not None
    assert "w zakresie" in created.own_text()


def test_a_line_can_be_read_as_the_operator_says_it_reads():
    after, _ = run(fixes=placed([
        fix("line_text", TREE_LINES[2].text, "1) dochody z gospodarki leśnej i rybnej;")]))
    assert cited(after, "art. 1 ust. 2 pkt 1").own_text().endswith("leśnej i rybnej;")


def test_a_wording_can_be_replaced_outright():
    """The escape hatch, for what the lines cannot express."""
    root, _ = run()
    lapsed = C.apply_wording(root, [fix("unit_wording", "z hodowli;",
                                        "z hodowli zwierząt;", slot="text")])
    assert lapsed == []
    unit = cited(root, "art. 1 ust. 2 pkt 2 lit. b")
    assert unit.text == "z hodowli zwierząt;"
    assert unit.corrected is True


def test_a_provision_not_open_here_is_refused_rather_than_reached_for():
    """Appending to a closed unit would store text out of reading order.

    `reading_order` would then rightly report it, so the correction would have
    replaced one finding with another.  Declined instead, with the reason.
    """
    after, builder = run(fixes=placed([
        fix("line_goes_to", TREE_LINES[6].text, "art. 99 ust. 1")]))
    assert [why for _fix, why in builder.unplaced] == [
        C.NOT_OPEN_HERE.format(value="art. 99 ust. 1")]
    # and the parser's own reading stands, rather than the line going missing
    assert "w zakresie" in cited(after, "art. 1 ust. 2").own_text()


def test_a_line_that_opens_a_unit_cannot_be_sent_elsewhere_in_silence():
    """Its words are that unit's own first words; there is nowhere to send them.

    Refused rather than ignored, and the refusal names the way round it: say
    the line does not start a provision, and then say where it belongs.
    """
    _after, builder = run(fixes=placed([
        fix("line_goes_to", TREE_LINES[2].text, "art. 1 ust. 1")]))
    assert [why for _fix, why in builder.unplaced] == [C.OPENS_A_UNIT]


def test_a_marker_that_is_not_one_is_refused():
    _after, builder = run(fixes=placed([
        fix("line_opens", TREE_LINES[2].text, "zupełnie nie oznaczenie")]))
    assert builder.unplaced and "to nie oznaczenie przepisu" in builder.unplaced[0][1]


# ------------------------------------------------------------------ anchors


def test_a_correction_is_keyed_on_the_line_not_on_its_number():
    """One line inserted anywhere earlier moves every ordinal after it."""
    shifted = [line(71, "wtrącony wiersz"), *TREE_LINES]
    correction = fix("line_goes_to", TREE_LINES[6].text, "art. 1 ust. 2 pkt 2 lit. b",
                     ordinal_hint=6)
    assert placed([correction], shifted).by_index.keys() == {7}


def test_a_line_whose_text_is_gone_lapses_with_its_reason():
    correction = fix("line_goes_to", "wiersz, którego tam nie ma", "art. 1 ust. 1")
    outcome = placed([correction])
    assert outcome.by_index == {}
    assert [why for _fix, why in outcome.lapsed] == [C.GONE]


def test_a_repeated_line_is_settled_by_its_neighbours():
    twice = [*TREE_LINES, line(71, "1) dochody z gospodarki leśnej;")]
    text = "1) dochody z gospodarki leśnej;"
    blind = fix("line_goes_to", text, "art. 1 ust. 1")
    assert "występuje 2 razy" in placed([blind], twice).lapsed[0][1]

    guarded = fix("line_goes_to", text, "art. 1 ust. 1",
                  guard=C.guard_of(TREE_LINES[1].text, TREE_LINES[3].text))
    assert placed([guarded], twice).by_index.keys() == {2}


# ------------------------------------------- what is text, and what is a title

#: A page number the furniture pass missed, between the two litery - which the
#: parser has no choice but to read as more of `lit. a`.
STAMPED = [*TREE_LINES[:5], line(97, "– 12 –"), *TREE_LINES[5:]]


def _document(lines):
    """Lines as `build_tree` reads them, furniture and all - `run` feeds the
    builder directly and so never sees what `_feed_body` leaves out."""
    return PdfDocument(page_count=1, body_size=12.0, lines=numbered(lines),
                       indent_ladder=list(LADDER))


def test_a_skipped_line_feeds_no_unit_and_moves_no_marker():
    before, _ = run(STAMPED)
    assert "12" in cited(before, "art. 1 ust. 2 pkt 2 lit. a").own_text()

    after, builder = run(STAMPED, placed([fix("line_skip", "– 12 –", C.SKIP)], STAMPED))
    assert cited(after, "art. 1 ust. 2 pkt 2 lit. a").own_text() == "z uprawy zbóż,"
    assert cited(after, "art. 1 ust. 2 pkt 2 lit. b") is not None
    assert [a.role for a in builder.assignments if a.line_index == 5] == ["skipped"]


def test_other_fixes_on_a_skipped_line_lapse_by_name():
    """A skip wins; what else was said about the line is declined out loud,
    because a correction that looks applied and is not is the one outcome
    none of this may produce."""
    retext = fix("line_text", "– 12 –", "coś innego")
    _root, builder = run(STAMPED, placed([fix("line_skip", "– 12 –", C.SKIP), retext],
                                         STAMPED))
    assert (retext, C.SKIPPED_LINE) in builder.unplaced


def test_a_furniture_line_the_operator_says_to_read_joins_the_text():
    """The page-furniture pass knows a footer by where it sits and how often it
    repeats, and a short sentence at the foot of a page can pass both."""
    def lines():
        taken = [line(ln.x0, ln.text) for ln in TREE_LINES[:6]]
        footer = line(120, "oraz z sadownictwa;")
        footer.kind = "footer"
        return [*taken, footer, line(TREE_LINES[6].x0, TREE_LINES[6].text)]

    before = build_tree(_document(lines()))
    assert "sadownictwa" not in cited(before.root, "art. 1 ust. 2 pkt 2 lit. b").own_text()

    doc = _document(lines())
    after = build_tree(doc, fixes=C.locate(
        [fix("line_skip", "oraz z sadownictwa;", C.READ)], doc.lines))
    assert cited(after.root, "art. 1 ust. 2 pkt 2 lit. b").own_text() == \
        "z hodowli; oraz z sadownictwa;"
    assert after.lapsed == []


def test_a_correction_on_an_annex_line_lapses_rather_than_doing_nothing():
    """Annexes are copied verbatim and read no corrections."""
    annexed = [line(ln.x0, ln.text) for ln in TREE_LINES]
    tail = line(71, "Załącznik nr 1")
    tail.kind = "annex"
    doc = _document([*annexed, tail])
    skip = fix("line_skip", "Załącznik nr 1", C.SKIP)
    result = build_tree(doc, fixes=C.locate([skip], doc.lines))
    assert (skip, C.ANNEX_LINE) in result.lapsed


#: A chapter heading set flush left, as a paragraph - so the parser reads both
#: its lines as the last words of `art. 1`.
FLUSH_HEADING = [
    line(97, "Art. 1. Ustawa reguluje opodatkowanie dochodów osób prawnych."),
    line(97, "Rozdział 2"),
    line(97, "Przepisy końcowe"),
    line(97, "Art. 2. Ustawa wchodzi w życie z dniem ogłoszenia."),
]


def test_a_line_the_operator_calls_a_heading_opens_it_and_takes_its_title():
    before, _ = run(FLUSH_HEADING)
    assert "Rozdział 2" in cited(before, "art. 1").own_text()

    after, _ = run(FLUSH_HEADING, placed([
        fix("line_role", "Rozdział 2", C.AS_HEADING),
        fix("line_role", "Przepisy końcowe", C.AS_HEADING)], FLUSH_HEADING))
    assert "Rozdział" not in cited(after, "art. 1").own_text()
    chapter = next(u for u in after.walk() if u.unit_type == "chapter")
    assert chapter.heading == "Przepisy końcowe"
    assert any(u.citation == "art. 2" for u in chapter.walk())


def test_a_title_with_nothing_to_belong_to_is_refused_by_name():
    title = fix("line_role", TREE_LINES[2].text, C.AS_HEADING)
    _root, builder = run(fixes=placed([title]))
    assert (title, C.NO_HEADING_HERE) in builder.unplaced


def test_a_line_the_operator_calls_text_is_not_taken_for_a_title():
    """Centred and bold are all the parser has to go on, and both lie."""
    lines = [
        line(97, "Art. 1. Ustawa reguluje opodatkowanie dochodów osób prawnych."),
        line(97, "Rozdział 2", centered=True),
        line(97, "wyłącznie w zakresie określonym w art. 1.", centered=True),
    ]
    before, _ = run(lines)
    chapter = next(u for u in before.walk() if u.unit_type == "chapter")
    assert chapter.heading == "wyłącznie w zakresie określonym w art. 1."

    after, builder = run(lines, placed([
        fix("line_role", "wyłącznie w zakresie określonym w art. 1.", C.AS_TEXT)], lines))
    chapter = next(u for u in after.walk() if u.unit_type == "chapter")
    assert not chapter.heading
    assert [a.role for a in builder.assignments if a.line_index == 2] != ["heading_title"]


@pytest.mark.parametrize("kind, value, role, caught", [
    ("line_skip", C.SKIP, "running_head", True),
    ("line_skip", C.SKIP, "text", False),
    ("line_skip", C.READ, "text", True),
    ("line_skip", C.READ, "running_head", False),
    ("line_role", C.AS_HEADING, "heading_title", True),
    ("line_role", C.AS_HEADING, "text", False),
    ("line_role", C.AS_TEXT, "text", True),
    ("line_role", C.AS_TEXT, "heading", False),
])
def test_caught_up_notices_when_the_parser_now_reads_a_line_the_same_way(
        kind, value, role, caught):
    assert C.caught_up(fix(kind, "x", value), {"role": role}) is caught


def test_every_kind_is_described_in_a_sentence():
    for kind, value in (("line_skip", C.SKIP), ("line_skip", C.READ),
                        ("line_role", C.AS_HEADING), ("line_role", C.AS_TEXT)):
        said = C.describe(fix(kind, "x", value))
        assert said.startswith("Wiersz") and said.endswith(".")


# ------------------------------------------------------------------ storage


@pytest.fixture
def act(tmp_path):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    with Database(settings.database_url) as db:
        act_id, text_id, _ = store(db, source_lines=True)
        yield settings, db, act_id, text_id


def record(db, act_id, text_id, **kw):
    text = db.get_text(text_id)
    defaults = {"scope": "text", "scope_key": scope_key_of(text),
                "kind": "line_goes_to", "value": "art. 1 ust. 1",
                "parser_read": {"goes_to": "art. 1 ust. 2"}}
    return db.save_correction(act_id, **{**defaults, **kw})


def test_changing_your_mind_adds_a_row_and_keeps_the_old_one(act):
    _settings, db, act_id, text_id = act
    anchor = C.anchor_of(TREE_LINES[6].text)
    first = record(db, act_id, text_id, anchor=anchor, value="art. 1 ust. 1")
    second = record(db, act_id, text_id, anchor=anchor, value="art. 1 ust. 2 pkt 1")

    in_force = db.corrections_in_force(act_id, "text", scope_key_of(db.get_text(text_id)))
    assert [r["id"] for r in in_force] == [second]
    history = db.correction_history(act_id, "text",
                                    scope_key_of(db.get_text(text_id)),
                                    anchor, "line_goes_to")
    assert [r["id"] for r in history] == [first, second]
    assert history[1]["supersedes"] == first
    assert history[0]["withdrawn_at"] is not None


def test_withdrawing_does_not_erase_that_it_was_made(act):
    _settings, db, act_id, text_id = act
    anchor = C.anchor_of(TREE_LINES[6].text)
    made = record(db, act_id, text_id, anchor=anchor)
    db.withdraw_correction(made)

    assert db.corrections_in_force(act_id, "text", scope_key_of(db.get_text(text_id))) == []
    assert db.correction(made)["withdrawn_at"] is not None
    assert len(db.corrections_for_act(act_id)) == 1


def test_what_it_was_an_answer_to_outlives_the_finding(act):
    """`because_said` is frozen at the moment of correction.

    The finding's fingerprint lapses the moment its text changes - that is the
    contract every approval here keeps - but "what was this an answer to" is a
    question about the past, and the past does not lapse.
    """
    _settings, db, act_id, text_id = act
    made = record(db, act_id, text_id, anchor=C.anchor_of(TREE_LINES[6].text),
                  because_kind="roznica", because_fingerprint="deadbeef",
                  because_said="Poprawki parsera — art. 1 ust. 2")
    row = db.correction(made)
    assert row["because_said"] == "Poprawki parsera — art. 1 ust. 2"
    assert row["because_kind"] == "roznica"
    assert row["parser_version"]


def test_every_parse_adds_a_reading(act):
    _settings, db, act_id, text_id = act
    made = record(db, act_id, text_id, anchor=C.anchor_of(TREE_LINES[6].text))
    for _pass in range(3):
        db.record_reading(made, outcome="applied", text_id=text_id,
                          parser_read={"goes_to": "art. 1 ust. 2"})
    db.conn.commit()
    log = db.correction_readings(made)
    assert len(log) == 3
    assert {r["parser_version"] for r in log} == {db.correction(made)["parser_version"]}


def test_a_lapse_is_written_down_rather_than_left_silent(act):
    _settings, db, act_id, text_id = act
    made = record(db, act_id, text_id, anchor=C.anchor_of(TREE_LINES[6].text))
    db.record_reading(made, outcome="lapsed", text_id=text_id, why=C.GONE)
    db.conn.commit()
    assert db.correction(made)["lapsed"] == C.GONE
    assert db.correction_readings(made)[-1]["outcome"] == "lapsed"


def test_a_parser_that_caught_up_is_noticed(act):
    """When the parser reads it the way the correction does, it is unnecessary.

    Which is the reason a reading is recorded at every parse rather than once:
    an override nobody needs any more is work somebody can stop carrying.
    """
    _settings, db, act_id, text_id = act
    made = record(db, act_id, text_id, anchor=C.anchor_of(TREE_LINES[6].text),
                  value="art. 1 ust. 1")
    row = db.correction(made)
    assert C.caught_up(C.read_row(row), {"goes_to": "art. 1 ust. 1"})
    assert not C.caught_up(C.read_row(row), {"goes_to": "art. 1 ust. 2"})


# ------------------------------------------------------------------- checks


def test_the_check_fails_while_anything_is_outstanding(act):
    _settings, db, act_id, text_id = act
    text = db.get_text(text_id)
    assert verify_corrections(db, act_id, text)[0].passed

    made = record(db, act_id, text_id, anchor=C.anchor_of(TREE_LINES[6].text))
    waiting = verify_corrections(db, act_id, text)[0]
    assert not waiting.passed and "czeka na przebudowę tekstu" in waiting.detail

    db.mark_corrections_applied([made])
    assert verify_corrections(db, act_id, text)[0].passed

    db.record_reading(made, outcome="lapsed", text_id=text_id, why=C.GONE)
    db.conn.commit()
    gone = verify_corrections(db, act_id, text)[0]
    assert not gone.passed and "przestała pasować do pliku" in gone.detail


# -------------------------------------------------------- through an import


@pytest.fixture
def imported(tmp_path):
    """One act read from its fixture PDF, through the whole graph."""
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    db = Database(settings.database_url)
    client = StubClient(settings)
    state = import_act("DU/1992/86", client, db, text_type="U")
    assert not state.get("error"), state.get("error")
    yield settings, db, client, state
    db.close()


def _first_line_of_a_unit(db, text_id):
    """A line the parser filed under some provision, and that provision."""
    units = {u["id"]: u for u in db.get_units(text_id)}
    for row in db.get_source_lines(text_id):
        if row["unit_id"] in units and row["role"] == "text":
            return row, units[row["unit_id"]]
    raise AssertionError("no continuation line in the fixture")


def test_a_correction_survives_a_re_import(imported):
    """The claim the whole design rests on.

    A re-import deletes the `act_texts` row and everything cascading from it -
    every unit, every source line, every check and difference.  The correction
    is not among them, and the second parse replays it.
    """
    settings, db, client, _state = imported
    text = db.primary_text(db.get_act("DU/1992/86")["id"])
    act_id = db.get_act("DU/1992/86")["id"]
    row, _unit = _first_line_of_a_unit(db, text["id"])

    made = db.save_correction(
        act_id, scope="text", scope_key=scope_key_of(text), kind="line_text",
        anchor=C.anchor_of(row["text"]), value="zupełnie inna treść wiersza",
        ordinal_hint=row["ordinal"], parser_read={"text": row["text"]})

    again = import_act("DU/1992/86", client, db, text_type="U")
    assert not again.get("error"), again.get("error")

    still = db.corrections_in_force(act_id, "text", scope_key_of(text))
    assert [r["id"] for r in still] == [made]
    assert db.correction(made)["lapsed"] is None
    # and the second parse wrote down what it made of the fragment
    assert db.correction_readings(made)[-1]["outcome"] == "applied"

    rebuilt = db.primary_text(act_id)
    assert any("zupełnie inna treść wiersza" in (u["text"] or "")
               or "zupełnie inna treść wiersza" in (u["intro_text"] or "")
               or "zupełnie inna treść wiersza" in (u["outro_text"] or "")
               for u in db.get_units(rebuilt["id"]))


def test_a_correction_whose_line_changed_lapses_and_says_so(imported):
    settings, db, client, _state = imported
    act_id = db.get_act("DU/1992/86")["id"]
    text = db.primary_text(act_id)

    made = db.save_correction(
        act_id, scope="text", scope_key=scope_key_of(text), kind="line_text",
        anchor=C.anchor_of("wiersza o tej treści w pliku nie ma"),
        value="cokolwiek", parser_read={})

    again = import_act("DU/1992/86", client, db, text_type="U")
    assert not again.get("error"), again.get("error")

    assert db.correction(made)["lapsed"] == C.GONE
    log = db.correction_readings(made)
    assert log[-1]["outcome"] == "lapsed" and log[-1]["why"] == C.GONE


def test_the_frozen_reading_is_not_rewritten_by_a_later_parse(imported):
    """`parser_read` is what the parser said *then*, and stays that.

    What it says now is `correction_readings`, one row per parse.  Collapsing
    the two would lose the only record of what somebody was disagreeing with.
    """
    settings, db, client, _state = imported
    act_id = db.get_act("DU/1992/86")["id"]
    text = db.primary_text(act_id)
    row, unit = _first_line_of_a_unit(db, text["id"])

    made = db.save_correction(
        act_id, scope="text", scope_key=scope_key_of(text), kind="line_goes_to",
        anchor=C.anchor_of(row["text"]), value=unit["citation"],
        ordinal_hint=row["ordinal"],
        parser_read={"goes_to": "coś, co parser mówił wtedy"})

    import_act("DU/1992/86", client, db, text_type="U")

    assert json.loads(db.correction(made)["parser_read"])["goes_to"] == \
        "coś, co parser mówił wtedy"
    now = json.loads(db.correction_readings(made)[-1]["parser_read"] or "{}")
    assert now.get("goes_to") == unit["citation"]


def test_a_hand_corrected_unit_says_so_in_the_reading_view(imported):
    settings, db, client, _state = imported
    act_id = db.get_act("DU/1992/86")["id"]
    text = db.primary_text(act_id)
    unit = next(u for u in db.get_units(text["id"]) if u["text"])

    db.save_correction(
        act_id, scope="text", scope_key=scope_key_of(text), kind="unit_wording",
        anchor=C.anchor_of(unit["text"]), slot="text",
        value="brzmienie wpisane ręcznie", parser_read={"text": unit["text"]})

    import_act("DU/1992/86", client, db, text_type="U")

    rebuilt = db.primary_text(act_id)
    assert db.corrected_units(rebuilt["id"])


def test_a_line_read_as_the_signature_can_be_given_back_to_the_act():
    """Every correction the parser makes on its own is listed for review, and
    each must be undoable: saying the signature line is text puts it back."""
    lines = [
        line(97, "Art. 164. Ustawa wchodzi w życie z dniem 1 stycznia 2025 r."),
        line(360, "Prezydent Rzeczypospolitej Polskiej: A. Duda"),
    ]
    before, builder = run(lines)
    assert [a.role for a in builder.assignments if a.line_index == 1] == ["signature"]

    after, builder = run(lines, placed([
        fix("line_role", "Prezydent Rzeczypospolitej Polskiej: A. Duda", C.AS_TEXT)], lines))
    art = next(u for u in after.walk() if u.label == "Art. 164")
    assert art.text.endswith("A. Duda")


# ---------------------------------------------------- text between two items
#
# Art. 16a ust. 2 of the CIT: pkt 3 ends "... dokonuje korzystający", then a line
# "– zwane także środkami trwałymi;" set at the ustęp's column, then pkt 4.  The
# words are neither a common part (an enumeration cannot go on after its common
# part) nor really the tail of pkt 3 (they define what the ustęp says), and
# geometry cannot tell that from a punkt that lost its indent.  Only a person can.

BETWEEN = [
    line(97, "Art. 1. 1. Ustawa reguluje opodatkowanie dochodów osób prawnych."),
    line(97, "2. Amortyzacji podlegają również:"),
    line(71, "1) inwestycje w obcych środkach trwałych,"),
    line(71, "2) budynki i budowle wybudowane na cudzym gruncie,"),
    line(71, "3) składniki majątku wykorzystywane na podstawie umowy najmu"),
    line(71, "– zwane także środkami trwałymi;"),
    line(71, "4) tabor transportu morskiego w budowie."),
]


def test_without_a_correction_a_line_between_two_items_is_read_as_before():
    """Nothing is inferred: 1600-odd lines in the real acts look exactly like this
    and are ordinary wrapped tails, so the reading stays what it always was."""
    root, builder = run(BETWEEN, None)
    assert cited(root, "art. 1 ust. 2 pkt 3").text.endswith("środkami trwałymi;")
    assert not any(u.unit_type == "interlude" for u in root.walk())
    assert [a.role for a in builder.assignments if a.role == "reattached"] == ["reattached"]


def test_a_line_the_operator_calls_an_interlude_stands_between_the_items_it_interrupts():
    root, builder = run(BETWEEN, placed([
        fix("line_interlude", BETWEEN[5].text, "art. 1 ust. 2")], BETWEEN))
    section = cited(root, "art. 1 ust. 2")
    assert [c.unit_type for c in section.children] == [
        "point", "point", "point", "interlude", "point"]
    assert cited(root, "art. 1 ust. 2 pkt 3").text == (
        "składniki majątku wykorzystywane na podstawie umowy najmu")
    interlude = section.children[3]
    assert interlude.text == "– zwane także środkami trwałymi;"
    assert interlude.citation == "art. 1 ust. 2 wrzutka po 3"
    assert interlude.path == "art_1/ust_2/wrzutka_3"
    assert cited(root, "art. 1 ust. 2 pkt 4").text.startswith("tabor transportu")
    assert section.outro_text is None
    # Read back in order, the words sit where the PDF printed them.
    assert section.full_text().index("najmu") < section.full_text().index(
        "zwane także") < section.full_text().index("tabor")
    assert [a.role for a in builder.assignments if a.role == "reattached"] == []


def test_an_interlude_that_runs_to_a_second_line_keeps_both():
    lines = BETWEEN[:6] + [line(71, "oraz ich części składowe;")] + BETWEEN[6:]
    root, _ = run(lines, placed([
        fix("line_interlude", BETWEEN[5].text, "art. 1 ust. 2")], lines))
    section = cited(root, "art. 1 ust. 2")
    assert [c.unit_type for c in section.children][-2:] == ["interlude", "point"]
    assert section.children[3].text == "– zwane także środkami trwałymi; oraz ich części składowe;"


def test_an_interlude_is_refused_where_there_is_no_enumeration_to_interrupt():
    _root, builder = run(BETWEEN, placed([
        fix("line_interlude", BETWEEN[5].text, "art. 1 ust. 1")], BETWEEN))
    assert [reason for _fix, reason in builder.unplaced] == [
        C.NOT_OPEN_HERE.format(value="art. 1 ust. 1")]


def test_a_stored_interlude_sits_between_its_neighbours_and_reads_in_order(tmp_path):
    """What the tree says has to survive the database, and `reading_order` has
    to agree it is where the PDF printed it - the finding the same line raised
    when the only thing anybody could do was send it to the ustęp."""
    from helpers.acts import META
    from polish_law_toolkit.diffing import assignments_to_lines
    from polish_law_toolkit.diffing.reading import reading_order_problems

    lines = numbered(list(BETWEEN))
    root, builder = built(lines, LADDER, placed([
        fix("line_interlude", BETWEEN[5].text, "art. 1 ust. 2")], BETWEEN))
    with Database(tmp_path / "acts.sqlite3") as db:
        act_id = db.upsert_act(META)
        text_id = db.replace_text(
            act_id, text_type="U", text_type_label="tekst ujednolicony",
            file_name="x.pdf", source_url="https://example/x.pdf", source_format="pdf",
            sha256="abc", byte_size=1, page_count=1, basis_note="", stats={}, warnings=[])
        ids = db.insert_units(act_id, text_id, root)
        source = assignments_to_lines(lines, builder.assignments, ids)
        rows = db.get_units(text_id)
    ust = next(r for r in rows if r["citation"] == "art. 1 ust. 2")
    kids = [r for r in rows if r["parent_id"] == ust["id"]]
    assert [r["unit_type"] for r in kids] == ["point"] * 3 + ["interlude", "point"]
    assert kids[3]["text"] == "– zwane także środkami trwałymi;"
    assert reading_order_problems(rows, source) == []


def test_the_editor_takes_an_interlude_only_for_a_provision_that_has_items(tmp_path):
    from helpers.acts import store
    from polish_law_toolkit.web.routes.corrections import BUTTONS, _checked

    assert BUTTONS["wrzutka"] == "line_interlude"
    with Database(tmp_path / "acts.sqlite3") as db:
        act_id, text_id, _ = store(db, lines=[line(x.x0, x.text) for x in BETWEEN],
                                   source_lines=True)
        text = db.get_text(text_id)
        refusal, payload = _checked(db, text, "line_interlude", "art. 1 ust. 2", "", 5, "")
        assert refusal is None
        assert payload["value"] == "art. 1 ust. 2"
        assert payload["parser_read"]["role"] == "reattached"
        refusal, _ = _checked(db, text, "line_interlude", "art. 1 ust. 1", "", 5, "")
        assert refusal == C.NO_ENUMERATION.format(value="art. 1 ust. 1")


def test_an_import_that_raises_leaves_its_run_closed_as_an_error(tmp_path, monkeypatch):
    from polish_law_toolkit import graph

    settings = Settings(root=tmp_path)
    settings.ensure_dirs()

    class Exploding:
        def stream(self, *args, **kwargs):
            raise RuntimeError("boom")
            yield                                      # pragma: no cover

    monkeypatch.setattr(graph, "build_import_graph", lambda client, db: Exploding())
    with Database(settings.database_url) as db:
        with pytest.raises(RuntimeError):
            import_act("DU/1992/86", StubClient(settings), db)
        assert db.running_runs() == []
        run = db.conn.execute("SELECT * FROM import_runs").fetchone()
    assert run["status"] == "error" and "boom" in run["error"]
