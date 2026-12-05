"""What kind of text a row of `act_texts` is, in the words the whole package shares.

`act_texts.kind` and `text_type` together say what a stored text *is*: the act
as the Kancelaria serves it today, a dated version of the act, a rendition
parked off the dated ones, an archived reading of a text the source has since
replaced.  The core needs the words to keep those apart - which texts a view
of "the act" may read, which the identity chain may reconcile against - and
every module needs them to find its own rows.  They are written here, beside
the core that reads them, rather than in any one module that happened to
write them down first (docs/plan-modularyzacji.md, §2).

Constants only: nothing here reads the database or knows a module exists.
"""

from __future__ import annotations

#: Versions placed in time, in the order they supersede one another.
#: There is no `current` kind: the tekst ujednolicony is the `U` rendition
#: with `kind` unset, and `web.kinds` names it for display only.
DATED_KINDS = ("original", "official", "derived")

#: The rendition that is the act's own current text - the Kancelaria's tekst
#: ujednolicony, fetched from the act's own address.  It is the one text with
#: no date of its own, so it is never placed among the dated versions
#: (`kind IS NULL`) and always stands for the act *now*.  A `T` with `kind`
#: unset is something else: a rendition an import read and parked, which is why
#: the type is checked and not only the placement.
UNIFIED_TEXT_TYPE = "U"

#: What a `U` row becomes when the source publishes a different PDF over it:
#: kept, with its units, checks and differences, but out of every view that
#: asks what the act's text is.  Only the unified-text area reads it.
UNIFIED_ARCHIVE_KIND = "unified_archive"

#: A text some module holds whole, tied to where it came from and reachable,
#: but placed nowhere among the dated versions because the source gives it no
#: date.  Told apart from `kind IS NULL` - the act's own current text, or a
#: rendition parked off the versions - so that nothing has to look at a
#: module's own column to know a `U` is not the act's own.
UNDATED_KIND = "undated"

#: Versions a derived one may be built from: the text that opens the act's
#: dated versions and each published text after it open an interval, and a
#: derived version is built forward from whichever of these its interval
#: starts at.  A derived version is deliberately excluded: it is a base's own
#: output, and building from one would compound whatever it got wrong rather
#: than checking against something independent.
BASE_KINDS = ("original", "official")

#: Which stored texts each module owns, as a condition on `act_texts` with
#: `{t}` for its alias (`Module.owned_texts`).  The tekst ujednolicony's: the
#: `U` read from the act's own address, current or archived.  Written here,
#: beside the words it is made of.
UNIFIED_TEXTS = (f"{{t}}.text_type = '{UNIFIED_TEXT_TYPE}' "
                 f"AND ({{t}}.kind IS NULL OR {{t}}.kind = '{UNIFIED_ARCHIVE_KIND}')")


def has_file(text) -> bool:
    """Whether a stored text was read from a file of its own.

    A text some module built out of others (`source_format == "derived"`) has
    no PDF: there is nothing to compare it with, to download or to read again.
    Everywhere the core says "the file" it asks this first, so that none of
    them has to know what such a text is.
    """
    return text["source_format"] != "derived"
