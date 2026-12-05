"""A broken citation is told from its first line to its last (K10.1, K10.2)."""

from __future__ import annotations

from polish_law_toolkit.text import QuoteSpan


class BreakOnArt:
    """Breaks a citation on an article header, as `OwnArticleColumn` does."""

    def __call__(self, text, *, x0=None, centered=False):
        return text.startswith("Art. 9.")

    def observe(self, *args, **kwargs):
        pass


def run(lines):
    span = QuoteSpan(BreakOnArt())
    for text in lines:
        span.step(text, page=4)
    return span


def test_a_broken_citation_remembers_where_it_opened_how_long_it_was_and_what_it_held_back():
    span = run(["Art. 8. Wstawia się „", "Rozdział 6", "Art. 8a. Cudzy przepis.", "Art. 9. Własny."])
    (record,) = span.healed_runs
    assert record["opened"] == (4, "Art. 8. Wstawia się „")
    assert record["broken"] == (4, "Art. 9. Własny.")
    assert record["lines"] == 2
    assert [t for _, t in record["held_back"]] == ["Rozdział 6", "Art. 8a. Cudzy przepis."]


def test_a_broken_citation_that_hid_no_header_has_an_empty_list_of_held_back_lines():
    span = run(["Art. 8. Wstawia się „", "zwykły tekst bez nagłówka", "Art. 9. Własny."])
    assert span.healed_runs[0]["held_back"] == [] and span.healed_runs[0]["lines"] == 1


def test_a_citation_that_closes_by_itself_leaves_no_record():
    assert run(["Wstawia się „słowo”.", "Art. 9. Własny."]).healed_runs == []


def test_a_broken_citation_hiding_nothing_is_explained_and_one_hiding_a_header_is_a_finding(monkeypatch):
    from types import SimpleNamespace
    from polish_law_toolkit.verify import content
    from polish_law_toolkit.verify.content import _check_unclosed_citation
    monkeypatch.setattr(content, "OwnArticleColumn", BreakOnArt)

    def doc(*texts):
        return SimpleNamespace(lines=[SimpleNamespace(kind="body", text=t, page=4, x0=72.0, centered=False) for t in texts])

    harmless = _check_unclosed_citation(doc("Art. 8. Wstawia się „", "zwykły tekst", "Art. 9. Własny."))
    hiding = _check_unclosed_citation(doc("Art. 8. Wstawia się „", "Rozdział 6", "Art. 9. Własny."))
    assert harmless.passed and "bez stłumionych nagłówków" in harmless.detail
    assert not hiding.passed and any("stłumiono" in i for i in hiding.items)
