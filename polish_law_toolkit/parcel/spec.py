"""What a module tells the package about its tables.

A package of processed acts moves rows between two databases, so every id in
them is renumbered on the way in: the receiving database has acts of its own
and its identity sequences are in another place.  The foreign keys say most
of which column points at which table, and `schema.discover` reads them from
the database itself.  What they cannot say is declared here, by the part that
owns the table:

* a column that holds another row's id without a foreign key
  (`IdColumn`) - an integer, or a JSON list of integers;
* a table that belongs to an act by a rule of its own and not through a key
  (`Scoped`);
* the directory of files a module keeps and the columns that name them.

`tests/test_parcel_schema.py` walks the real schema and fails for a column
that looks like an id and is neither a foreign key nor declared, so a column
added tomorrow cannot be carried to another database pointing at the wrong
rows without somebody noticing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping


@dataclass(frozen=True)
class IdColumn:
    """A column that holds the id of a row of `target` and is not a foreign key."""

    table: str
    column: str
    target: str
    #: The column holds a JSON list of ids (as text) rather than one integer.
    json_list: bool = False
    #: The row means nothing without the row it names, and the column cannot be
    #: empty: a row whose reference is not in the package is left out, rather
    #: than written with an empty column the database refuses (a fingerprint of
    #: a text that was deleted at the sender is such a row).
    required: bool = False


@dataclass(frozen=True)
class Scoped:
    """A table whose rows belong to an act by a rule, not by a key.

    `where` is SQL over the table's own columns with one `%s`, the act's id.
    Such rows may be shared between acts (the lines read from
    a source document may serve several acts; the OCR of a page serves every text with that
    file), so the receiver never deletes them: a row it already has is kept,
    and `key` names the columns that say "this group is already here" - when
    any row with the same values exists, the whole group in the package is
    skipped.  A table with no `id` column is inserted with `ON CONFLICT DO
    NOTHING` instead.
    """

    table: str
    where: str
    key: tuple[str, ...] = ()


@dataclass(frozen=True)
class Document:
    """One document of a `Family`, as the page and the terminal list it for choosing."""

    #: The value of the family's key column (a CELEX number, say); with the family's name it
    #: is the document's address in a package: `<name>:<key>`.
    key: str
    address: str
    title: str = ""


@dataclass(frozen=True)
class Family:
    """A kind of document that is not a Polish act and has tables of its own.

    The package was made for the acts of the `acts` table, which every id of is
    renumbered on the way into another database.  A module that keeps other
    documents (a directive, an agreement) in tables of its own declares them
    here and travels the same way: the rows that hang from the document's row
    by foreign keys are found in the schema, replaced as a whole and renumbered
    like an act's, and the document's own row is told apart from the receiver's
    by `key`, never by its number.

    A family is carried into a package in the same transaction-per-document
    manner as an act, under the address `<name>:<key>`; an older program that
    does not know the family reads such a package as if it carried acts only.
    """

    name: str
    #: What the page calls these documents, in the plural.
    label: str
    #: The table with one row per document, and the column of it that identifies the
    #: document between machines (the same on the sender and on the receiver).
    root: str
    key: str
    #: The column of `root` that the other tables point at.  When it is an identity
    #: column the receiver makes its own number; otherwise (`celex`) it is carried.
    pk: str = "id"
    #: `(db) -> [Document]`: the documents this database holds that are worth carrying
    #: (one with nothing downloaded is a row of a listing, not a document).
    documents: Callable[[Any], list[Document]] | None = None
    #: `(db) -> {key}`: the documents the person marked as favorites, if the module has favorites.
    favorites: Callable[[Any], set[str]] | None = None
    #: Tables that belong to a document by a rule, not by a key (see `Scoped`); `where` has one
    #: `%s`, the value of `pk`.
    scoped: tuple[Scoped, ...] = ()
    #: Tables whose identity numbers are the same on every machine because something outside
    #: the database already spells them (the number of a file is in the address of the act read
    #: from it): they are not renumbered, and a number that the receiver gives to another row
    #: refuses the document.
    keep_ids: frozenset[str] = frozenset()
    #: `(db, settings, root_row) -> paths` under the owning part's `files_root`.
    files: Callable[[Any, Any, Any], Iterable[Path]] | None = None


@dataclass(frozen=True)
class ParcelSpec:
    #: The part's name (`core`, or the module's), which labels its files in the
    #: package.
    name: str
    id_columns: tuple[IdColumn, ...] = ()
    scoped: tuple[Scoped, ...] = ()
    #: `(table, column)` pairs named like an id that hold something else (the
    #: name of a run at an external service, say).  Only the schema test reads
    #: this: it says that somebody looked.
    not_ids: frozenset[tuple[str, str]] = frozenset()
    #: Tables of the part that belong to the machine and not to any act - a
    #: queue, a count of requests - and so are neither carried nor reported as
    #: unowned.
    left_out: frozenset[str] = frozenset()
    #: Where the module's files live, from the settings.
    files_root: Callable[[Any], Path] | None = None
    #: `(db, settings, act) -> paths` of the files of one act, all under
    #: `files_root(settings)`.
    files: Callable[[Any, Any, Any], Iterable[Path]] | None = None
    #: `{table: column}` whose value is a path under `files_root`.  Carried as
    #: a path relative to it, and made absolute again on the receiving machine.
    path_columns: Mapping[str, str] = field(default_factory=dict)
    #: `(db, act_id, eli) -> None`, run after an act's rows were replaced by the
    #: package's.  The place for what the receiver decided about the act and the
    #: package cannot know: the part puts those decisions back, from the log.
    after_act: Callable[[Any, int, str], None] | None = None
    #: Kinds of document the part keeps in tables of its own (`Family`).
    families: tuple[Family, ...] = ()
