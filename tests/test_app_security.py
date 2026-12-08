"""Web app security helpers: password hashing, sign-in cookies, form tokens."""

import pytest

from hungercue.app.security import SessionSigner, hash_password, password_problem, verify_password


def test_password_hash_round_trip() -> None:
    stored = hash_password("correct horse")
    assert stored.startswith("scrypt$") and "correct horse" not in stored
    assert verify_password("correct horse", stored)
    assert not verify_password("correct horsE", stored)
    assert hash_password("correct horse") != stored  # a new random salt every time


def test_verify_rejects_malformed_hashes() -> None:
    assert not verify_password("x", "")
    assert not verify_password("x", "md5$abc")
    assert not verify_password("x", "scrypt$16384$8$1$nothex$nothex")


def test_password_rules() -> None:
    assert password_problem("short") is not None
    assert password_problem("x" * 129) is not None
    assert password_problem("11111111") is not None
    assert password_problem("bagels on 112th") is None


def test_session_cookie_round_trip_and_tampering() -> None:
    t = [1_000_000.0]
    signer = SessionSigner("k" * 32, max_age_s=100, clock=lambda: t[0])
    token = signer.make(12)
    assert signer.read(token) == 12
    assert signer.read_session(token) == (12, 1_000_000)  # the id and when the cookie was issued
    account_id, issued, sig = token.split(".")
    assert signer.read(f"13.{issued}.{sig}") is None  # someone else's id: signature no longer matches
    assert signer.read(f"{account_id}.{int(issued) + 50}.{sig}") is None  # pushing the issue date later
    assert signer.read("garbage") is None and signer.read(None) is None and signer.read("a.b.c") is None
    assert SessionSigner("another key").read(token) is None  # signed with a different key
    t[0] += 101
    assert signer.read(token) is None  # expired


def test_csrf_token_is_tied_to_the_session() -> None:
    signer = SessionSigner("k" * 32)
    a, b = signer.make(1), signer.make(2)
    assert signer.csrf_ok(a, signer.csrf_token(a))
    assert not signer.csrf_ok(a, signer.csrf_token(b))
    assert not signer.csrf_ok(a, "") and not signer.csrf_ok(None, signer.csrf_token(a))
    assert signer.csrf_token(a) not in a  # a token can't be used as a cookie or the other way round


def test_empty_secret_refused() -> None:
    with pytest.raises(ValueError):
        SessionSigner("")
