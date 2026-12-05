"""PostgreSQL storage for imported acts and their editorial units.

`Database` is one class assembled from ten, one per area of the schema.  It
was one file of three thousand lines and a hundred and forty-five methods,
which is a long way past the point where a reader can find anything in it.

**Why mixins and not eight objects.**  `db.corrections.approve(...)` reads
better than `db.approve_correction(...)`, and it would have meant touching
every one of some seven hundred call sites across twenty modules and
thirty-eight test files - to change nothing but a spelling.  The problem here
is the size of the file, not the shape of the interface.  So the file is split
and the interface is not: every method keeps its name, its signature and its
place in the call.

The honest cost of that choice, stated rather than discovered later:

* a mixin is not usable on its own, and its `conn` comes from whoever it is
  mixed into.  Each declares `conn: Conn` so that is at least
  written down;
* nothing stops one mixin calling a method defined in another, and several
  already do.  That is allowed - they are one class at runtime - but it means
  the modules are a way of reading the class, not a boundary that holds;
* an editor following `db.get_units` has one more hop to make.

`_shared` holds what several of them need: where the queries live and a
few small readers.  The schema is not here: it is `migrations/`, applied by
`python -m polish_law_toolkit migrate`.
"""

from __future__ import annotations

from polish_law_toolkit.db.conn import Conn

from .. import modules as _modules
from ._shared import RunClaim
from .acts import ActQueries
from .connection import Connection
from .corrections import CorrectionQueries
from .events import EventQueries
from .journal import JournalQueries
from .stability import StabilityQueries
from .provenance import ProvenanceQueries, StageState
from .read import ReadQueries
from .review import ReviewQueries
from .runs import RunQueries
from .versions import VersionQueries
from .visual import VisualQueries
from ..plans.store import PlanQueries

#: The mixins the modules found in `polish_law_toolkit/modules/` add - each module's own
#: queries, over the tables its own migrations made.  Composed here, at import, so a
#: module whose directory is absent simply contributes no methods: nothing in
#: the core calls them, and `tests/test_module_boundaries.py` checks that.
#: No two mixins define the same name, so their order decides nothing.
_MODULE_MIXINS = tuple(_modules.loaded("db_mixins"))


class Database(Connection, ActQueries, VersionQueries, ReviewQueries, CorrectionQueries, EventQueries, JournalQueries, StabilityQueries,
               RunQueries, ProvenanceQueries, ReadQueries, VisualQueries, PlanQueries,
               *_MODULE_MIXINS):
    """A pooled PostgreSQL connection with the act-specific queries."""


__all__ = ["Database", "RunClaim", "StageState"]
