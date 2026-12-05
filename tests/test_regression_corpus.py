"""Known facts about real acts, checked against whatever is in `data/cache`
on this machine.

Marked `corpus` (see `pytest.ini`) so the offline suite can be run without
it (`pytest -m "not corpus"`) and this one run on its own
(`pytest -m corpus`) - it is the one file in the suite that reads outside
`tests/fixtures/`, and a fact is skipped, not failed, when its PDF is not on
this machine or has been replaced since the fact was written (see
`polish_law_toolkit.regression.facts`).
"""

from __future__ import annotations

import pytest

from polish_law_toolkit.parsing import build_tree
from polish_law_toolkit.pdf import extract_document
from polish_law_toolkit.regression.facts import FACTS, check_fact, matches_disk, resolve_file

pytestmark = pytest.mark.corpus


@pytest.mark.parametrize("fact", FACTS, ids=[f"{f.eli}:{f.text_type}:{f.note[:40]}" for f in FACTS])
def test_a_known_fact_still_holds(fact):
    path = resolve_file(fact)
    if path is None:
        pytest.skip(f"{fact.eli} ({fact.text_type}) nie ma na tej maszynie")
    if not matches_disk(fact, path):
        pytest.skip(f"{path} zmienił się od czasu, gdy fakt został sprawdzony")
    document = extract_document(path.read_bytes())
    result = build_tree(document)
    check_fact(fact, result.root)
