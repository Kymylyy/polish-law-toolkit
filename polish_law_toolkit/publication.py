"""A copy of the source tree without some of its modules - what gets published.

The point of the split into a core and modules (docs/plan-modularyzacji.md,
§0) is a public repository that carries the core and the modules of the
general installation and not the rest.  That repository is made from a tree,
never from this one's history: the history holds every line of every module
ever committed, and a branch with a directory deleted would still hand them
out.  So a publication is a tree - the files of one commit, or of the working
tree, with the chosen module directories and the private material
(`NEVER_PUBLISHED`) left out - committed as one new
commit in the public repository (docs/publikacja.md).

The same function builds the tree for the test that proves such a copy works
(`tests/test_publication.py`), so what is tested is what is published.
"""

from __future__ import annotations

import fnmatch
import importlib
import io
import os
import re
import shutil
import subprocess
import tarfile
from pathlib import Path, PurePosixPath
from typing import Iterable

ROOT = Path(__file__).resolve().parent.parent
MODULES = "polish_law_toolkit/modules"

#: What no publication carries, whichever modules it leaves out: paths from the
#: root of the tree, a trailing `/` meaning a directory and `*` any run of
#: characters.  (The names of the tests of an installation without a module are
#: a pattern for a reason: this file is published, and must not name them.)  Two kinds of thing.
#: What is the private repository's own working material - `docs/` (plans,
#: measurements, how this machine is run), `CLAUDE.md`, `.claude/` (a launch
#: file that names worktrees) and the README written for it, which tells the
#: whole story, modules included.  And what exists only to police the split
#: and so names the modules that are left out by design: the table that says
#: which file belongs to which part and the marker that is derived from it,
#: the tests of the boundaries, of the publication and of an installation
#: without a module, and the history of a database made before the schema was
#: cut into parts (`schema.legacy_history_present` - a fresh installation has
#: no such database and does not read the directory).
#: `tests/test_module_boundaries.py` holds every file outside the private
#: modules to this list: one that names them is on it, or it fails.
NEVER_PUBLISHED = (
    "docs/",
    "plany/",
    "CLAUDE.md",
    ".claude/",
    "README.md",
    "polish_law_toolkit/db/migrations/legacy/",
    "scripts/",
    "tests/helpers/parts.py",
    "tests/helpers/marking.py",
    "tests/helpers/slots.py",
    "tests/test_module_boundaries.py",
    "tests/test_publication.py",
    "tests/test_schema_old_arrangement.py",
    "tests/test_without_the_*.py",
    "tests/test_module_decisions_in_change_sets.py",
)

#: The README of the published tree: the repository's own `README.md` is
#: private, and this file stands in its place under that name.  It is written
#: for a reader who has the core and `unified` and nothing else, and is held
#: to the same rule as the rest of what is published.
PUBLIC_README = "README.public.md"

#: The licence of the core (Apache 2.0), kept in the package so the private
#: repository carries no `LICENSE` of its own at the root - its modules are on
#: different licences, which is why the root file was removed there - and
#: also written as `LICENSE` at the root of the copy, where the NOTICE, the package
#: metadata and GitHub look for it.
CORE_LICENSE = "polish_law_toolkit/LICENSE"

#: The public copy greets a newcomer in English: the language the interface is first
#: drawn in is a line of `i18n.py` that this publication rewrites (the source's own
#: language, which is the key of every text, stays Polish).
LANGUAGE_FILE = "polish_law_toolkit/i18n.py"
SOURCE_LANGUAGE_LINE = 'SHIPPED_LANGUAGE = "pl"'
PUBLIC_LANGUAGE_LINE = 'SHIPPED_LANGUAGE = "en"'


def _module_document(name: str) -> bool:
    """A module's own README or `docs/`: documents stay out of the public
    repository (decision of the operator, 2026-10-18), a module's included.
    Not on `NEVER_PUBLISHED`, because that list holds nothing that lives inside
    a module's directory (`test_module_boundaries`)."""
    parts = PurePosixPath(name).parts
    return (len(parts) > 3 and parts[:2] == ("polish_law_toolkit", "modules")
            and (parts[3:] == ("README.md",) or parts[3] == "docs"))


def never_published(name: str) -> bool:
    """Whether a path of the tree is on `NEVER_PUBLISHED`, or is a module's document."""
    return _module_document(name) or any(
        name.startswith(entry) if entry.endswith("/") else fnmatch.fnmatchcase(name, entry)
        for entry in NEVER_PUBLISHED)


class PublicationError(RuntimeError):
    """The tree cannot be built as asked; the message says why, in Polish."""


def module_names(root: Path = ROOT) -> list[str]:
    """The modules whose directories stand in `root`'s source tree."""
    base = root / MODULES
    return sorted(path.name for path in base.iterdir() if (path / "module.py").is_file())


def _descriptor(name: str):
    """A module's descriptor, by the name of its directory - from this
    package, which is the tree a publication is built from."""
    return importlib.import_module(f"polish_law_toolkit.modules.{name}.module").MODULE


def refusal(without: Iterable[str], root: Path = ROOT) -> str | None:
    """Why the tree cannot leave these modules out, or None.

    Unknown names are refused rather than ignored: a typo would publish the
    very module it meant to leave out.  So is leaving out a module that one
    staying in `requires` - the copy would not start (`modules.present`).  A
    module that only `enhances` a removed one is fine; that is what the
    difference between the two is for.
    """
    left_out = set(without)
    here = set(module_names(root))
    unknown = sorted(left_out - here)
    if unknown:
        return (f"Nie ma takiego modułu: {', '.join(unknown)}. "
                f"Moduły w tym drzewie: {', '.join(sorted(here)) or 'żadnych'}.")
    for name in sorted(here - left_out):
        module = _descriptor(name)
        needed = sorted(set(module.requires) & left_out)
        if needed:
            return (f"Moduł {name} wymaga {', '.join(needed)}; nie da się go "
                    "zostawić bez nich.  Pomiń też jego.")
    return None


#: The trailer that every publication commit in the public repository carries,
#: naming the commit of this repository its tree was made from.
TRAILER = "Publikacja-z"


class PublicRepositoryAhead(PublicationError):
    """The public repository holds commits that no publication made."""


def trailer_line(revision: str | None = "HEAD", root: Path = ROOT) -> str:
    """The `Publikacja-z: <sha>` line for the message of a publication commit.
    A working-tree publication is marked by the commit it started from."""
    sha = subprocess.run(["git", "rev-parse", revision or "HEAD"], cwd=root, check=True,
                         capture_output=True, text=True).stdout.strip()
    return f"{TRAILER}: {sha}"


def commits_after_last_publication(public: Path) -> tuple[str | None, list[str]]:
    """The commit a publication last came from, and the subjects of the commits
    in the public checkout newer than the one that recorded it.

    A publication replaces the whole tree, so whatever was committed in the
    public repository after the last one - a contributor's fix merged there -
    would be silently undone by the next one unless it was first carried back
    into this repository.  Those commits are what this returns.  With no
    commit carrying the trailer, every commit counts (None, all of them): a
    repository this tool never published to is not one it may overwrite.
    """
    out = subprocess.run(["git", "log", "--format=%H%x1f%s%x1f%B%x1e"], cwd=public,
                         check=True, capture_output=True, text=True).stdout
    newer: list[str] = []
    for record in filter(None, (r.strip("\n") for r in out.split("\x1e"))):
        _, subject, body = record.split("\x1f", 2)
        found = re.search(rf"^{TRAILER}: ([0-9a-f]{{7,40}})\s*$", body, re.MULTILINE)
        if found:
            return found.group(1), newer
        newer.append(subject)
    return None, newer


def check_public_checkout(public: Path) -> str | None:
    """Raise `PublicRepositoryAhead` if publishing over `public` would undo
    work; otherwise return the commit of the last publication (None for an
    empty repository, the first publication)."""
    public = Path(public)
    try:
        last, newer = commits_after_last_publication(public)
    except subprocess.CalledProcessError:
        # `git log` fails in a repository with no commit at all: nothing to lose.
        empty = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=public,
                               capture_output=True).returncode != 0
        if empty:
            return None
        raise PublicationError(f"{public} nie jest repozytorium git, którego da się odczytać.")
    if newer:
        shown = "; ".join(newer[:5]) + (" …" if len(newer) > 5 else "")
        since = f"po publikacji z {last}" if last else "a żadna nie niesie znacznika " + TRAILER
        raise PublicRepositoryAhead(
            f"Repozytorium publiczne ma {len(newer)} commit(ów) {since}: {shown}. "
            "Następna publikacja zastąpiłaby całe drzewo i po cichu cofnęła te zmiany. "
            "Przenieś je najpierw do tego repozytorium (git format-patch + git am) albo "
            "przejrzyj i pomiń zabezpieczenie flagą --mimo-obcych-zmian.")
    return last


def tree_files(root: Path = ROOT) -> list[str]:
    """The files of the working tree git would commit - tracked and untracked,
    not ignored - relative and in POSIX form, whatever is or is not published."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=root, check=True, capture_output=True).stdout.split(b"\0")
    return sorted(name.decode("utf-8") for name in listed
                  if name and (root / name.decode("utf-8")).is_file())


def _tracked(root: Path, revision: str | None) -> bytes:
    """A tar of the tree: one commit's (`git archive`), or the working tree's
    files that git would commit - tracked and untracked, but not ignored, so
    that `data/`, `.env` and the downloaded PDFs never come along."""
    if revision is not None:
        return subprocess.run(["git", "archive", "--format=tar", revision], cwd=root,
                              check=True, capture_output=True).stdout
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        # `tree_files` leaves out what is listed but deleted in the working tree.
        for name in tree_files(root):
            tar.add(root / name, arcname=name, recursive=False)
    return buffer.getvalue()


def _left_out(name: str, without: set[str]) -> bool:
    parts = PurePosixPath(name).parts
    return len(parts) > 2 and "/".join(parts[:2]) == MODULES and parts[2] in without


def build(dest: Path, without: Iterable[str], *, revision: str | None = "HEAD",
          root: Path = ROOT) -> list[str]:
    """Write the tree without the `without` modules, and without what is on
    `NEVER_PUBLISHED`, into `dest`, which must not exist or be empty.  The
    public README is written as `README.md`.  `revision=None` takes the working tree instead of
    a commit - what the test checks before anything is committed.  Returns
    the paths written, relative and in POSIX form."""
    left_out = set(without)
    reason = refusal(left_out, root)
    if reason:
        raise PublicationError(reason)
    dest = Path(dest)
    if dest.exists() and any(dest.iterdir()):
        raise PublicationError(f"Katalog {dest} nie jest pusty; publikacja zaczyna od pustego.")
    try:
        archive = _tracked(root, revision)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise PublicationError(
            "Nie udało się odczytać drzewa z gita (czy to checkout repozytorium, "
            f"a rewizja istnieje?): {exc}") from exc
    dest.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for member in tar.getmembers():
            if _left_out(member.name, left_out):
                continue
            if not (member.isfile() or member.isdir()):
                continue
            # The README of the copy is the public one, under the private one's
            # name; the private one is on `NEVER_PUBLISHED` and goes nowhere.
            name = "README.md" if member.name == PUBLIC_README else member.name
            # A directory is asked about with its trailing slash, as the list has it:
            # without it an empty `docs/` would be written, and tell what it was.
            if member.name != PUBLIC_README and never_published(
                    name + "/" if member.isdir() else name):
                continue
            target = (dest / name).resolve()
            if dest.resolve() not in target.parents and target != dest.resolve():
                raise PublicationError(f"Ścieżka spoza drzewa w archiwum: {member.name}")
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(member) as source, open(target, "wb") as out:
                if member.name == LANGUAGE_FILE:
                    text = source.read().decode("utf-8")
                    if SOURCE_LANGUAGE_LINE not in text:
                        raise PublicationError(
                            f"{LANGUAGE_FILE} nie ma wiersza {SOURCE_LANGUAGE_LINE}, który publikacja zamienia.")
                    out.write(text.replace(SOURCE_LANGUAGE_LINE, PUBLIC_LANGUAGE_LINE, 1).encode("utf-8"))
                else:
                    shutil.copyfileobj(source, out)
            os.chmod(target, member.mode & 0o777 or 0o644)
            written.append(name)
    # Beside the package's own copy, which the package metadata names.
    if CORE_LICENSE in written:
        shutil.copyfile(dest / CORE_LICENSE, dest / "LICENSE")
        written.append("LICENSE")
    return sorted(written)
