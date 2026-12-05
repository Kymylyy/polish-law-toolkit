import sys
import types

import polish_law_toolkit


def _fake_truststore(monkeypatch):
    calls = []
    module = types.SimpleNamespace(inject_into_ssl=lambda: calls.append(1))
    monkeypatch.setitem(sys.modules, "truststore", module)
    return calls


def test_on_macos_tls_verification_is_handed_to_the_system_trust_store(monkeypatch):
    calls = _fake_truststore(monkeypatch)
    monkeypatch.delenv("POLISH_LAW_TOOLKIT_BEZ_TRUSTSTORE", raising=False)

    assert polish_law_toolkit._use_system_trust_store("darwin") is True
    assert calls == [1]


def test_on_windows_the_certificate_handling_is_left_as_it_was(monkeypatch):
    calls = _fake_truststore(monkeypatch)
    monkeypatch.delenv("POLISH_LAW_TOOLKIT_BEZ_TRUSTSTORE", raising=False)

    assert polish_law_toolkit._use_system_trust_store("win32") is False
    assert calls == []


def test_a_missing_truststore_package_is_not_an_error(monkeypatch):
    monkeypatch.setitem(sys.modules, "truststore", None)
    monkeypatch.delenv("POLISH_LAW_TOOLKIT_BEZ_TRUSTSTORE", raising=False)

    assert polish_law_toolkit._use_system_trust_store("darwin") is False


def test_the_opt_out_variable_keeps_the_default_certificate_bundle(monkeypatch):
    calls = _fake_truststore(monkeypatch)
    monkeypatch.setenv("POLISH_LAW_TOOLKIT_BEZ_TRUSTSTORE", "1")

    assert polish_law_toolkit._use_system_trust_store("darwin") is False
    assert calls == []
