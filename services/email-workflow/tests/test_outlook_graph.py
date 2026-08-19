from unittest.mock import AsyncMock

import httpx
import pytest

from app.connectors.email.microsoft_graph import (
    MicrosoftGraphClient,
    MicrosoftGraphError,
)
from app.connectors.email.outlook_graph import (
    OutlookEmailProvider,
    OutlookFolderNotFoundError,
)


@pytest.mark.asyncio
async def test_graph_get_json_success():
    response = httpx.Response(
        200,
        json={
            "value": [
                {
                    "id": "1",
                    "displayName": "Inbox",
                }
            ]
        },
    )

    client = AsyncMock()

    client.request.return_value = response

    graph = MicrosoftGraphClient(
        base_url="https://graph.microsoft.com/v1.0",
        access_token="token",
        http_client=client,
    )

    result = await graph.get_json(
        "/users/test@example.com/mailFolders"
    )

    assert result["value"][0]["id"] == "1"


@pytest.mark.asyncio
async def test_graph_raises_for_401():
    response = httpx.Response(
        401,
        json={
            "error": {
                "message": "Unauthorized"
            }
        },
    )

    client = AsyncMock()

    client.request.return_value = response

    graph = MicrosoftGraphClient(
        base_url="https://graph.microsoft.com/v1.0",
        access_token="token",
        http_client=client,
        max_retries=0,
    )

    with pytest.raises(
        MicrosoftGraphError
    ) as exc_info:

        await graph.get_json(
            "/users/test@example.com/messages"
        )

    assert exc_info.value.status_code == 401


@pytest.mark.asyncio
async def test_outlook_folder_resolution_with_pagination():
    first_response = httpx.Response(
        200,
        json={
            "value": [
                {
                    "id": "folder-1",
                    "displayName": "Inbox",
                }
            ],
            "@odata.nextLink": (
                "https://graph.microsoft.com/"
                "v1.0/next-page"
            ),
        },
    )

    second_response = httpx.Response(
        200,
        json={
            "value": [
                {
                    "id": "folder-2",
                    "displayName": "Invoices",
                }
            ]
        },
    )

    client = AsyncMock()

    client.request.side_effect = [
        first_response,
        second_response,
    ]

    graph = MicrosoftGraphClient(
        base_url="https://graph.microsoft.com/v1.0",
        access_token="token",
        http_client=client,
    )

    provider = OutlookEmailProvider(
        graph,
        "finance@example.com",
    )

    folder = await provider.resolve_folder(
        "Invoices"
    )

    assert folder["id"] == "folder-2"


@pytest.mark.asyncio
async def test_outlook_folder_not_found():
    response = httpx.Response(
        200,
        json={
            "value": []
        },
    )

    client = AsyncMock()

    client.request.return_value = response

    graph = MicrosoftGraphClient(
        base_url="https://graph.microsoft.com/v1.0",
        access_token="token",
        http_client=client,
    )

    provider = OutlookEmailProvider(
        graph,
        "finance@example.com",
    )

    with pytest.raises(
        OutlookFolderNotFoundError
    ):
        await provider.resolve_folder(
            "DoesNotExist"
        )