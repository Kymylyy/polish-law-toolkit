"""Import and browse Polish legal acts published through the Sejm ELI API."""

__version__ = "1.0.0"


def _use_system_trust_store(platform: str | None = None) -> bool:
    """Make TLS verification consult the operating system's certificate store.

    Behind a corporate VPN that inspects TLS the certificate chain ends in the
    company's own root, which lives in the macOS Keychain (that is why Safari
    works) but not in the set of CA certificates Python ships with, so every request to
    api.sejm.gov.pl fails with CERTIFICATE_VERIFY_FAILED.  `truststore` makes
    `ssl` ask the system instead.  It is injected here, at import, because the
    web server, the CLI and the job worker processes all import this package
    and all of them fetch from the API.

    Windows is left alone on purpose: its installs work today and must keep
    behaving exactly as they do.  A missing package is not an error either - the
    default certificate set is what the code used before this existed.  Returns whether
    the injection happened.
    """
    import os
    import sys

    if (platform or sys.platform) == "win32":
        return False
    if os.environ.get("POLISH_LAW_TOOLKIT_BEZ_TRUSTSTORE") == "1":
        return False
    try:
        import truststore
    except ImportError:
        return False
    truststore.inject_into_ssl()
    return True


_use_system_trust_store()

#: Bumped whenever the PDF reader, tree builder, or footnote/heading logic
#: changes in a way that would read an already-imported PDF differently -
#: not for changes to what is only *checked* about the result.  Recorded on
#: every stored text (`act_texts.parser_version`) at import time, so a text
#: read by an older parser can be told apart from one read by this one; see
#: `polish_law_toolkit reparse` and the `line_order`/`line_accounting` checks, which
#: point there when this has moved on since a text was last imported.
PARSER_VERSION = "2.19.0"
