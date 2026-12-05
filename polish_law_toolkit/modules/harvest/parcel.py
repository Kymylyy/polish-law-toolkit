"""What a package of processed acts needs to know about the bulk fetching's tables: nothing is carried.

The catalog, the queue and the count of requests describe one machine's work
with the source, not any act's text.  Favorites, which are what the receiver
should keep current, travel with the module that owns them.
"""

from __future__ import annotations

from polish_law_toolkit.parcel.spec import ParcelSpec

SPEC = ParcelSpec(
    name="harvest",
    left_out=frozenset({"harvest_catalog", "harvest_queue", "harvest_usage", "harvest_state"}),
)
