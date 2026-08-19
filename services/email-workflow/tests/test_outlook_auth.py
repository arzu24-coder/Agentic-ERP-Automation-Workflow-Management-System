from unittest.mock import AsyncMock

import httpx
import pytest

from app.config import Settings
from app.services.outlook_auth import (
    OutlookAuthService,
    OutlookAuthenticationError,
    OutlookConfigurationError,
)


@pytest.mark.asyncio
async def test_outlook_auth_success():
    settings = Settings(
        outlook_tenant_id="tenant",
        outlook_client_id="client",
        outlook_client_secret="secret",
        outlook_user_email="finance@example.com",
    )

    response = httpx.Response(
        200,
        json={
            "access_token": "test-token",
            "token_type": "Bearer",
        },
    )

    client = AsyncMock()

    client.post.return_value = response

    service = OutlookAuthService(
        settings=settings,
        http_client=client,
    )

    token = await service.get_access_token()

    assert token == "test-token"

    client.post.assert_awaited_once()


@pytest.mark.asyncio
async def test_outlook_auth_missing_configuration():
    settings = Settings(
        outlook_tenant_id=None,
        outlook_client_id=None,
        outlook_client_secret=None,
        outlook_user_email=None,
    )

    service = OutlookAuthService(
        settings=settings
    )

    with pytest.raises(
        OutlookConfigurationError
    ):
        await service.get_access_token()


@pytest.mark.asyncio
async def test_outlook_auth_failure():
    settings = Settings(
        outlook_tenant_id="tenant",
        outlook_client_id="client",
        outlook_client_secret="secret",
        outlook_user_email="finance@example.com",
    )

    response = httpx.Response(
        401,
        json={
            "error": "invalid_client"
        },
    )

    client = AsyncMock()

    client.post.return_value = response

    service = OutlookAuthService(
        settings=settings,
        http_client=client,
    )

    with pytest.raises(
        OutlookAuthenticationError
    ):
        await service.get_access_token()