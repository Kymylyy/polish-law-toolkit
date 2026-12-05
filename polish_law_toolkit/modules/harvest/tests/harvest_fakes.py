"""A provider and a client that do no fetching, for the tests of the queue."""

from __future__ import annotations

from polish_law_toolkit.eli_client import RequestRecord
from polish_law_toolkit.fetching import FETCHED, UNCHANGED, FetchResult, Provider
from polish_law_toolkit.modules.harvest import budget


def request(*, throttled=False, retry_after=None):
    """What the client would have told the observers about one request."""
    budget.observe(RequestRecord("https://example/x", 429 if throttled else 200, 10, 0.01,
                                 throttled=throttled, retry_after=retry_after, background=True))


class FakeClient:
    background = False

    def __init__(self, years=None, listings=None, fail_years=()):
        self.years = years or {"DU": [2024, 2025]}
        self.listings = listings or {}
        self.fail_years = set(fail_years)
        self.asked = []

    def publisher_years(self, publisher):
        return list(self.years[publisher])

    def year_listing(self, publisher, year):
        self.asked.append((publisher, year))
        request()
        if year in self.fail_years:
            raise RuntimeError("źródło nie odpowiada")
        return self.listings.get((publisher, year), [])


class NoBrake:
    def checkpoint(self):
        return None


def item(pos, year=2025, status="akt posiada tekst jednolity", kind="Ustawa", publisher="DU"):
    return {"ELI": f"{publisher}/{year}/{pos}", "publisher": publisher, "year": year,
            "pos": pos, "title": f"Ustawa nr {pos}", "type": kind, "status": status,
            "changeDate": "2025-01-01", "announcementDate": "2025-01-01"}


class Shelf:
    """What a fake provider holds, and what it was asked to do."""

    def __init__(self, held=(), favorites=()):
        self.held = set(held)
        self.favorites = set(favorites)
        self.calls = []
        self.outcomes = {}
        self.marked = None


def provider(shelf: Shelf, kind="fake-text") -> Provider:
    def fetch(ctx, eli):
        shelf.calls.append(("pobierz", eli))
        for _ in range(3):
            request()
        result = shelf.outcomes.get(eli, FetchResult(FETCHED))
        if result.ok and result.outcome == FETCHED:
            shelf.held.add(eli)
        return result

    def check(ctx, eli):
        shelf.calls.append(("sprawdz", eli))
        for _ in range(2):
            request()
        return shelf.outcomes.get(eli, FetchResult(UNCHANGED))

    def mark(db, source):
        shelf.marked = source
        shelf.favorites |= shelf.held
        return len(shelf.held)

    return Provider(
        kind=kind, label="Fałszywy",
        wants=lambda entry: 1 if entry.get("status", "").startswith("akt posiada") else None,
        have=lambda db, eli: eli in shelf.held,
        fetch=fetch, check=check,
        favorites=lambda db: set(shelf.favorites),
        held_count=lambda db: len(shelf.held),
        mark_held_as_favorites=mark,
        held=lambda db: set(shelf.held),
    )
