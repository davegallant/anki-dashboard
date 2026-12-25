"""Hash a password for ANKI_DASHBOARD_SYNC_USERS: python -m server.hashpw"""

from __future__ import annotations

import getpass
import hashlib
import os
import sys
from base64 import b64encode

ROUNDS = 600_000


def hash_password(password: str) -> str:
    """The PHC string Anki's sync server reads when PASSWORDS_HASHED is set."""
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ROUNDS)
    salt64, digest64 = (b64encode(b).decode().rstrip("=") for b in (salt, digest))
    return f"$pbkdf2-sha256$i={ROUNDS},l=32${salt64}${digest64}"


if __name__ == "__main__":
    password = getpass.getpass() if sys.stdin.isatty() else sys.stdin.readline().rstrip("\n")
    if not password:
        raise SystemExit("No password given.")
    print(hash_password(password))
