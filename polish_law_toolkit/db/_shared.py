"""What every part of the storage layer needs, and nowhere else does.

Where the schema lives, which version of it this build expects, two small
readers - one that keeps a person's settled fields across a re-parse, one
that turns a typed phrase into something FTS5 will accept - and the claim a
caller gets back when it asks to start a run.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: Statements too long to read inside a Python string live beside the
#: schema, in `queries/`, where an editor will highlight them.
QUERIES = Path(__file__).with_name("queries")


def _query(name: str) -> str:
    """One statement from `queries/`, comments and all."""
    return (QUERIES / f"{name}.sql").read_text(encoding="utf-8")



#: What a person settled, in the order a module's re-read inserts it.  Kept
#: as one tuple because these six fields are one decision: a re-parse that
#: carried the wording but dropped the target it was typed against would leave
#: a verdict that no longer says what it decided.
_KEPT_FIELDS = ("effective_set", "resolution", "resolved_text",
                "resolved_target_path", "resolved_operation", "resolution_source",
                "resolved_at", "note")


def _kept(row: Any) -> tuple[Any, ...]:
    """Those fields from a held row, or nothing where the sentence is new."""
    if row is None:
        return (None,) * len(_KEPT_FIELDS)
    return tuple(row[name] for name in _KEPT_FIELDS)


_QUERY_TOKEN = re.compile(r'"[^"]*"?|[()]|[^\s()"]+')


def _tsquery_word(word: str) -> str:
    """One typed word as a quoted lexeme, or nothing if it has no letters.

    Quoted, so that whatever punctuation it carries ("Art.", "7)", "a:b") is
    the parser's to reduce to words and never part of the query's own syntax.
    A trailing `*` asks for a prefix.
    """
    prefix = len(word) > 1 and word.endswith("*")
    if prefix:
        word = word[:-1]
    if not re.search(r"\w", word):
        return ""
    quoted = "'" + word.replace("\\", "\\\\").replace("'", "''") + "'"
    return quoted + ":*" if prefix else quoted


def _prepare_fts_query(query: str) -> str:
    """Turn what was typed in the search box into a `to_tsquery` expression.

    The box has always taken plain words ("Art. 7") and, for those who read
    the hint above it, a little syntax: "quoted phrases", `AND`, `OR`, `NOT`,
    `NEAR`, parentheses, and `word*` for a prefix.  This reads the same, and
    always produces a query that parses - a stray quote, an unbalanced
    parenthesis or a lone operator is dropped, not an error - which matters
    more here than it did under SQLite: after a statement fails, PostgreSQL
    refuses everything else on that connection until it is rolled back, and
    the page still has to list the acts after a bad search.

    Words are joined by `&` (two words are both required, as before), a phrase
    by `<->`, `NOT x` is `!x`, and `NEAR`, which has no counterpart, is `&`.
    Returns "" when nothing searchable is left.
    """
    tokens = _QUERY_TOKEN.findall(query)
    at = 0

    def peek() -> str | None:
        return tokens[at] if at < len(tokens) else None

    def advance() -> str | None:
        nonlocal at
        token = peek()
        at += 1
        return token

    def atom() -> str:
        token = advance()
        if token is None or token == ")":
            return ""
        if token == "(":
            inner = either()
            if peek() == ")":
                advance()
            return f"({inner})" if inner else ""
        if token.startswith('"'):
            words = [w for w in map(_tsquery_word, token.strip('"').split()) if w]
            return "(" + " <-> ".join(words) + ")" if words else ""
        return _tsquery_word(token)

    def factor() -> str:
        if peek() == "NOT":
            advance()
            inner = atom()
            return f"!{inner}" if inner else ""
        return atom()

    def both() -> str:
        parts: list[str] = []
        while peek() not in (None, ")", "OR"):
            if peek() in ("AND", "NEAR"):
                advance()
                continue
            part = factor()
            if part:
                parts.append(part)
        return " & ".join(parts)

    def either() -> str:
        parts = [both()]
        while peek() == "OR":
            advance()
            parts.append(both())
        return " | ".join(p for p in parts if p)

    out: list[str] = []
    while at < len(tokens):
        piece = either()
        if piece:
            out.append(piece)
        if peek() == ")":      # a closing parenthesis nobody opened
            advance()
    return " & ".join(out)


@dataclass(frozen=True, slots=True)
class RunClaim:
    """Which run is fetching an act, and whether this caller is the one doing it.

    `started` is false when the claim was refused because a run for the same
    act was already under way; `run_id` is then that run's, so the caller can
    send the person to watch it instead of starting a second download.
    """

    run_id: int
    started: bool
