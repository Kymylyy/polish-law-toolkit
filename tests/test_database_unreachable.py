"""What a person sees when the database is not there."""

import pytest

from polish_law_toolkit.db.engine import DatabaseUnavailable, check_database_ready


def test_an_unreachable_database_error_says_how_to_start_postgres_and_hides_the_password():
    # Nothing listens on port 1, so this is a refused connection, the same
    # thing a stopped server gives after a restart of the machine.
    url = "postgresql+psycopg://sejm:sekret@127.0.0.1:1/sejm"

    with pytest.raises(DatabaseUnavailable) as raised:
        check_database_ready(url, connect_timeout_s=2)

    message = str(raised.value)
    assert "Nie można połączyć się z bazą" in message
    assert "pg_ctl" in message
    assert "POLISH_LAW_TOOLKIT_DATABASE_URL" in message
    assert "README" in message
    # A path of the machine this was written on is no help on any other.
    assert ".exe" not in message
    assert "sekret" not in message
