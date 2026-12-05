"""A result row that behaves like `sqlite3.Row`.

The whole package was written against `sqlite3.Row`, and it leans on its
particulars: a row is read by position (`row[0]`) and by name (`row["id"]`),
`dict(row)` and `{**row}` make a plain dict of it, iterating it gives the
*values*, and a name it does not carry is an `IndexError` - which is what
`rows.get`, `course.py` and `diffing/model.py` catch to mean "this row predates
that column".  psycopg's own row types each drop one of those: a `dict_row`
cannot be indexed and iterates its keys, a tuple row has no names.

Deliberately has no `get`, `items` or `values`.  `sqlite3.Row` has none, and a
template that writes `row.items` means the *column* `items` of `import_checks`;
a method of that name would be returned instead, silently.
"""

from __future__ import annotations

from typing import Any, Iterator


class Row:
    __slots__ = ("_index", "_values")

    def __init__(self, index: dict[str, int], values: tuple[Any, ...]):
        self._index = index
        self._values = values

    def __getitem__(self, key: int | slice | str) -> Any:
        if isinstance(key, str):
            try:
                return self._values[self._index[key]]
            except KeyError:
                raise IndexError("No item with that key") from None
        return self._values[key]

    def __iter__(self) -> Iterator[Any]:
        return iter(self._values)

    def __len__(self) -> int:
        return len(self._values)

    def keys(self) -> list[str]:
        return list(self._index)

    def __eq__(self, other: object) -> bool:
        return (isinstance(other, Row) and self._values == other._values
                and self._index == other._index)

    def __hash__(self) -> int:
        return hash(self._values)

    def __repr__(self) -> str:
        return "<Row " + ", ".join(
            f"{name}={self._values[i]!r}" for name, i in self._index.items()) + ">"


def row_factory(cursor: Any):
    """psycopg `row_factory`: one `Row` per result row, the names shared."""
    description = cursor.description
    if description is None:
        return None
    index: dict[str, int] = {}
    for position, column in enumerate(description):
        index.setdefault(column.name, position)

    def make(values: Any) -> Row:
        return Row(index, tuple(values))

    return make
