"""Tests for docforensic_common.auth.jwt"""

from datetime import timedelta

import jwt as pyjwt
import pytest

from docforensic_common.auth.jwt import (
    create_access_token,
    create_hash,
    create_refresh_token,
    decode_token,
    generate_otp,
    generate_password_reset_token,
    get_password_hash,
    token_alphanum,
    verify_password,
)

SECRET = "test-secret-key"
ALGORITHM = "HS256"


class TestPasswordHashing:
    def test_hash_and_verify(self):
        hashed = get_password_hash("mypassword")
        assert verify_password("mypassword", hashed)
        assert not verify_password("wrongpassword", hashed)

    def test_different_hashes(self):
        h1 = get_password_hash("password")
        h2 = get_password_hash("password")
        assert h1 != h2  # bcrypt produces different salts


class TestAccessToken:
    def test_create_and_decode(self):
        token = create_access_token({"sub": "user@test.com"}, secret_key=SECRET)
        payload = decode_token(token, secret_key=SECRET, expected_token_type="access")
        assert payload["sub"] == "user@test.com"
        assert payload["token_type"] == "access"

    def test_custom_expiry(self):
        token = create_access_token(
            {"sub": "user@test.com"},
            secret_key=SECRET,
            expires_delta=timedelta(minutes=5),
        )
        payload = decode_token(token, secret_key=SECRET)
        assert payload["sub"] == "user@test.com"


class TestRefreshToken:
    def test_create_and_decode(self):
        token = create_refresh_token({"sub": "user@test.com"}, secret_key=SECRET)
        payload = decode_token(token, secret_key=SECRET, expected_token_type="refresh")
        assert payload["token_type"] == "refresh"

    def test_wrong_type_raises(self):
        token = create_refresh_token({"sub": "user@test.com"}, secret_key=SECRET)
        with pytest.raises(ValueError, match="Expected token_type='access'"):
            decode_token(token, secret_key=SECRET, expected_token_type="access")


class TestDecodeErrors:
    def test_expired_token(self):
        token = create_access_token(
            {"sub": "x"},
            secret_key=SECRET,
            expires_delta=timedelta(seconds=-1),
        )
        with pytest.raises(pyjwt.ExpiredSignatureError):
            decode_token(token, secret_key=SECRET)

    def test_invalid_token(self):
        with pytest.raises(pyjwt.InvalidTokenError):
            decode_token("not.a.token", secret_key=SECRET)

    def test_wrong_secret(self):
        token = create_access_token({"sub": "x"}, secret_key=SECRET)
        with pytest.raises(pyjwt.InvalidTokenError):
            decode_token(token, secret_key="wrong-secret")


class TestPasswordResetToken:
    def test_create_and_decode(self):
        token = generate_password_reset_token({"sub": "a@b.com"}, secret_key=SECRET)
        payload = decode_token(token, secret_key=SECRET, expected_token_type="password_reset")
        assert payload["sub"] == "a@b.com"


class TestHelpers:
    def test_generate_otp_range(self):
        for _ in range(100):
            otp = generate_otp()
            assert 100000 <= otp <= 999999

    def test_token_alphanum_length(self):
        t = token_alphanum(16)
        assert len(t) == 16
        assert t.isalnum()

    def test_create_hash_deterministic(self):
        h1 = create_hash("abc")
        h2 = create_hash("abc")
        assert h1 == h2
        assert len(h1) == 32  # MD5 hex length
