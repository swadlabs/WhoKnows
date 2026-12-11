"""Tokens other services trust us with, encrypted before they're stored.

A Slack workspace's bot token can post as WhoKnows in that workspace, so it
isn't kept in the accounts database as plain text. It's sealed with Fernet
(AES with an HMAC, from the cryptography package) under a key derived from
WHOKNOWS_SECRET, so a copy of the database alone, like a stray backup, gives
no one the tokens. The server needs WHOKNOWS_SECRET anyway; changing it means
every workspace adds the app again.

This is the one part of the API that isn't standard library: encryption is
not something to write by hand. requirements-api.txt has the package.
"""

from __future__ import annotations

import base64

PREFIX = "enc1:"


class SealError(RuntimeError):
    pass


class Seal:
    def __init__(self, secret: bytes):
        try:
            from cryptography.fernet import Fernet
            from cryptography.hazmat.primitives import hashes
            from cryptography.hazmat.primitives.kdf.hkdf import HKDF
        except ImportError:
            raise SealError("Install the cryptography package (requirements-api.txt) to store tokens safely.") from None
        key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"whoknows tokens at rest").derive(secret)
        self._fernet = Fernet(base64.urlsafe_b64encode(key))

    def close(self, text: str | None) -> str | None:
        """The stored form of a token. None stays None."""
        if text is None or text.startswith(PREFIX):
            return text
        return PREFIX + self._fernet.encrypt(text.encode()).decode()

    def open(self, stored: str | None) -> str | None:
        """The token again. A token stored before sealing existed comes back as it was."""
        if not stored or not stored.startswith(PREFIX):
            return stored
        from cryptography.fernet import InvalidToken

        try:
            return self._fernet.decrypt(stored[len(PREFIX):].encode()).decode()
        except InvalidToken:
            return None  # sealed under another WHOKNOWS_SECRET: the workspace adds the app again
