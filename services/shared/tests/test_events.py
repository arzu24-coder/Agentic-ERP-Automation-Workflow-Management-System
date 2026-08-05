"""Tests for docforensic_common.events (publisher / subscriber).

These tests use mocked aio-pika connections — no real RabbitMQ required.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from docforensic_common.events.event_types import (
    STORAGE_NEW_FILE_DETECTED,
    TRIGGER_PROCESS_DOCUMENT,
)
from docforensic_common.events.publisher import EventPublisher
from docforensic_common.events.subscriber import EventSubscriber


class TestEventTypes:
    def test_constants(self):
        assert STORAGE_NEW_FILE_DETECTED == "storage.new_file_detected"
        assert TRIGGER_PROCESS_DOCUMENT == "trigger.process_document"


class TestEventPublisher:
    @pytest.mark.asyncio
    async def test_publish_not_connected_raises(self):
        pub = EventPublisher("amqp://localhost/")
        with pytest.raises(RuntimeError, match="not connected"):
            await pub.publish("test.key", {"data": 1})

    @pytest.mark.asyncio
    async def test_connect_and_publish(self):
        pub = EventPublisher("amqp://localhost/")

        mock_exchange = AsyncMock()
        mock_channel = AsyncMock()
        mock_channel.declare_exchange = AsyncMock(return_value=mock_exchange)

        mock_conn = AsyncMock()
        mock_conn.channel = AsyncMock(return_value=mock_channel)

        with patch("docforensic_common.events.publisher.aio_pika.connect_robust", return_value=mock_conn):
            await pub.connect()

        await pub.publish("test.routing", {"key": "value"})
        mock_exchange.publish.assert_called_once()


class TestEventSubscriber:
    @pytest.mark.asyncio
    async def test_subscribe_not_connected_raises(self):
        sub = EventSubscriber("amqp://localhost/")
        with pytest.raises(RuntimeError, match="not connected"):
            await sub.subscribe("test.key", AsyncMock())
