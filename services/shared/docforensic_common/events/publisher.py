"""Async RabbitMQ event publisher using aio-pika.

Usage::

    from docforensic_common.events.publisher import EventPublisher

    publisher = EventPublisher(rabbitmq_url="amqp://guest:guest@localhost/")
    await publisher.connect()
    await publisher.publish("storage.new_file_detected", {"file_key": "abc.pdf"})
    await publisher.close()
"""

from __future__ import annotations

import json
from typing import Any

import aio_pika

from docforensic_common.config.settings import get_logger

logger = get_logger("events.publisher")


class EventPublisher:
    """Publishes JSON messages to a RabbitMQ topic exchange."""

    EXCHANGE_NAME = "docforensic_events"

    def __init__(self, rabbitmq_url: str) -> None:
        self._url = rabbitmq_url
        self._connection: aio_pika.abc.AbstractRobustConnection | None = None
        self._channel: aio_pika.abc.AbstractChannel | None = None
        self._exchange: aio_pika.abc.AbstractExchange | None = None

    async def connect(self) -> None:
        """Open a robust connection and declare the topic exchange."""
        self._connection = await aio_pika.connect_robust(self._url)
        self._channel = await self._connection.channel()
        self._exchange = await self._channel.declare_exchange(
            self.EXCHANGE_NAME,
            aio_pika.ExchangeType.TOPIC,
            durable=True,
        )
        logger.info("publisher connected", exchange=self.EXCHANGE_NAME)

    async def publish(self, routing_key: str, body: dict[str, Any]) -> None:
        """Publish a JSON-encoded message with *routing_key*."""
        if self._exchange is None:
            raise RuntimeError("EventPublisher is not connected — call .connect() first")

        message = aio_pika.Message(
            body=json.dumps(body).encode(),
            content_type="application/json",
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        )
        await self._exchange.publish(message, routing_key=routing_key)
        logger.debug("event published", routing_key=routing_key)

    async def close(self) -> None:
        """Close the channel and connection."""
        if self._channel and not self._channel.is_closed:
            await self._channel.close()
        if self._connection and not self._connection.is_closed:
            await self._connection.close()
        logger.info("publisher disconnected")
