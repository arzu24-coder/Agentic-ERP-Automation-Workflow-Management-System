"""Async RabbitMQ event subscriber using aio-pika.

Usage::

    from docforensic_common.events.subscriber import EventSubscriber

    async def handle_new_file(body: dict):
        print("New file:", body)

    subscriber = EventSubscriber(rabbitmq_url="amqp://guest:guest@localhost/")
    await subscriber.connect()
    await subscriber.subscribe("storage.new_file_detected", handle_new_file, queue_name="trigger_queue")
    # subscriber runs until cancelled
    await subscriber.close()
"""

from __future__ import annotations

import json
from typing import Any, Callable, Coroutine

import aio_pika

from docforensic_common.config.settings import get_logger

logger = get_logger("events.subscriber")

MessageHandler = Callable[[dict[str, Any]], Coroutine[Any, Any, None]]


class EventSubscriber:
    """Subscribes to RabbitMQ topic exchange queues and dispatches messages."""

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
        await self._channel.set_qos(prefetch_count=10)
        self._exchange = await self._channel.declare_exchange(
            self.EXCHANGE_NAME,
            aio_pika.ExchangeType.TOPIC,
            durable=True,
        )
        logger.info("subscriber connected", exchange=self.EXCHANGE_NAME)

    async def subscribe(
        self,
        routing_key: str,
        handler: MessageHandler,
        queue_name: str | None = None,
    ) -> None:
        """Bind a durable queue to *routing_key* and start consuming.

        Parameters
        ----------
        routing_key:
            The topic pattern to bind (e.g. ``"storage.new_file_detected"``).
        handler:
            An async callable that receives the decoded JSON body dict.
        queue_name:
            Explicit queue name.  Defaults to ``routing_key`` if not given.
        """
        if self._channel is None or self._exchange is None:
            raise RuntimeError("EventSubscriber is not connected — call .connect() first")

        queue_name = queue_name or routing_key
        queue = await self._channel.declare_queue(queue_name, durable=True)
        await queue.bind(self._exchange, routing_key=routing_key)

        async def _on_message(message: aio_pika.abc.AbstractIncomingMessage) -> None:
            async with message.process():
                try:
                    body: dict[str, Any] = json.loads(message.body)
                    await handler(body)
                except Exception:
                    logger.exception("handler error", routing_key=routing_key, queue=queue_name)

        await queue.consume(_on_message)
        logger.info("subscribed", routing_key=routing_key, queue=queue_name)

    async def close(self) -> None:
        """Close the channel and connection."""
        if self._channel and not self._channel.is_closed:
            await self._channel.close()
        if self._connection and not self._connection.is_closed:
            await self._connection.close()
        logger.info("subscriber disconnected")
