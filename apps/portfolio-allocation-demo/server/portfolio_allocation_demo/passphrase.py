"""The presenter's passphrase: kept only as a salted scrypt hash, and checked in constant time."""

from __future__ import annotations

import hashlib
import hmac
import secrets

N, R, P = 2 ** 14, 8, 1          # about 16 MB and 50 ms a try


def hash_passphrase(passphrase: str) -> str:
    """-> 'scrypt$N$R$P$SALT$HASH', to put in PORTFOLIO_ALLOCATION_DEMO_PRESENTER."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(passphrase.encode(), salt=salt, n=N, r=R, p=P, dklen=32)
    return f"scrypt${N}${R}${P}${salt.hex()}${digest.hex()}"


def check(passphrase: str, entry: str | None) -> bool:
    """Whether ``passphrase`` is the one ``entry`` was made from. False for a malformed entry."""
    try:
        kind, n, r, p, salt, digest = (entry or "").split("$")
        if kind != "scrypt":
            return False
        found = hashlib.scrypt(passphrase.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p),
                               dklen=len(bytes.fromhex(digest)))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(found, bytes.fromhex(digest))
