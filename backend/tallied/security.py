"""Passwords, session/API tokens and encryption of bank credentials."""

import base64
import contextlib
import hashlib
import secrets

import nacl.exceptions
import nacl.secret
import nacl.utils
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

_hasher = PasswordHasher()

# API token scopes. "read" is implied by every other scope.
SCOPES = {
    "read": "Read all data",
    "write:annotations": "Set categories, tags, notes, payee names and budgets on transactions",
    "write:rules": "Create and edit rules",
    "write:subscriptions": "Confirm, edit and dismiss subscriptions",
    "write:budgets": "Create, edit and delete budgets and savings goals",
    "write:transactions": "Create, edit and delete transactions (full ledger access)",
    "sync:banks": "Start a bank sync (no access to bank logins, PINs or TANs)",
    "as:owner": (
        "Edits count as the owner's own and lock fields like edits in the app (for a service"
        " that applies changes the owner approved; grants nothing by itself)"
    ),
    "admin": "Everything, including bank connections and settings",
}


def hash_password(password: str) -> str:
    return _hasher.hash(password)


_DUMMY_HASH: str | None = None


def verify_password(password: str, password_hash: str | None) -> bool:
    """Constant work whether or not the account (or its password) exists."""
    global _DUMMY_HASH
    if not password_hash:
        if _DUMMY_HASH is None:
            _DUMMY_HASH = _hasher.hash("tallied-dummy-password")
        with contextlib.suppress(VerifyMismatchError):
            _hasher.verify(_DUMMY_HASH, password)
        return False
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def new_token(prefix: str) -> str:
    return f"{prefix}_{secrets.token_urlsafe(32)}"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def generate_secret_key() -> str:
    return base64.b64encode(nacl.utils.random(nacl.secret.SecretBox.KEY_SIZE)).decode()


class SecretBox:
    """Symmetric encryption for credentials stored in the database."""

    def __init__(self, key_b64: str):
        key = base64.b64decode(key_b64)
        if len(key) != nacl.secret.SecretBox.KEY_SIZE:
            raise ValueError("secret key must be 32 bytes, base64-encoded (`tallied gen-key`)")
        self._box = nacl.secret.SecretBox(key)

    def encrypt(self, data: bytes) -> bytes:
        return bytes(self._box.encrypt(data))

    def decrypt(self, data: bytes) -> bytes:
        try:
            return self._box.decrypt(data)
        except nacl.exceptions.CryptoError as e:
            raise ValueError("could not decrypt: wrong secret key?") from e
