"""Performance timing utilities.

Copied as-is from old_mono_app/utils/timer.py — provides context managers
and decorators for measuring execution time in milliseconds.
"""

from __future__ import annotations

import functools
import time
from typing import Any, Callable


def now_ms() -> float:
    """Return current time in milliseconds (monotonic)."""
    return time.perf_counter() * 1000


class Timings:
    """Keeps timing values in ms."""

    def __init__(self) -> None:
        self.data: dict[str, float] = {}

    def add(self, key: str, ms: float) -> None:
        self.data[key] = round(ms, 2)

    def start(self, key: str) -> _TimerContext:
        return _TimerContext(self, key)

    def as_dict(self) -> dict[str, Any]:
        total = sum(self.data.values())
        return {
            "breakdown_ms": self.data,
            "total_ms": round(total, 2),
            "slowest": max(self.data.items(), key=lambda x: x[1]) if self.data else None,
        }


class _TimerContext:
    def __init__(self, timings: Timings, key: str) -> None:
        self.timings = timings
        self.key = key
        self.t0: float | None = None

    def __enter__(self) -> _TimerContext:
        self.t0 = now_ms()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        t1 = now_ms()
        if self.t0 is not None:
            self.timings.add(self.key, t1 - self.t0)


def time_async(label: str, timings: Timings) -> Callable:
    """Decorator for async functions to store timing in *timings*."""

    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            t0 = now_ms()
            result = await func(*args, **kwargs)
            t1 = now_ms()
            timings.add(label, t1 - t0)
            return result

        return wrapper

    return decorator


def time_sync(label: str, timings: Timings) -> Callable:
    """Decorator for sync functions to store timing in *timings*."""

    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            t0 = now_ms()
            result = func(*args, **kwargs)
            t1 = now_ms()
            timings.add(label, t1 - t0)
            return result

        return wrapper

    return decorator
