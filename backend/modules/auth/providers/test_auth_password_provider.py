import asyncio
from datetime import UTC, datetime, timedelta
from secrets import token_hex
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from cachetools import TTLCache
from fastapi import HTTPException, Response
from pydantic import ValidationError

from backend.config import Config
from backend.const import LOGIN_LOCKOUT_SEC, LOGIN_MAX_FAILURES, SETUP_CODE_TTL_MIN
from backend.modules.auth.auth_schemas import PasswordSetRequestBody
from backend.modules.auth.providers.auth_password_provider import AuthPasswordProvider

PASSWORD = "NewPass1"


def _body(setup_code: str | None = None) -> PasswordSetRequestBody:
    return PasswordSetRequestBody(
        password=PASSWORD,
        confirm_password=PASSWORD,
        setup_code=setup_code,
    )


@pytest.fixture
def provider(tmp_path, monkeypatch) -> AuthPasswordProvider:
    monkeypatch.setattr(Config, "PASSWORD_FILE", str(tmp_path / "password_hash"))
    monkeypatch.setattr(Config, "DISABLE_AUTH", False)
    monkeypatch.setattr(Config, "DISABLE_PASSWORD", False)
    return AuthPasswordProvider()


def test_issue_setup_code_once_when_password_missing(provider, caplog):
    provider.issue_setup_code()
    code = provider._setup_code
    assert code
    assert provider._setup_code_expires_at is not None
    assert "Initial setup code: " in caplog.text
    assert str(SETUP_CODE_TTL_MIN) in caplog.text

    provider.issue_setup_code()
    assert provider._setup_code == code


def test_issue_skipped_when_password_exists(provider):
    provider._write_password_hash("hash")
    provider.issue_setup_code()
    assert provider._setup_code is None
    assert provider._setup_code_issued is False


def test_issue_skipped_when_password_auth_disabled(provider, monkeypatch):
    monkeypatch.setattr(Config, "DISABLE_PASSWORD", True)
    provider.issue_setup_code()
    assert provider._setup_code is None


@pytest.mark.asyncio
async def test_initial_set_requires_valid_code(provider):
    provider.issue_setup_code()

    with pytest.raises(HTTPException) as missing:
        await provider.set_password(MagicMock(), _body())
    assert missing.value.status_code == 401
    assert missing.value.detail == "Invalid setup code"

    with pytest.raises(HTTPException) as wrong:
        await provider.set_password(MagicMock(), _body("not-the-code"))
    assert wrong.value.detail == "Invalid setup code"
    assert provider._setup_code is not None


@pytest.mark.asyncio
async def test_expired_code_is_not_reissued(provider):
    provider.issue_setup_code()
    code = provider._setup_code
    provider._setup_code_expires_at = datetime.now(UTC) - timedelta(seconds=1)

    provider.issue_setup_code()
    assert provider._setup_code == code

    with pytest.raises(HTTPException) as expired:
        await provider.set_password(MagicMock(), _body(code))
    assert expired.value.status_code == 401
    assert "Restart the container" in expired.value.detail
    assert provider._setup_code == code
    assert not provider.is_password_set()


@pytest.mark.asyncio
async def test_valid_code_sets_password_once(provider):
    provider.issue_setup_code()
    code = provider._setup_code

    response = await provider.set_password(MagicMock(), _body(code))
    assert response.status_code == 201
    assert provider.is_password_set()
    assert provider._setup_code is None

    provider._write_password_hash("")
    assert not provider.is_password_set()
    with pytest.raises(HTTPException) as reused:
        await provider.set_password(MagicMock(), _body(code))
    assert reused.value.detail == "Invalid setup code"


@pytest.mark.asyncio
async def test_authorized_change_ignores_setup_code(provider, monkeypatch):
    provider._write_password_hash(provider._get_password_hash("OldPass1"))
    monkeypatch.setattr(provider, "is_authorized", AsyncMock(return_value=True))

    response = await provider.set_password(MagicMock(), _body())
    assert response.status_code == 201
    assert provider._verify_password(PASSWORD, provider._read_password_hash())


@pytest.mark.parametrize(
    ("password", "valid"),
    [
        ("Aa1" + "x" * 69, True),
        ("Aa1" + "x" * 70, False),
        # 38 characters, 73 bytes
        ("Aa1" + "é" * 35, False),
    ],
)
def test_password_is_limited_to_bcrypt_input_size(password: str, valid: bool):
    if valid:
        PasswordSetRequestBody(password=password, confirm_password=password)
        return
    with pytest.raises(ValidationError, match="72 bytes"):
        PasswordSetRequestBody(password=password, confirm_password=password)


@pytest.mark.asyncio
@pytest.mark.parametrize("password", ["x" * 73, None, 1])
async def test_login_rejects_unusable_password(provider, password):
    provider._write_password_hash(provider._get_password_hash(PASSWORD))
    request = MagicMock()
    request.json = AsyncMock(return_value={"password": password})

    with pytest.raises(HTTPException) as error:
        await provider.login(request, MagicMock())

    assert error.value.status_code == 401
    assert error.value.detail == "Invalid password"


def test_long_password_hashed_by_older_bcrypt_stays_valid(provider):
    # bcrypt before 5.0 hashed only the first 72 bytes
    stored = provider._get_password_hash("x" * 72)
    assert provider._verify_password("x" * 80, stored)
    assert not provider._verify_password("x" * 71, stored)


def _login_request(password: str, address: str = "10.0.0.1") -> MagicMock:
    request = MagicMock()
    request.json = AsyncMock(return_value={"password": password})
    # The client controls X-Forwarded-For, so it must not affect the limit
    request.headers = {"x-real-ip": address, "x-forwarded-for": token_hex(4)}
    return request


async def _login_status(
    provider: AuthPasswordProvider, password: str, address: str = "10.0.0.1"
) -> int:
    try:
        response = await provider.login(_login_request(password, address), Response())
    except HTTPException as e:
        return e.status_code
    return response.status_code


@pytest.fixture
def fast_verify(provider, monkeypatch):
    provider._write_password_hash("hash")
    monkeypatch.setattr(
        provider, "_verify_password", lambda plain, _hashed: plain == PASSWORD
    )


@pytest.mark.asyncio
@pytest.mark.usefixtures("fast_verify")
async def test_login_locks_address_after_failures(provider):
    # Parallel attempts must not pass the limit either
    results = await asyncio.gather(
        *(_login_status(provider, "wrong") for _ in range(LOGIN_MAX_FAILURES + 3))
    )

    assert results == [401] * LOGIN_MAX_FAILURES + [429] * 3
    assert await _login_status(provider, PASSWORD) == 429
    assert await _login_status(provider, PASSWORD, "10.0.0.2") == 200


@pytest.mark.asyncio
@pytest.mark.usefixtures("fast_verify")
async def test_login_success_resets_failures(provider):
    for _ in range(2):
        for _ in range(LOGIN_MAX_FAILURES - 1):
            assert await _login_status(provider, "wrong") == 401
        assert await _login_status(provider, PASSWORD) == 200


@pytest.mark.asyncio
@pytest.mark.usefixtures("fast_verify")
async def test_login_lockout_expires_despite_retries(provider):
    clock = SimpleNamespace(now=0.0)
    provider._login_limiter._failures = TTLCache(
        maxsize=10, ttl=LOGIN_LOCKOUT_SEC, timer=lambda: clock.now
    )
    for _ in range(LOGIN_MAX_FAILURES):
        await _login_status(provider, "wrong")

    clock.now = LOGIN_LOCKOUT_SEC - 1
    assert await _login_status(provider, PASSWORD) == 429
    clock.now = LOGIN_LOCKOUT_SEC + 1
    assert await _login_status(provider, PASSWORD) == 200
