"""Two jobs downloading the same PDF at once must not trip over each other."""

import threading
from pathlib import Path

import pytest

from polish_law_toolkit.config import Settings
from polish_law_toolkit.eli_client import EliClient, TextRendition
from polish_law_toolkit.ids import parse_act_id

PDF = b"%PDF-1.4 the same bytes for both writers"


class SharedAmendingActClient(EliClient):
    def _request(self, url: str, accept: str) -> bytes:
        return PDF


def test_two_simultaneous_downloads_of_one_rendition_both_succeed(tmp_path, monkeypatch):
    settings = Settings(root=tmp_path)
    settings.ensure_dirs()
    client = SharedAmendingActClient(settings)
    act = parse_act_id("DU/2020/1")
    rendition = TextRendition("O", "D20200001.pdf", "https://example.test/D20200001.pdf")

    # Hold both writers between "temporary file written" and "moved into
    # place", which is where a shared temporary name breaks: the first move
    # takes the file away from under the second.
    both_written = threading.Barrier(2, timeout=10)
    real_write = Path.write_bytes

    waited: set[int] = set()

    def write_then_wait(self, data):
        written = real_write(self, data)
        # Once per writer: on Windows one of the two moves can be refused while
        # the other is in flight, and the writer then writes again (that is
        # what `fileio` is for) - a second wait would be for a partner that has
        # already gone through, and break the barrier instead of the download.
        if self.name.endswith(".part") and threading.get_ident() not in waited:
            waited.add(threading.get_ident())
            both_written.wait()
        return written

    monkeypatch.setattr(Path, "write_bytes", write_then_wait)

    outcomes: list[object] = []

    def download():
        try:
            outcomes.append(client.download(act, rendition, refresh=True)[0])
        except Exception as error:  # noqa: BLE001 - the test reports whichever it was
            outcomes.append(error)

    threads = [threading.Thread(target=download) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)

    assert outcomes == [PDF, PDF]
    folder = settings.cache_dir / "DU" / "2020" / "1"
    assert (folder / "O_D20200001.pdf").read_bytes() == PDF
    assert not list(folder.glob("*.part"))


def test_a_sweep_after_a_kill_leaves_the_temporary_file_of_a_live_writer(tmp_path):
    import os

    from polish_law_toolkit.jobs.aftermath import _writer_is_alive

    assert _writer_is_alive(f"O_D1.pdf.{os.getpid()}-1-abcd1234.part")
    assert not _writer_is_alive("O_D1.pdf.part")
    assert not _writer_is_alive("O_D1.pdf.999999999-1-abcd1234.part")


def test_a_sweep_after_a_kill_reads_the_pid_out_of_the_name_the_writer_really_picks(tmp_path):
    import os

    from polish_law_toolkit.fileio import unique_part
    from polish_law_toolkit.jobs.aftermath import _writer_is_alive

    assert _writer_is_alive(unique_part(tmp_path / "O_D1.pdf").name)
    assert not _writer_is_alive("O_D1.pdf.999999999.abcd1234.part")
