"""The regression-detection mechanism itself, independent of what happens to
be in `data/cache` on this machine.

Everything here runs from `tests/fixtures/*.pdf`, which are always present,
so this file stays green regardless of the local disk cache - see
`test_regression_corpus.py` for the facts that depend on it.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from polish_law_toolkit.cli.commands import regression as cli_regression
from polish_law_toolkit.parsing import build_tree
from polish_law_toolkit.pdf import extract_document
from polish_law_toolkit.regression import compare as compare_module
from polish_law_toolkit.regression.compare import RegressionReport, UnitChange, compare_snapshots, judge_changed_units
from polish_law_toolkit.regression.facts import KnownFact, check_fact, matches_disk, resolve_file
from polish_law_toolkit.regression.snapshot import (SnapshotFormatError, discover_texts, key_for,
                                          load_snapshot, save_snapshot, take_snapshot)
from polish_law_toolkit.verify.independent import AlignmentScore


def test_a_fact_whose_act_directory_does_not_exist_resolves_to_no_file(tmp_path):
    fact = KnownFact(eli="DU/1900/1", text_type="O", sha256="0" * 64, note="brak katalogu")
    assert resolve_file(fact, cache_root=tmp_path) is None


def test_a_fact_whose_file_no_longer_matches_its_sha256_is_told_apart_from_a_missing_one(tmp_path):
    act_dir = tmp_path / "DU" / "1900" / "1"
    act_dir.mkdir(parents=True)
    pdf_path = act_dir / "O_x.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 not the file the fact was checked against")
    fact = KnownFact(eli="DU/1900/1", text_type="O", sha256="0" * 64, note="plik podmieniony")
    found = resolve_file(fact, cache_root=tmp_path)
    assert found == pdf_path
    assert not matches_disk(fact, found)


def test_the_first_article_of_kpc_matches_what_was_checked(kpc):
    _, result = kpc
    fact = KnownFact(eli="_", text_type="_", sha256="", note="kpc_excerpt: pierwszy artykuł",
                     first_article="1")
    check_fact(fact, result.root)


def test_a_wrong_first_article_is_reported_with_the_facts_note(kpc):
    _, result = kpc
    fact = KnownFact(eli="_", text_type="_", sha256="", note="celowo błędny fakt",
                     first_article="99")
    try:
        check_fact(fact, result.root)
    except AssertionError as exc:
        assert "celowo błędny fakt" in str(exc)
    else:
        raise AssertionError("check_fact powinien zgłosić błąd")


def test_articles_that_must_exist_are_looked_up_by_number_and_the_missing_are_named(kpc):
    _, result = kpc
    present = KnownFact(eli="_", text_type="_", sha256="", note="kpc_excerpt: art. 1",
                        articles_present=("1",))
    check_fact(present, result.root)
    missing = KnownFact(eli="_", text_type="_", sha256="", note="brakujący artykuł",
                        articles_present=("1", "86a"))
    with pytest.raises(AssertionError, match="brak artykułów 86a"):
        check_fact(missing, result.root)


def test_a_citation_that_must_occur_a_given_number_of_times_is_counted(kpc):
    _, result = kpc
    once = KnownFact(eli="_", text_type="_", sha256="", note="kpc_excerpt: art. 1 raz",
                     copies=("art. 1", 1))
    check_fact(once, result.root)
    twice = KnownFact(eli="_", text_type="_", sha256="", note="dwa brzmienia",
                      copies=("art. 1", 2))
    with pytest.raises(AssertionError, match="występuje 1×, oczekiwano 2×"):
        check_fact(twice, result.root)


def test_the_wording_of_kpc_art_1_matches_what_was_checked(kpc):
    _, result = kpc
    fact = KnownFact(eli="_", text_type="_", sha256="", note="kpc_excerpt art. 1",
                     unit_text_contains=("art. 1", "w sprawach ze stosunków z zakresu prawa cywilnego"))
    check_fact(fact, result.root)


def test_the_journal_masthead_never_ends_up_inside_a_provision_of_kpc(kpc):
    _, result = kpc
    fact = KnownFact(eli="_", text_type="_", sha256="", note="kpc_excerpt: bez winiety w treści",
                     nowhere_matches=r"Dziennik Ustaw Nr")
    check_fact(fact, result.root)


def test_taking_and_reloading_a_snapshot_round_trips_every_field(tmp_path):
    path = Path("tests/fixtures/kpc_excerpt.pdf")
    snapshot = take_snapshot("test", [("_fixture_", "X", path)])
    save_snapshot(snapshot, directory=tmp_path)
    reloaded = load_snapshot("test", directory=tmp_path)
    key = key_for("_fixture_", "X")
    assert reloaded.texts[key].sha256 == snapshot.texts[key].sha256
    assert len(reloaded.texts[key].units) == len(snapshot.texts[key].units)
    assert reloaded.texts[key].units[0] == snapshot.texts[key].units[0]
    assert len(reloaded.texts[key].lines) == len(snapshot.texts[key].lines)


def test_comparing_a_snapshot_with_itself_finds_nothing_changed():
    path = Path("tests/fixtures/kpc_excerpt.pdf")
    snapshot = take_snapshot("stara", [("_fixture_", "X", path)])
    same = take_snapshot("nowa", [("_fixture_", "X", path)])
    report = compare_snapshots(snapshot, same, judge=False)
    assert not report.only_in_old
    assert not report.only_in_new
    assert not report.republished
    assert not report.unit_changes
    assert not report.line_changes


def test_a_unit_the_new_reading_lost_is_reported_as_removed():
    path = Path("tests/fixtures/kpc_excerpt.pdf")
    old = take_snapshot("stara", [("_fixture_", "X", path)])
    new = take_snapshot("nowa", [("_fixture_", "X", path)])
    key = key_for("_fixture_", "X")
    dropped = new.texts[key].units.pop(0)
    report = compare_snapshots(old, new, judge=False)
    assert any(c.kind == "removed" and c.citation == dropped.citation
              for c in report.unit_changes)


def test_a_text_present_only_in_one_snapshot_is_not_diffed_as_a_unit_change():
    path = Path("tests/fixtures/kpc_excerpt.pdf")
    old = take_snapshot("stara", [("_fixture_", "X", path), ("_other_", "Y", path)])
    new = take_snapshot("nowa", [("_fixture_", "X", path)])
    report = compare_snapshots(old, new, judge=False)
    assert report.only_in_old == [key_for("_other_", "Y")]
    assert not any(c.key == key_for("_other_", "Y") for c in report.unit_changes)


def test_discover_texts_picks_one_u_and_one_o_per_act_by_default(tmp_path):
    act_dir = tmp_path / "DU" / "2000" / "1"
    act_dir.mkdir(parents=True)
    for name in ("U_a.pdf", "O_a.pdf", "I_a.pdf"):
        (act_dir / name).write_bytes(b"%PDF-1.4")
    smoke = discover_texts(tmp_path)
    assert {(eli, tt) for eli, tt, _ in smoke} == {("DU/2000/1", "U"), ("DU/2000/1", "O")}
    full = discover_texts(tmp_path, full=True)
    assert {(eli, tt) for eli, tt, _ in full} == {
        ("DU/2000/1", "U"), ("DU/2000/1", "O"), ("DU/2000/1", "I")}


def test_discover_texts_on_a_missing_cache_directory_finds_nothing(tmp_path):
    assert discover_texts(tmp_path / "does-not-exist") == []


def test_take_snapshot_records_an_unreadable_pdf_instead_of_raising(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf at all")
    snapshot = take_snapshot("x", [("_bad_", "X", bad)])
    key = key_for("_bad_", "X")
    assert key in snapshot.errors
    assert key not in snapshot.texts


def test_load_snapshot_refuses_a_mismatched_format(tmp_path):
    path = Path("tests/fixtures/kpc_excerpt.pdf")
    snapshot = take_snapshot("x", [("_fixture_", "X", path)])
    saved_path = save_snapshot(snapshot, directory=tmp_path)
    data = json.loads(saved_path.read_text(encoding="utf-8"))
    data["format"] = "stary-format-sprzed-zmiany"
    saved_path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SnapshotFormatError):
        load_snapshot("x", directory=tmp_path)


def test_anywhere_contains_finds_a_fragment_in_any_unit(kpc):
    _, result = kpc
    fact = KnownFact(eli="_", text_type="_", sha256="", note="fragment gdziekolwiek",
                     anywhere_contains="stosunków z zakresu prawa cywilnego")
    check_fact(fact, result.root)


def test_anywhere_contains_reports_when_the_fragment_is_nowhere(kpc):
    _, result = kpc
    fact = KnownFact(eli="_", text_type="_", sha256="", note="fragment którego nie ma",
                     anywhere_contains="całkowicie zmyślony fragment XYZ123")
    try:
        check_fact(fact, result.root)
    except AssertionError as exc:
        assert "fragment którego nie ma" in str(exc)
    else:
        raise AssertionError("check_fact powinien zgłosić błąd")


def test_republished_texts_are_left_unjudged(tmp_path, monkeypatch):
    def refuse(*_a, **_k):
        raise AssertionError("word_alignment_score nie powinien być wołany dla pliku opublikowanego ponownie")
    monkeypatch.setattr(compare_module, "word_alignment_score", refuse)

    key = key_for("DU/2000/1", "O")
    report = RegressionReport(old_label="stara", new_label="nowa", republished=[key])
    report.unit_changes = [UnitChange(key=key, citation="art. 1", kind="changed",
                                      unit_type="article", page=1,
                                      old_excerpt="stare", new_excerpt="nowe")]
    judge_changed_units(report, cache_root=tmp_path)
    assert report.unit_changes[0].verdict == ""


def test_a_change_past_the_excerpt_window_is_reported_as_outside_it(tmp_path, monkeypatch):
    def refuse(*_a, **_k):
        raise AssertionError("word_alignment_score nie powinien być wołany, gdy fragmenty są identyczne")
    monkeypatch.setattr(compare_module, "word_alignment_score", refuse)

    act_dir = tmp_path / "DU" / "2000" / "1"
    act_dir.mkdir(parents=True)
    (act_dir / "O_x.pdf").write_bytes(b"%PDF-1.4")

    key = key_for("DU/2000/1", "O")
    report = RegressionReport(old_label="stara", new_label="nowa")
    report.unit_changes = [UnitChange(key=key, citation="art. 1", kind="changed",
                                      unit_type="article", page=1,
                                      old_excerpt="identyczny początek",
                                      new_excerpt="identyczny początek")]
    judge_changed_units(report, cache_root=tmp_path)
    assert report.unit_changes[0].verdict == "poza fragmentem"


def test_judge_changed_units_reads_each_texts_pdf_only_once_and_asks_about_both_pages(
        tmp_path, monkeypatch):
    act_dir = tmp_path / "DU" / "2000" / "1"
    act_dir.mkdir(parents=True)
    pdf_path = act_dir / "O_x.pdf"
    pdf_path.write_bytes(b"%PDF-1.4")

    real_read_bytes = Path.read_bytes
    read_calls: list[Path] = []

    def counting_read_bytes(self):
        if self == pdf_path:
            read_calls.append(self)
        return real_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", counting_read_bytes)

    score_calls: list[set[int] | None] = []

    def fake_score(_pdf_bytes, _rows, *, pages=None):
        score_calls.append(pages)
        return AlignmentScore(pdf_words=10, stored_words=10, matched_words=len(score_calls))

    monkeypatch.setattr(compare_module, "word_alignment_score", fake_score)

    key = key_for("DU/2000/1", "O")
    report = RegressionReport(old_label="stara", new_label="nowa")
    report.unit_changes = [
        UnitChange(key=key, citation="art. 1", kind="changed", unit_type="article", page=3,
                  old_excerpt="stare brzmienie 1", new_excerpt="nowe brzmienie 1"),
        UnitChange(key=key, citation="art. 2", kind="changed", unit_type="article", page=5,
                  old_excerpt="stare brzmienie 2", new_excerpt="nowe brzmienie 2"),
    ]
    judge_changed_units(report, cache_root=tmp_path)

    assert len(read_calls) == 1, "PDF powinien być odczytany raz na tekst, nie raz na jednostkę"
    assert score_calls == [{3, 4}, {3, 4}, {5, 6}, {5, 6}]
    assert all(c.verdict for c in report.unit_changes)


def test_cmd_regresja_accepts_a_full_act_citation(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli_regression, "CACHE_ROOT", tmp_path)
    act_dir = tmp_path / "DU" / "1992" / "86"
    act_dir.mkdir(parents=True)
    (act_dir / "O_x.pdf").write_bytes(Path("tests/fixtures/kpc_excerpt.pdf").read_bytes())
    saved: list = []
    monkeypatch.setattr(cli_regression, "save_snapshot",
                        lambda snap: saved.append(snap) or tmp_path / "t.json")

    args = argparse.Namespace(zapisz="t", porownaj=None, pelny=False,
                              act=["Dz.U. 1992 nr 21 poz. 86"])
    code = cli_regression.cmd_regresja(args)

    assert code == 0
    assert len(saved) == 1
    assert key_for("DU/1992/86", "O") in saved[0].texts


def test_cmd_regresja_reports_an_unparseable_act_reference(capsys):
    args = argparse.Namespace(zapisz="t", porownaj=None, pelny=False, act=["nie ustawa"])
    code = cli_regression.cmd_regresja(args)
    assert code == 1
    assert "Nic do odczytania" in capsys.readouterr().out


def _text(units=(), lines=()):
    from polish_law_toolkit.regression.snapshot import LineFingerprint, TextSnapshot, UnitFingerprint
    return TextSnapshot(
        eli="x", text_type="U", sha256="s",
        units=[UnitFingerprint(citation=c, unit_type="article", page_from=1,
                               text_hash=h, excerpt=h, child_count=0) for c, h in units],
        lines=[LineFingerprint(page=p, kind="body", centered=False, text_hash=h, excerpt=h)
               for p, h in lines])


def test_a_change_to_one_of_several_units_sharing_a_citation_is_not_lost():
    old = _text(units=[("art. 299c", "a"), ("art. 299c", "b"), ("art. 299c", "c")])
    new = _text(units=[("art. 299c", "a"), ("art. 299c", "B"), ("art. 299c", "c")])
    changes = compare_module._unit_diff("k", old, new)
    assert [(c.kind, c.old_excerpt, c.new_excerpt) for c in changes] == [("changed", "b", "B")]


def test_a_repeated_citation_that_gained_a_copy_is_reported_as_added():
    old = _text(units=[("art. 1", "a")])
    new = _text(units=[("art. 1", "a"), ("art. 1", "a")])
    assert [c.kind for c in compare_module._unit_diff("k", old, new)] == ["added"]


def test_a_duplicate_identical_line_on_one_page_that_vanished_is_reported():
    old = _text(lines=[(1, "x"), (1, "x")])
    new = _text(lines=[(1, "x")])
    changes = compare_module._line_diff("k", old, new)
    assert [c.kind for c in changes] == ["removed"]
