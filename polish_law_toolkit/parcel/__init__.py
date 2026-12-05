"""What a package of processed acts needs to know about a part's tables.

Only the declaration lives here (`spec`): the core and every module describe
their own tables with it, and the unified texts' module - which is published -
must be able to do so without the module that makes and reads packages being
there.  The engine (writer, reader, jobs, pages) is that module's own.
"""

from __future__ import annotations

from .spec import Document, Family, ParcelSpec, IdColumn, Scoped

__all__ = ["ParcelSpec", "IdColumn", "Scoped", "Family", "Document"]
