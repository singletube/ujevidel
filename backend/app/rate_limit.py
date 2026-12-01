"""
Простой in-memory rate limiter со скользящим окном.

Осознанно без Redis: приложение пока одно-процессное, а лимит нужен прежде
всего против перебора кодов подписки. При переходе на несколько воркеров
лимитер нужно заменить на Redis/бэкенд-хранилище — тогда счётчики станут
общими для всех процессов.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque

from fastapi import HTTPException, status


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = {}
        self._lock = asyncio.Lock()

    async def check(self, key: str, limit: int, window_seconds: int) -> None:
        """Регистрирует попытку или бросает 429, если лимит исчерпан."""
        if limit <= 0:
            return

        now = time.monotonic()
        cutoff = now - window_seconds

        async with self._lock:
            bucket = self._events.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= limit:
                retry_after = max(1, int(bucket[0] + window_seconds - now) + 1)
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=(
                        "Слишком много попыток. Попробуйте позже."
                    ),
                    headers={"Retry-After": str(retry_after)},
                )

            bucket.append(now)

            # Периодически чистим пустые/устаревшие ключи, чтобы память
            # не росла при большом числе пользователей.
            if len(self._events) > 5000:
                stale = [
                    event_key
                    for event_key, events in self._events.items()
                    if not events or events[-1] <= cutoff
                ]
                for event_key in stale:
                    self._events.pop(event_key, None)

    def reset(self, key: str | None = None) -> None:
        """Сброс для тестов."""
        if key is None:
            self._events.clear()
        else:
            self._events.pop(key, None)


subscription_code_limiter = SlidingWindowLimiter()
