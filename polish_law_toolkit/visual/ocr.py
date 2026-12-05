"""Layer 2's reader: Tesseract, run as a program, words with their boxes.

A subprocess rather than a binding, so there is nothing to import that may be
missing: `available()` asks the system, and a machine without the binary or
without the Polish model simply has no layer 2.  That is "not checked", which
the page says in those words, and never an error.
"""

from __future__ import annotations

import csv
import io
import os
import shutil
import subprocess
import time
from pathlib import Path
from dataclasses import dataclass

import numpy as np

#: Give up on one page after this long: a page that takes a minute is a page
#: Tesseract is lost on, and the rest of the act should not wait for it.
TIMEOUT_S = 90


@dataclass(frozen=True, slots=True)
class OcrWord:
    """A word Tesseract read; the box is in pixels of the image it was given."""

    text: str
    x0: int
    top: int
    x1: int
    bottom: int
    confidence: float
    #: Tesseract's own `(block, paragraph, line)` for the word: which words it
    #: believes were read off one line, which `align` uses to tell a stray
    #: stamp from a line of text.  Defaulted so a word made by hand is valid.
    line: tuple[int, int, int] = (0, 0, 0)

    def as_list(self) -> list:
        """The compact form the cache keeps."""
        return [self.text, self.x0, self.top, self.x1, self.bottom,
                self.confidence, *self.line]

    @classmethod
    def from_list(cls, raw: list) -> "OcrWord":
        return cls(str(raw[0]), int(raw[1]), int(raw[2]), int(raw[3]),
                   int(raw[4]), float(raw[5]),
                   (int(raw[6]), int(raw[7]), int(raw[8])) if len(raw) >= 9
                   else (0, 0, 0))


def _binary() -> str | None:
    """Where Tesseract is: on `PATH`, or where its Windows installer puts it.

    The installer (UB-Mannheim, `winget install UB-Mannheim.TesseractOCR`) does
    not add itself to `PATH`, and a server started from a launcher that was
    open before the install - or by an app that never reads the user's
    environment - would report "not installed" for a binary sitting in
    `Program Files`.  Asking the one place it goes costs nothing.
    """
    found = shutil.which("tesseract")
    if found:
        return found
    for root in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                 os.environ.get("LOCALAPPDATA")):
        candidate = Path(root or "") / "Tesseract-OCR" / "tesseract.exe"
        if root and candidate.is_file():
            return str(candidate)
    return None


#: Where the Polish model may live, in the order tried.  `data/tessdata` first:
#: it is inside the project, which any process that can run the server can
#: read - `%LOCALAPPDATA%` is not, for a process started from a sandboxed
#: terminal (it listed "(0)" languages from a directory that held three).  And
#: `Program Files` is not writable without elevation, so the installer's own
#: `tessdata` never gets `pol.traineddata`, which it does not ship.
def _model_dirs() -> list[Path]:
    dirs = [Path(__file__).resolve().parents[2] / "data" / "tessdata"]
    if os.environ.get("TESSDATA_PREFIX"):
        dirs.append(Path(os.environ["TESSDATA_PREFIX"]))
    if os.environ.get("LOCALAPPDATA"):
        dirs.append(Path(os.environ["LOCALAPPDATA"]) / "tessdata")
    return dirs


def _readable(model: Path) -> bool:
    try:
        with model.open("rb") as handle:
            handle.read(1)
    except OSError:
        return False
    return True


def _environment() -> dict[str, str]:
    """The process environment, pointed at a model directory this process can read.

    Whatever `TESSDATA_PREFIX` says is used only if it holds a readable
    `pol.traineddata`; a variable pointing at a directory the process cannot
    open is worse than none.
    """
    env = dict(os.environ)
    for directory in _model_dirs():
        if _readable(directory / "pol.traineddata"):
            env["TESSDATA_PREFIX"] = str(directory)
            break
    return env


#: How long "not available" is believed.  A found Tesseract is remembered for
#: the life of the process, but a *negative* answer used to be too (an
#: `lru_cache`): one failure - the first run of a freshly installed binary
#: being scanned by an antivirus past the timeout, a server started a moment
#: before the install finished - and the panel said "brak Tesseracta" until
#: somebody restarted the server, whatever was done to the machine meanwhile.
RECHECK_AFTER_S = 30.0

#: `(answer, when it was asked)`; see `available`.
_checked: tuple[bool, float] | None = None


#: Why the last probe said no, in a sentence - what the panel prints beside
#: "brak Tesseracta", because "not installed" was the only thing it could say
#: and was wrong more than once (installed but not on `PATH`, installed but
#: the probe timed out, the model directory not visible to the process).
why_unavailable: str = ""


def available() -> bool:
    """Whether Tesseract and its Polish model are there to be used."""
    global _checked
    if _checked is not None and (_checked[0] or time.monotonic() - _checked[1] < RECHECK_AFTER_S):
        return _checked[0]
    _checked = (_probe(), time.monotonic())
    return _checked[0]


def _probe() -> bool:
    global why_unavailable
    binary = _binary()
    if not binary:
        # Said for the system the reader is on: the Windows sentence, with its
        # `.exe` and Program Files, used to be printed on Linux as well.
        why_unavailable = (
            "brak programu Tesseract: nie znaleziono tesseract.exe ani na PATH, ani w Program Files "
            "(instalator: github.com/UB-Mannheim/tesseract, z modelem języka polskiego)"
            if os.name == "nt" else
            "brak programu Tesseract na PATH (zainstaluj go z modelem języka polskiego, np. "
            "apt install tesseract-ocr tesseract-ocr-pol albo brew install tesseract tesseract-lang)")
        return False
    try:
        out = subprocess.run([binary, "--list-langs"], capture_output=True,
                             text=True, timeout=60, env=_environment())
    except (OSError, subprocess.SubprocessError) as exc:
        why_unavailable = f"{binary}: {type(exc).__name__}: {exc}"[:300]
        return False
    if "pol" not in out.stdout.split():
        why_unavailable = (f"{binary} nie widzi modelu pol (TESSDATA_PREFIX="
                           f"{_environment().get('TESSDATA_PREFIX') or 'nie ustawione'}; "
                           f"kod {out.returncode}; "
                           f"{(out.stdout + out.stderr).strip()[:160]!r})")
        return False
    why_unavailable = ""
    return True


def read_words(grey: np.ndarray) -> list[OcrWord]:
    """Every word Tesseract finds on one grey page bitmap."""
    from PIL import Image

    buffer = io.BytesIO()
    Image.fromarray(grey).save(buffer, format="PNG")
    done = subprocess.run(
        [_binary() or "tesseract", "stdin", "stdout", "-l", "pol", "--psm", "3", "tsv"],
        input=buffer.getvalue(), capture_output=True, timeout=TIMEOUT_S,
        env=_environment())
    if done.returncode != 0:
        raise RuntimeError(done.stderr.decode("utf-8", "replace").strip()[:200]
                           or "tesseract failed")
    words = []
    reader = csv.DictReader(io.StringIO(done.stdout.decode("utf-8")),
                            delimiter="\t", quoting=csv.QUOTE_NONE)
    for row in reader:
        text = (row.get("text") or "").strip()
        if row.get("level") != "5" or not text:
            continue
        words.append(OcrWord(
            text, int(row["left"]), int(row["top"]),
            int(row["left"]) + int(row["width"]),
            int(row["top"]) + int(row["height"]), float(row["conf"]),
            (int(row.get("block_num") or 0), int(row.get("par_num") or 0),
             int(row.get("line_num") or 0))))
    return words


#: See `engine`.
_engine: str | None = None


def engine() -> str:
    """What read the words, as part of the key their cache is kept under.

    The binary's own version line plus the model and page-segmentation mode
    `read_words` asks for, so a newer Tesseract - or a changed `--psm` - does
    not inherit words it never read.  Asked once per process: it is a
    subprocess and the answer does not change while the server runs.
    """
    global _engine
    if _engine is None:
        try:
            out = subprocess.run([_binary() or "tesseract", "--version"],
                                 capture_output=True, text=True, timeout=30,
                                 env=_environment())
            first = ((out.stdout or out.stderr).strip().splitlines() or ["?"])[0]
        except (OSError, subprocess.SubprocessError):
            first = "?"
        # The model's size tells the "fast" Polish model (a few MB, the one
        # packages ship) from "best" (12 MB), which reads the same scan with a
        # fifth fewer wrong words: a cache kept under one must not be
        # served as the other's.
        model = Path(_environment().get("TESSDATA_PREFIX", "")) / "pol.traineddata"
        try:
            size = model.stat().st_size
        except OSError:
            size = 0
        _engine = f"{first.strip()}/pol{size}/psm3"
    return _engine
