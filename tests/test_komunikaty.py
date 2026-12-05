from test_web import client, settings  # noqa: F401 - the fixtures

from polish_law_toolkit.web import komunikaty


def test_the_same_text_on_the_same_level_is_collected_once():
    context = {"blad": "Przebieg już trwa.", "komunikaty_strony": [("blad", "Przebieg już trwa.")]}
    assert komunikaty.collect(context, {"blad": "Przebieg już trwa."}) == [
        komunikaty.Komunikat("blad", "Przebieg już trwa.")]


def test_a_refusal_is_listed_before_a_confirmation_and_an_info():
    found = komunikaty.collect({"info": "Jest nowa wersja.", "zapisano": "Zapisano."},
                               {"blad": "Nie wyszło."})
    assert [m.level for m in found] == ["blad", "zapisano", "info"]


def test_a_bare_saved_flag_reads_as_saved():
    assert komunikaty.collect({}, {"zapisano": "1"}) == [komunikaty.Komunikat("zapisano", "Zapisano.")]


def test_a_page_that_keeps_the_refusal_next_to_its_form_leaves_it_out_of_the_card():
    found = komunikaty.collect({"blad": "Brak wartości.", "komunikat_blad_lokalnie": True}, {})
    assert found == []


def test_an_unknown_level_in_the_list_is_ignored():
    assert komunikaty.collect({"komunikaty_strony": [("groza", "x")]}, {}) == []


def test_a_refusal_in_the_address_is_shown_once_at_the_top_of_the_page(client):  # noqa: F811
    html = client.get("/ustawienia/kolejka?blad=Nie+da+si%C4%99.").text
    assert html.count("Nie da się.") == 1
    assert 'class="komunikat komunikat-blad" role="alert"' in html
    main = html.index('<main id="tresc">')
    assert html.index('class="komunikat komunikat-blad"') < html.index("<h1", main)


def test_an_info_in_the_address_is_shown_with_its_own_level(client):  # noqa: F811
    html = client.get("/ustawienia/kolejka?info=Czekamy+na+%C5%BAr%C3%B3d%C5%82o.").text
    assert "komunikat-info" in html and "Czekamy na źródło." in html


def test_an_action_that_fails_unexpectedly_is_reported_instead_of_raised():
    said = []

    @komunikaty.reporting(lambda message, *args, **kwargs: said.append(message) or "back")
    def action():
        raise ValueError("zepsute")

    assert action() == "back"
    assert said == ["Nie udało się: ValueError: zepsute"]
