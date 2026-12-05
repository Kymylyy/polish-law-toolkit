"""The AI export: what is written for an act, and how a change of wording is carried."""

from __future__ import annotations

import json

import pytest

from helpers.acts import META, store
from polish_law_toolkit.config import Settings
from polish_law_toolkit.db import Database
from polish_law_toolkit.modules.eksport import cli, markdown, records, writer

NOTE = ("Nowe brzmienie ust. 1 w art. 1 wejdzie w życie z dn. 26.12.2026 r. "
        "(Dz. U. z 2026 r. poz. 846).")


@pytest.fixture
def settings(tmp_path):
    made = Settings(root=tmp_path)
    made.ensure_dirs()
    return made


def _with_pending_wording(db, text_id):
    """Print `art. 1 ust. 1` twice: the wording that stops applying and the one that starts to."""
    old = db.conn.execute("SELECT * FROM units WHERE text_id = %s AND citation = 'art. 1 ust. 1'",
                          (text_id,)).fetchone()
    db.conn.execute("UPDATE units SET bracket = 'traci_moc' WHERE id = %s", (old["id"],))
    db.conn.execute(
        "INSERT INTO units (act_id, text_id, parent_id, unit_type, number, number_raw, sort_key,"
        " ordinal, seq, depth, label, citation, path, text, bracket)"
        " VALUES (%s,%s,%s,'paragraph','1','1',%s,0,99,%s,%s,%s,%s,%s,'wejdzie_w_zycie')",
        (old["act_id"], text_id, old["parent_id"], old["sort_key"], old["depth"],
         old["label"], old["citation"], old["path"], "Nowe brzmienie ustępu."))
    db.insert_margin_notes(old["act_id"], text_id, [NOTE])
    db.conn.commit()


def _act(db):
    act_id, text_id, _ = store(db)
    return db.get_act("DU/1992/86"), db.unified_text(act_id), text_id


def test_every_provision_is_a_record_with_its_own_citation_and_its_parent(settings):
    with Database(settings.database_url) as db:
        act, text, _ = _act(db)
        rows = records.unit_records(act["eli"], db.get_units(text["id"]))
    by_id = {r["id"]: r for r in rows}
    paragraph = next(r for r in rows if r["cytat"] == "art. 1 ust. 2")
    assert by_id[paragraph["rodzic"]]["typ"] == "article"
    assert paragraph["id"].startswith("DU/1992/86#") and paragraph["brzmienie"] == "obowiazujace"
    assert "Zwalnia się od podatku" in paragraph["tekst"]
    assert [r["kolejnosc"] for r in rows] == sorted(r["kolejnosc"] for r in rows)
    assert len({r["id"] for r in rows}) == len(rows)


def test_the_current_and_the_future_wording_are_two_records_the_change_said_once(settings):
    with Database(settings.database_url) as db:
        act, text, text_id = _act(db)
        _with_pending_wording(db, text_id)
        rows = records.unit_records(act["eli"], db.get_units(text_id), db.get_margin_notes(text_id))
    pair = [r for r in rows if r["cytat"] == "art. 1 ust. 1"]
    assert sorted(r["brzmienie"] for r in pair) == ["traci_moc", "wejdzie_w_zycie"]
    assert pair[0]["id"] != pair[1]["id"] and pair[1]["id"].endswith("@wejdzie_w_zycie")
    said = [r["zmiana"] for r in pair if r["zmiana"]]
    assert said == ["Zmiana od 26.12.2026 r. (Dz. U. 2026 poz. 846): nowe brzmienie ust. 1 w art. 1"]


def test_markdown_marks_the_old_wording_struck_through_and_the_new_one_bold(settings):
    with Database(settings.database_url) as db:
        act, text, text_id = _act(db)
        _with_pending_wording(db, text_id)
        rows = records.unit_records(act["eli"], db.get_units(text_id), db.get_margin_notes(text_id))
        document = writer.act_document(db, act, text, len(rows))
    body = markdown.render(document, rows)
    assert body.startswith("---\nid: \"DU/1992/86\"")
    assert "~~" in body and "**Nowe brzmienie ustępu.**" in body
    assert "*Zmiana od 26.12.2026 r." in body
    assert body.count("**Art. 1.**") == 1


def test_every_markdown_act_opens_with_a_notice_naming_the_program_and_not_ai(settings):
    with Database(settings.database_url) as db:
        act, text, text_id = _act(db)
        rows = records.unit_records(act["eli"], db.get_units(text_id), db.get_margin_notes(text_id))
        document = writer.act_document(db, act, text, len(rows))
    body = markdown.render(document, rows)
    notice = body.split("\n# ", 1)[1].split("\n\n", 2)[1]
    assert markdown.REPOSITORY_URL in notice
    assert "przez program" in notice and "OCR" in notice and "błędy" in notice
    assert "sztucznej inteligencji" not in notice
    assert "mocy urzędowej" not in notice
    assert f"({document['tekst']['zrodlo']})" in notice or "api.sejm.gov.pl/eli/acts/" in notice


def test_the_export_writes_a_directory_per_act_and_a_manifest_naming_them(settings, tmp_path):
    out = tmp_path / "wynik"
    with Database(settings.database_url) as db:
        _act(db)
        rows = [r for r in db.list_unified_texts() if r["text_id"]]
        manifest = writer.export_all(db, rows, out)
    assert [a["katalog"] for a in manifest["akty"]] == ["DU-1992-86"]
    assert json.loads((out / "manifest.json").read_text(encoding="utf-8"))["schemat"] == records.SCHEMA_VERSION
    lines = (out / "DU-1992-86" / "jednostki.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == manifest["akty"][0]["jednostek"] and json.loads(lines[0])["typ"] == "article"
    assert (out / "akty.jsonl").read_text(encoding="utf-8").count("\n") == 1
    document = json.loads((out / "DU-1992-86" / "akt.json").read_text(encoding="utf-8"))
    assert "bez mocy urzędowej" in document["uwaga"] and document["tekst"]["rodzaj"] == "ujednolicony"
    assert (out / "DU-1992-86" / "tekst.md").is_file()


def test_the_command_exports_the_acts_named_in_the_formats_asked(settings, tmp_path, monkeypatch):
    with Database(settings.database_url) as db:
        _act(db)
    monkeypatch.setattr(cli, "settings_from_args", lambda _data_dir: settings)
    out = tmp_path / "tylko-json"
    args = cli.argparse.Namespace(data_dir=None, act=["Dz.U. 1992 nr 21 poz. 86"], ulubione=False,
                                  do=str(out), format="jsonl")
    assert cli.cmd_eksport_ai(args) == 0
    assert (out / "DU-1992-86" / "jednostki.jsonl").is_file()
    assert not (out / "DU-1992-86" / "tekst.md").exists()
    args.format = "xml"
    assert cli.cmd_eksport_ai(args) == 1


def test_an_act_with_only_its_original_is_exported_with_that_text(settings, tmp_path):
    """The export used to name only the acts that have a tekst ujednolicony."""
    with Database(settings.database_url) as db:
        _act_row, _text, text_id = _act(db)
        db.conn.execute("UPDATE act_texts SET kind = 'original', valid_from = '1992-01-01' "
                        "WHERE id = %s", (text_id,))
        db.conn.commit()
        rows = writer.exportable_acts(db)
        assert [r["eli"] for r in rows] == ["DU/1992/86"]
        manifest = writer.export_all(db, rows, tmp_path / "out")
    assert [a["id"] for a in manifest["akty"]] == ["DU/1992/86"] and "nieudane" not in manifest
    document = json.loads((tmp_path / "out" / "DU-1992-86" / "akt.json").read_text(encoding="utf-8"))
    assert document["tekst"]["rodzaj"] == "pierwotny"



def test_the_other_texts_of_an_act_are_written_beside_its_tekst_ujednolicony(settings, tmp_path):
    with Database(settings.database_url) as db:
        if not db.conn.execute(
                "SELECT 1 FROM information_schema.columns WHERE table_name = 'act_texts' "
                "AND column_name = 'announcement_eli'").fetchone():
            pytest.skip("no module here places a text on an announcement")
        act, _text, _text_id = _act(db)
        announced = db.replace_text(
            act["id"], text_type="T", text_type_label="tekst jednolity", file_name="t.pdf",
            source_url="", source_format="pdf", sha256="t", byte_size=1, page_count=1,
            basis_note=None, stats={}, warnings=[], make_primary=False)
        db.place_version(announced, kind="official", valid_from="2020-03-01",
                         announcement_eli="DU/2020/10")
        db.conn.commit()
        writer.export_act(db, act, db.unified_text(act["id"]), tmp_path / "out")
    folder = tmp_path / "out" / "DU-1992-86"
    document = json.loads((folder / "akt.json").read_text(encoding="utf-8"))
    assert [t["rodzaj"] for t in document["inne_teksty"]] == ["jednolity"]
    assert document["inne_teksty"][0]["md"] == "tekst-jednolity-2020-03-01.md"
    assert (folder / "tekst-jednolity-2020-03-01.md").exists() and (folder / "tekst.md").exists()


def test_an_act_with_no_text_at_all_is_not_exported(settings):
    with Database(settings.database_url) as db:
        db.upsert_act(META)
        db.conn.commit()
        assert writer.exportable_acts(db) == []
