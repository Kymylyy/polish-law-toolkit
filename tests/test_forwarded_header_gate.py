"""The login gate must not be passed by a header any local client can send."""

import sys
import types

from polish_law_toolkit.config import Settings
from polish_law_toolkit.web import app as web_app


def test_the_server_does_not_trust_forwarded_headers_so_testclient_cannot_be_spoofed(tmp_path, monkeypatch):
    seen = {}
    fake = types.ModuleType("uvicorn")
    fake.run = lambda application, **kwargs: seen.update(kwargs)
    monkeypatch.setitem(sys.modules, "uvicorn", fake)
    import polish_law_toolkit.db.engine as engine
    monkeypatch.setattr(engine, "check_database_ready", lambda url: None)
    monkeypatch.setattr(web_app, "create_app", lambda *a, **k: object())
    web_app.run_server(Settings(root=tmp_path))
    assert seen["proxy_headers"] is False
