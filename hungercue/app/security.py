"""Passwords, sign-in cookies and form tokens for the phone web app.

Only Python's standard library is used (hashlib, hmac, secrets), so there is
no extra package to trust and every step can be explained:

Passwords
    Stored as a salted scrypt hash, never as the password. scrypt is slow on
    purpose and needs a lot of memory, so someone who steals the database
    can't try billions of guesses a second on a graphics card. The random salt
    means two people with the same password get different hashes.

Sign-in cookie
    After signing in, the browser keeps a cookie like "12.1765000000.<sig>":
    the account id, the time it was issued, and an HMAC signature of those two
    made with SECRET_KEY. Changing the id to someone else's breaks the
    signature, and only the server knows the key, so a cookie can't be forged.
    Nothing secret is inside the cookie, so there's nothing to steal from it
    either, beyond the sign-in itself (which is why it's HttpOnly: page
    scripts can't read it).

Form token (CSRF)
    Browsers send our cookie with every request to our site, even one started
    by a form on some other website. So every form we serve carries a hidden
    token derived from the visitor's own cookie; another site can't read it,
    so it can't build a form that passes the check.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections.abc import Callable

# scrypt cost settings. n=2**14 with r=8 uses 16 MB of memory and takes about
# 50 ms per hash: unnoticeable at sign-in, very expensive for a mass guesser.
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 1
MIN_PASSWORD, MAX_PASSWORD = 8, 128
SESSION_DAYS = 30


def hash_password(password: str) -> str:
    """Return 'scrypt$n$r$p$salt$hash' (hex). Store this, never the password."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Hash the attempt with the stored salt and settings, then compare."""
    try:
        name, n, r, p, salt_hex, digest_hex = stored.split("$")
        if name != "scrypt":
            return False
        attempt = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt_hex), n=int(n), r=int(r), p=int(p), dklen=32
        )
    except ValueError:  # malformed stored value
        return False
    # compare_digest takes the same time wherever the first difference is,
    # so response timing doesn't leak how close a guess was.
    return hmac.compare_digest(attempt.hex(), digest_hex)


# Checked when an unknown phone number tries to sign in, so that a wrong number
# takes as long as a wrong password and response times don't reveal who has an account.
DUMMY_HASH = hash_password("not a real password")


def password_problem(password: str) -> str | None:
    """A message if the new password is too weak to accept, else None."""
    if len(password) < MIN_PASSWORD:
        return f"Use at least {MIN_PASSWORD} characters."
    if len(password) > MAX_PASSWORD:
        return f"Use at most {MAX_PASSWORD} characters."
    if password.isdigit() and len(set(password)) <= 2:
        return "That password is too easy to guess."
    return None


class SessionSigner:
    """Makes and checks the sign-in cookie and the form tokens that go with it."""

    def __init__(self, secret: str, max_age_s: int = SESSION_DAYS * 86400, clock: Callable[[], float] = time.time):
        if not secret:
            raise ValueError("SECRET_KEY is empty")
        # Separate keys for separate jobs, both derived from SECRET_KEY, so a
        # form token can never be replayed as a sign-in cookie or the other way round.
        self._session_key = hashlib.sha256(b"hungercue-session:" + secret.encode()).digest()
        self._csrf_key = hashlib.sha256(b"hungercue-csrf:" + secret.encode()).digest()
        self.max_age_s = max_age_s
        self.clock = clock

    def _sign(self, key: bytes, message: str) -> str:
        return hmac.new(key, message.encode(), hashlib.sha256).hexdigest()

    def make(self, account_id: int) -> str:
        body = f"{account_id}.{int(self.clock())}"
        return f"{body}.{self._sign(self._session_key, body)}"

    def read(self, token: str | None) -> int | None:
        """The account id inside a valid, unexpired cookie; None for anything else."""
        session = self.read_session(token)
        return session[0] if session else None

    def read_session(self, token: str | None) -> tuple[int, int] | None:
        """(account id, issued at in Unix seconds) from a valid, unexpired cookie; None otherwise.

        The issue time lets the caller refuse a cookie that is older than the
        account it names: account numbers can be reused after an account is
        deleted, and an old cookie must not open the new account."""
        if not token:
            return None
        parts = token.split(".")
        if len(parts) != 3 or not parts[0].isdigit() or not parts[1].isdigit():
            return None
        account_id, issued, sig = parts
        if not hmac.compare_digest(sig, self._sign(self._session_key, f"{account_id}.{issued}")):
            return None
        if self.clock() - int(issued) > self.max_age_s:
            return None  # expired: sign in again
        return int(account_id), int(issued)

    def csrf_token(self, session_token: str) -> str:
        return self._sign(self._csrf_key, session_token)

    def csrf_ok(self, session_token: str | None, submitted: str | None) -> bool:
        if not session_token or not submitted:
            return False
        return hmac.compare_digest(self.csrf_token(session_token), submitted)
