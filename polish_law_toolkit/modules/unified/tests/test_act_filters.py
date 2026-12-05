"""The address of the list of acts is the whole of its state, and every link keeps the rest of it."""

from __future__ import annotations

from starlette.datastructures import QueryParams

from polish_law_toolkit.modules.unified.hooks import GapDef
from polish_law_toolkit.modules.unified.web.filtry import ActFilters

#: What another module may say an act can lack (`unified.lista_braki`).
GAPS = (GapDef("ob", "Brak a", "n_ann_missing"), GapDef("z", "Brak b", "n_z_missing"),
        GapDef("o", "Brak c", "n_o", positive=False))


def parse(query: str) -> ActFilters:
    return ActFilters.from_params(QueryParams(query), GAPS)


def test_a_value_we_do_not_offer_is_as_if_it_were_not_in_the_address():
    filters = parse("ma=1&braki=y&stan=zly&wydawca=ZZ&zrodlo=nigdy&rodzaj=bzdura&na_stronie=7")
    assert filters.query() == []


def test_the_address_round_trips_and_leaves_the_defaults_out():
    query = "q=podatek&ma=u&ma=o&braki=z&stan=w-mocy&od=1990&sortuj=tytul&na_stronie=50"
    assert parse(query).url() == "/ujednolicone?" + "q=podatek&stan=w-mocy&od=1990&ma=u&ma=o&braki=z&sortuj=tytul&na_stronie=50"


def test_taking_one_filter_off_keeps_the_others_and_goes_back_to_the_first_page():
    filters = parse("ma=u&ma=o&q=vat&strona=3")
    assert filters.toggled("ma", "o") == "/ujednolicone?q=vat&ma=u"


def test_a_column_header_flips_its_own_order_and_starts_the_others_from_their_natural_end():
    assert parse("").sort_url("zmiana") == "/ujednolicone?sortuj=zmiana&kierunek=rosnaco"
    assert parse("sortuj=parser").sort_url("parser") == "/ujednolicone?sortuj=parser&kierunek=malejaco"
    assert parse("").sort_url("tytul") == "/ujednolicone?sortuj=tytul"


def test_the_counts_of_a_choice_ignore_that_choice_but_not_the_others():
    row = lambda **kw: {"title": "Ustawa o x", "text_id": 1, "n_o": 0, "n_t": 0, "n_z": 0,  # noqa: E731
                        "n_ann_missing": 0, "n_z_missing": 0, "in_force": 1, "publisher": "DU",
                        "year": 2000, "republished": 0, "waiting": 0, "last_checked_at": None,
                        "checks_open": 0, **kw}
    rows = [row(), row(n_o=1), row(n_o=1, text_id=None), row(n_o=1, in_force=0)]
    counts = parse("ma=u&stan=w-mocy").counts(rows)
    assert counts["ma"]["o"] == 2          # the other filter (in force) is kept ...
    assert counts["ma"]["u"] == 2          # ... and the choice's own is not applied to its own count
    assert counts["stan"]["uchylone"] == 1 # in force is not applied to its own counts, "ma u" is


def test_the_legal_state_filter_reads_the_sources_enum_and_not_only_numbers():
    """`acts.in_force` holds `IN_FORCE`/`NOT_IN_FORCE`; compared with 1 and 0 it matched nothing."""
    base = {"title": "Ustawa o x", "text_id": 1, "n_o": 0, "n_t": 0, "n_z": 0, "n_u": 1,
            "n_ann_missing": 0, "n_z_missing": 0, "publisher": "DU", "year": 2000,
            "republished": 0, "waiting": 0, "last_checked_at": None, "checks_open": 0,
            "favorite": 0, "change_date": None, "position": 1, "parser_version": None}
    rows = [dict(base, eli="a", in_force="IN_FORCE"), dict(base, eli="b", in_force="NOT_IN_FORCE"),
            dict(base, eli="c", in_force=None)]
    assert parse("").counts(rows)["stan"] == {"": 3, "w-mocy": 1, "uchylone": 1, "nieustalony": 1}
    assert [r["eli"] for r in parse("stan=w-mocy").apply(rows, {})] == ["a"]
    assert [r["eli"] for r in parse("stan=uchylone").apply(rows, {})] == ["b"]
    assert [r["eli"] for r in parse("stan=nieustalony").apply(rows, {})] == ["c"]
